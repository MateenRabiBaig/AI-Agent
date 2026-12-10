import pytest

from app.agent.llm import LLMResponse, OpenAICompatibleLLM
from app.agent.orchestrator import AgentOrchestrator
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.services.chat_service import ChatService
from app.tools.registry import ToolRegistry
from tests.helpers import IST, datetime


class ClosableLLM:
    def __init__(self): self.closed = False
    async def complete(self, system, messages, tools): return LLMResponse(text="ok")
    async def aclose(self): self.closed = True


class PlainLLM:                                    # a test double with no aclose(): must not break shutdown
    async def complete(self, system, messages, tools): return LLMResponse(text="ok")


@pytest.mark.asyncio
async def test_closing_the_chat_service_closes_the_llm_client(tmp_path):
    llm = ClosableLLM()
    db = Database(tmp_path / "t.db"); db.migrate()
    chat = ChatService(AgentOrchestrator(llm, ToolRegistry([]), "sys", 2), ConversationRepository(db),
                       lambda: datetime(2026, 12, 8, tzinfo=IST))
    await chat.aclose()
    assert llm.closed


@pytest.mark.asyncio
async def test_closing_an_llm_without_aclose_is_a_noop():
    await AgentOrchestrator(PlainLLM(), ToolRegistry([]), "sys", 2).aclose()


@pytest.mark.asyncio
async def test_real_client_wrapper_closes_its_http_client():
    llm = OpenAICompatibleLLM("key", "http://localhost:1", "model", 10, 0.0)
    assert not llm._client.is_closed()
    await llm.aclose()
    assert llm._client.is_closed()