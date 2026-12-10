import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from app.agent.guard import ReplyGuard
from app.agent.llm import OpenAICompatibleLLM
from app.agent.orchestrator import AgentOrchestrator
from app.agent.prompts import build_system_prompt
from app.core.config import Settings
from app.db.database import Database
from app.db.repositories import ConsultationRepository, ConversationRepository, LeadRepository
from app.knowledge.loader import load_knowledge
from app.knowledge.search import KnowledgeIndex
from app.services.chat_service import ChatService
from app.services.estimator import Estimator
from app.services.lead_service import LeadService
from app.services.pricing_config import load_pricing_config
from app.services.retention import purge_expired_conversations
from app.tools.base import Tool
from app.tools.datetime_tool import CurrentDateTimeTool
from app.tools.estimate_tool import EstimateScopeTool
from app.tools.knowledge_tools import ListServicesTool, SearchKnowledgeTool
from app.tools.lead_tools import CaptureLeadTool, RequestConsultationTool
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Container:
    """Everything the HTTP layer needs, built once at startup."""
    chat: ChatService
    leads: LeadService
    admin_api_key: str | None
    db: Database
    purge_old_conversations: Callable[[], int]

    async def aclose(self) -> None:
        await self.chat.aclose()


def build_container(settings: Settings) -> Container:
    docs = load_knowledge(settings.knowledge_dir)                    # fail fast if the KB is broken
    index = KnowledgeIndex(docs)
    service_ids = sorted(d.id for d in docs if d.category == "service")

    db = Database(settings.database_path)
    db.migrate()
    tz = ZoneInfo(settings.app_timezone)
    now = lambda: datetime.now(tz)

    lead_service = LeadService(
        LeadRepository(db), ConsultationRepository(db), set(service_ids), now,
        settings.max_consultations_per_lead, settings.consultation_window_days,
    )
    tools: list[Tool] = [
        CurrentDateTimeTool(settings.app_timezone),
        ListServicesTool(index),
        SearchKnowledgeTool(index, settings.knowledge_search_limit),
        CaptureLeadTool(lead_service, service_ids),
        RequestConsultationTool(lead_service),
    ]
    if settings.estimator_enabled:
        pricing = load_pricing_config(settings.pricing_file)         # fail fast if invalid
        if pricing.is_sample:
            logger.warning("SAMPLE pricing is active. Do not use with real customers (ESTIMATOR_ENABLED=false).")
        tools.append(EstimateScopeTool(Estimator(pricing)))

    llm = OpenAICompatibleLLM(
        settings.llm_api_key, settings.llm_base_url, settings.llm_model,
        settings.llm_max_tokens, settings.llm_temperature,
    )
    agent = AgentOrchestrator(
        llm, ToolRegistry(tools),
        build_system_prompt(estimator_enabled=settings.estimator_enabled),
        settings.agent_max_steps, ReplyGuard(),
    )
    if not settings.admin_api_key:
        logger.info("ADMIN_API_KEY is not set: /api/admin/* endpoints are disabled.")
    conversations = ConversationRepository(db)
    return Container(
        chat=ChatService(agent, conversations, now, settings.history_max_messages),
        leads=lead_service,
        admin_api_key=settings.admin_api_key,
        db=db,
        purge_old_conversations=lambda: purge_expired_conversations(conversations, now(), settings.retention_days),
    )