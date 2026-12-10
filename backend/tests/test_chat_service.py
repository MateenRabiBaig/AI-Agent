import asyncio
import json
from datetime import datetime
from uuid import uuid4

import pytest

from app.agent.llm import LLMError, LLMResponse, ToolCall
from app.agent.orchestrator import AgentOrchestrator
from app.db.database import Database
from app.db.repositories import ConsultationRepository, ConversationRepository, LeadRepository
from app.services.chat_service import ChatService
from app.services.lead_service import LeadService
from app.tools.lead_tools import CaptureLeadTool
from app.tools.registry import ToolRegistry
from tests.helpers import IDS, IST

NOW = lambda: datetime(2026, 12, 8, 10, 0, tzinfo=IST)


class EchoLLM:
    """Answers with how many messages it was shown, so tests can see what history it received."""
    def __init__(self): self.seen = []
    async def complete(self, system, messages, tools):
        self.seen.append(len(messages))
        return LLMResponse(text=f"saw {len(messages)}")


class ScriptedLLM:
    def __init__(self, responses): self._r = iter(responses)
    async def complete(self, system, messages, tools): return next(self._r)


class FailingLLM:
    async def complete(self, system, messages, tools): raise LLMError("provider down")


def build(tmp_path, llm, tools=None, max_history=24):
    db = Database(tmp_path / "t.db"); db.migrate()
    agent = AgentOrchestrator(llm, ToolRegistry(tools or []), "sys", max_steps=4)
    return ChatService(agent, ConversationRepository(db), NOW, max_history), db


@pytest.mark.asyncio
async def test_new_session_then_history_continues(tmp_path):
    llm = EchoLLM()
    svc, _ = build(tmp_path, llm)
    r1 = await svc.handle(None, "hello")
    r2 = await svc.handle(r1.session_id, "and again")
    assert r2.session_id == r1.session_id
    assert llm.seen == [1, 3]                       # turn 2 saw: user, assistant, user


@pytest.mark.asyncio
async def test_history_survives_a_restart(tmp_path):
    llm = EchoLLM()
    svc1, _ = build(tmp_path, llm)
    r1 = await svc1.handle(None, "hello")
    svc2, _ = build(tmp_path, llm)                  # brand-new service + connections, same database file
    r2 = await svc2.handle(r1.session_id, "after restart")
    assert r2.session_id == r1.session_id and llm.seen == [1, 3]


@pytest.mark.asyncio
@pytest.mark.parametrize("forged", ["../../etc/passwd", "admin", "' OR 1=1 --", "", str(uuid4())])
async def test_client_chosen_or_unknown_session_ids_are_never_reused(tmp_path, forged):
    svc, _ = build(tmp_path, EchoLLM())
    r = await svc.handle(forged, "hi")
    assert r.session_id != forged and len(r.session_id) == 36


@pytest.mark.asyncio
async def test_concurrent_requests_on_one_session_are_serialised(tmp_path):
    llm = EchoLLM()
    svc, _ = build(tmp_path, llm)
    first = await svc.handle(None, "start")
    await asyncio.gather(svc.handle(first.session_id, "a"), svc.handle(first.session_id, "b"))
    assert sorted(llm.seen) == [1, 3, 5]            # second concurrent turn saw the first one's reply


@pytest.mark.asyncio
async def test_history_is_trimmed_when_saved(tmp_path):
    llm = EchoLLM()
    svc, db = build(tmp_path, llm, max_history=4)
    r = await svc.handle(None, "q0")
    for i in range(1, 8):
        await svc.handle(r.session_id, f"q{i}")
    saved = ConversationRepository(db).get_messages(r.session_id)
    assert len(saved) <= 5 and saved[0]["role"] == "user"
    assert saved[-1]["content"].startswith("saw")


@pytest.mark.asyncio
async def test_llm_failure_propagates_and_saves_nothing(tmp_path):
    svc, db = build(tmp_path, FailingLLM())
    with pytest.raises(LLMError):
        await svc.handle(None, "hi")
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_end_to_end_lead_capture_is_bound_to_the_real_session(tmp_path):
    db = Database(tmp_path / "t.db"); db.migrate()
    leads = LeadService(LeadRepository(db), ConsultationRepository(db), IDS, NOW)
    args = {"name": "Asha Rao", "email": "a@x.com", "requirement": "Need a school app", "consent": True,
            "context": "evil"}
    llm = ScriptedLLM([
        LLMResponse(tool_calls=[ToolCall("t1", "capture_lead", json.dumps(args), args)]),
        LLMResponse(text="Recorded."),
    ])
    agent = AgentOrchestrator(llm, ToolRegistry([CaptureLeadTool(leads, sorted(IDS))]), "sys", 4)
    svc = ChatService(agent, ConversationRepository(db), NOW)
    r = await svc.handle(None, "my details are ...")
    assert r.tools_used == ["capture_lead"] and r.reply == "Recorded."
    assert leads._leads.get_by_conversation(r.session_id).name == "Asha Rao"