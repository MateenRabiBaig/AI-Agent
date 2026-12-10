"""One chat turn: resolve session, load history, run the agent, persist. No HTTP, no SQL."""
import asyncio
import weakref
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable
from uuid import UUID, uuid4

from app.agent.history import trim_history
from app.agent.orchestrator import AgentOrchestrator
from app.agent.outcomes import ToolOutcome
from app.db.repositories import ConversationRepository
from app.tools.base import ToolContext


@dataclass(frozen=True)
class ChatResult:
    session_id: str
    reply: str
    tools_used: list[str]
    actions: list[ToolOutcome] = field(default_factory=list)


class ChatService:
    def __init__(self, agent: AgentOrchestrator, conversations: ConversationRepository,
                 now: Callable[[], datetime], max_history_messages: int = 24) -> None:
        self._agent = agent
        self._conversations = conversations
        self._now = now
        self._max_history = max_history_messages
        self._locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()

    async def aclose(self) -> None:
        await self._agent.aclose()

    def _resolve_session(self, session_id: str | None) -> tuple[str, list]:
        """Never trust a client-chosen id: only an existing, well-formed id is reused."""
        if session_id:
            try:
                canonical = str(UUID(session_id))
            except ValueError:
                canonical = None
            if canonical:
                history = self._conversations.get_messages(canonical)
                if history is not None:
                    return canonical, history
        return str(uuid4()), []

    async def handle(self, session_id: str | None, message: str) -> ChatResult:
        conv_id, _ = await asyncio.to_thread(self._resolve_session, session_id)
        lock = self._locks.get(conv_id)
        if lock is None:
            lock = self._locks[conv_id] = asyncio.Lock()
        async with lock:       # two requests on one session run one after the other, not interleaved
            history = await asyncio.to_thread(self._conversations.get_messages, conv_id) or []
            result = await self._agent.run(history, message, ToolContext(session_id=conv_id))
            await asyncio.to_thread(
                self._conversations.save, conv_id,
                trim_history(result.messages, self._max_history), self._now().isoformat())
        return ChatResult(conv_id, result.reply, result.tools_used, result.outcomes)