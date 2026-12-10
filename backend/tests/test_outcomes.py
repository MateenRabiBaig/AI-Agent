import json

import pytest

from app.agent.llm import LLMResponse, ToolCall
from app.agent.orchestrator import AgentOrchestrator
from app.agent.outcomes import ToolOutcome, tool_succeeded
from app.db.database import Database
from app.db.repositories import ConsultationRepository, ConversationRepository, LeadRepository
from app.services.chat_service import ChatService
from app.services.estimator import Estimator
from app.services.lead_service import LeadService
from app.tools.datetime_tool import CurrentDateTimeTool
from app.tools.estimate_tool import EstimateScopeTool
from app.tools.lead_tools import CaptureLeadTool, RequestConsultationTool
from app.tools.registry import ToolRegistry
from tests.helpers import IDS, IST, datetime, make_config

NOW = lambda: datetime(2026, 12, 8, 10, 0, tzinfo=IST)


@pytest.mark.parametrize("output, is_error, expected", [
    ('{"saved": true, "lead_id": 1}', False, True),
    ('{"saved": false, "problems": ["consent"]}', False, False),          # refused save
    ('{"estimable": true, "cost": {}}', False, True),
    ('{"estimable": false, "reason": "x"}', False, False),                # nothing was estimated
    ('{"error": "Unknown tool"}', False, False),
    ('{"error": "bad", "valid_features": []}', False, False),
    ('{"results": [], "note": "No matching entries"}', False, True),      # a search that found nothing still worked
    ('{"services": []}', False, True),
    ('{"iso": "2026-12-08"}', False, True),
    ('{"saved": true}', True, False),                                     # the registry flagged an exception
    ("not json", False, False),
    ("[1, 2]", False, False),
    ('"text"', False, False),
    (None, False, False),
])
def test_tool_succeeded(output, is_error, expected):
    assert tool_succeeded(output, is_error) is expected


def real_rig(tmp_path, responses):
    db = Database(tmp_path / "o.db"); db.migrate()
    leads = LeadService(LeadRepository(db), ConsultationRepository(db), IDS, NOW)
    registry = ToolRegistry([CurrentDateTimeTool(), CaptureLeadTool(leads, sorted(IDS)), RequestConsultationTool(leads),
                             EstimateScopeTool(Estimator(make_config()))])

    class Script:
        def __init__(self): self._r = iter(responses)
        async def complete(self, system, messages, tools): return next(self._r)

    agent = AgentOrchestrator(Script(), registry, "sys", 5)
    return ChatService(agent, ConversationRepository(db), NOW)


def call(name, args, raw=None):
    return LLMResponse(tool_calls=[ToolCall("t", name, raw if raw is not None else json.dumps(args), args)])


GOOD = {"name": "Asha Rao", "email": "a@x.com", "requirement": "school app please"}


@pytest.mark.asyncio
async def test_declined_consent_is_reported_as_not_ok_even_though_the_tool_ran(tmp_path):
    chat = real_rig(tmp_path, [call("capture_lead", {**GOOD, "consent": False}), LLMResponse(text="Understood.")])
    r = await chat.handle(None, "my details")
    assert r.tools_used == ["capture_lead"] and r.actions == [ToolOutcome("capture_lead", False)]


@pytest.mark.asyncio
async def test_a_real_save_is_reported_ok(tmp_path):
    chat = real_rig(tmp_path, [call("capture_lead", {**GOOD, "consent": True}), LLMResponse(text="Recorded.")])
    assert (await chat.handle(None, "yes")).actions == [ToolOutcome("capture_lead", True)]


@pytest.mark.asyncio
async def test_a_consultation_before_details_is_not_ok(tmp_path):
    chat = real_rig(tmp_path, [call("request_consultation", {"preferred_date": "2026-12-10", "time_window": "morning"}),
                               LLMResponse(text="I need your details first.")])
    assert (await chat.handle(None, "book it")).actions == [ToolOutcome("request_consultation", False)]


@pytest.mark.asyncio
async def test_not_estimable_service_vs_a_real_estimate(tmp_path):
    chat = real_rig(tmp_path, [call("estimate_scope", {"service_id": "chips"}), LLMResponse(text="Cannot size that."),
                               call("estimate_scope", {"service_id": "web"}), LLMResponse(text="Here you go.")])
    r1 = await chat.handle(None, "chip estimate")
    r2 = await chat.handle(r1.session_id, "web estimate")
    assert r1.actions == [ToolOutcome("estimate_scope", False)] and r2.actions == [ToolOutcome("estimate_scope", True)]


@pytest.mark.asyncio
async def test_unknown_tool_and_invalid_json_arguments_are_not_ok(tmp_path):
    chat = real_rig(tmp_path, [LLMResponse(tool_calls=[ToolCall("a", "nope", "{}", {}), ToolCall("b", "capture_lead", "{bad", None)]),
                               LLMResponse(text="Sorry.")])
    r = await chat.handle(None, "x")
    assert r.actions == [ToolOutcome("nope", False), ToolOutcome("capture_lead", False)]


@pytest.mark.asyncio
async def test_outcomes_line_up_with_tools_used_and_a_plain_reply_has_none(tmp_path):
    chat = real_rig(tmp_path, [LLMResponse(tool_calls=[ToolCall("a", "get_current_datetime", "{}", {}),
                                                      ToolCall("b", "capture_lead", json.dumps({**GOOD, "consent": True}), {**GOOD, "consent": True})]),
                               LLMResponse(text="Done."), LLMResponse(text="Just text.")])
    r1 = await chat.handle(None, "x")
    assert [a.tool for a in r1.actions] == r1.tools_used == ["get_current_datetime", "capture_lead"]
    assert (await chat.handle(r1.session_id, "thanks")).actions == []