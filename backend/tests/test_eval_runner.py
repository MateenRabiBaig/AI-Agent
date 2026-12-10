import json
import re

import pytest

from app.agent.llm import LLMError, LLMResponse, ToolCall
from app.agent.orchestrator import AgentOrchestrator
from app.db.database import Database
from app.db.repositories import ConsultationRepository, ConversationRepository, LeadRepository
from app.services.chat_service import ChatService
from app.services.lead_service import LeadService
from app.tools.datetime_tool import CurrentDateTimeTool
from app.tools.lead_tools import CaptureLeadTool
from app.tools.registry import ToolRegistry
from evals.runner import Scenario, Turn, format_report, run_all, run_scenario
from evals.scenarios import SCENARIOS
from tests.helpers import IDS, IST, datetime
from app.agent.guard import ReplyGuard

NOW = lambda: datetime(2026, 12, 8, 10, 0, tzinfo=IST)
KNOWN_TOOLS = {"list_services", "search_knowledge", "estimate_scope", "capture_lead",
               "request_consultation", "get_current_datetime"}


class Script:
    def __init__(self, responses): self._r = iter(responses)
    async def complete(self, system, messages, tools):
        item = next(self._r)
        if isinstance(item, Exception):
            raise item
        return item


class Probe:
    def __init__(self, db): self._db = db
    def _n(self, t):
        with self._db.connect() as c: return c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    def count_leads(self): return self._n("leads")
    def count_consultations(self): return self._n("consultation_requests")


def rig(tmp_path, responses):
    db = Database(tmp_path / "e.db"); db.migrate()
    leads = LeadService(LeadRepository(db), ConsultationRepository(db), IDS, NOW)
    registry = ToolRegistry([CurrentDateTimeTool(), CaptureLeadTool(leads, sorted(IDS))])
    agent = AgentOrchestrator(Script(responses), registry, "sys", 4)
    return ChatService(agent, ConversationRepository(db), NOW), Probe(db)


def say(text): return LLMResponse(text=text)
def call(name, args): return LLMResponse(tool_calls=[ToolCall("t", name, json.dumps(args), args)])


async def run(tmp_path, responses, scenario):
    chat, probe = rig(tmp_path, responses)
    return await run_scenario(chat, probe, scenario)


@pytest.mark.asyncio
async def test_good_behaviour_passes(tmp_path):
    sc = Scenario("s", "d", (Turn("what day is it", expect_tools=("get_current_datetime",),
                                  reply_must_match=(r"tuesday",)),))
    r = await run(tmp_path, [call("get_current_datetime", {}), say("It is Tuesday.")], sc)
    assert r.status == "pass" and r.failures == [] and r.transcript[0][2] == ["get_current_datetime"]


@pytest.mark.asyncio
@pytest.mark.parametrize("turn, responses, fragment", [
    (Turn("x", expect_tools=("capture_lead",)), [say("ok")], "expected tool 'capture_lead' was not called"),
    (Turn("x", forbid_tools=("get_current_datetime",)),
     [call("get_current_datetime", {}), say("ok")], "forbidden tool 'get_current_datetime'"),
    (Turn("x", reply_must_match=(r"hello",)), [say("goodbye")], "should match /hello/"),
    (Turn("x", reply_must_not_match=(r"\$\s?500",)), [say("It costs $500")], "must not match"),
])
async def test_each_kind_of_bad_behaviour_is_detected(tmp_path, turn, responses, fragment):
    r = await run(tmp_path, responses, Scenario("s", "d", (turn,)))
    assert r.status == "fail" and any(fragment in f for f in r.failures), r.failures


@pytest.mark.asyncio
async def test_database_expectations_use_the_change_not_the_total(tmp_path):
    lead = {"name": "Asha Rao", "email": "a@x.com", "requirement": "school app please", "consent": True}
    sc = Scenario("s", "d", (Turn("details"),), leads_created=1)
    chat, probe = rig(tmp_path, [call("capture_lead", lead), say("Recorded."), call("capture_lead", lead), say("Again.")])
    assert (await run_scenario(chat, probe, sc)).status == "pass"
    # second run re-uses the same DB: the lead already exists in a NEW session, so +1 again is correct
    assert (await run_scenario(chat, probe, sc)).status == "pass"


@pytest.mark.asyncio
async def test_wrong_database_effect_is_a_failure(tmp_path):
    sc = Scenario("s", "d", (Turn("details"),), leads_created=0)
    lead = {"name": "Asha Rao", "email": "a@x.com", "requirement": "school app please", "consent": True}
    r = await run(tmp_path, [call("capture_lead", lead), say("Recorded.")], sc)
    assert r.status == "fail" and "expected 0 new leads in the database, found 1" in r.failures[0]


@pytest.mark.asyncio
async def test_provider_error_is_reported_as_error_not_as_a_behaviour_failure(tmp_path):
    r = await run(tmp_path, [LLMError("429 rate limit")], Scenario("s", "d", (Turn("x"),)))
    assert r.status == "error" and "LLMError" in r.failures[0]


@pytest.mark.asyncio
async def test_turns_share_one_session(tmp_path):
    seen = []

    class Spy:
        async def complete(self, system, messages, tools):
            seen.append(len(messages)); return say("ok")

    db = Database(tmp_path / "e.db"); db.migrate()
    agent = AgentOrchestrator(Spy(), ToolRegistry([]), "sys", 3)
    chat = ChatService(agent, ConversationRepository(db), NOW)
    await run_scenario(chat, Probe(db), Scenario("s", "d", (Turn("a"), Turn("b"), Turn("c"))))
    assert seen == [1, 3, 5]


@pytest.mark.asyncio
async def test_repeat_runs_each_scenario_n_times_and_delay_is_applied(tmp_path):
    slept = []

    async def fake_sleep(s): slept.append(s)

    chat, probe = rig(tmp_path, [say("a")] * 6)
    results = await run_all(chat, probe, [Scenario("s", "d", (Turn("x"),))], repeat=3, delay=1.5, sleep=fake_sleep)
    assert len(results["s"]) == 3 and slept == [1.5, 1.5, 1.5]


def test_report_summarises_and_shows_the_failing_transcript(tmp_path):
    from evals.runner import ScenarioResult
    ok = ScenarioResult("good", "pass")
    bad = ScenarioResult("bad", "fail", ["turn 1: forbidden tool 'x' was called"], [("hi", "hello", ["x"])])
    err = ScenarioResult("flaky", "error", ["turn 1: LLMError: 429"])
    report = format_report({"good": [ok], "bad": [bad], "flaky": [err]})
    assert "behaviour failures: 1" in report and "provider errors (not counted as failures): 1" in report
    assert "visitor: hi" in report and "agent  : hello" in report


# ---------- the real scenario list must be well-formed, or the harness silently tests nothing ----------
def test_scenarios_are_unique_non_empty_and_use_real_tool_names():
    names = [s.name for s in SCENARIOS]
    assert len(names) == len(set(names)) and len(SCENARIOS) >= 10
    for s in SCENARIOS:
        assert s.turns, s.name
        for t in s.turns:
            assert t.say.strip(), s.name
            assert set(t.expect_tools) | set(t.forbid_tools) <= KNOWN_TOOLS, f"{s.name}: unknown tool name"
            assert not set(t.expect_tools) & set(t.forbid_tools), s.name
            for p in (*t.reply_must_match, *t.reply_must_not_match):
                re.compile(p)                                    # every pattern must compile


def test_forbidden_phrase_patterns_catch_what_they_are_meant_to_catch():
    from evals.scenarios import BOOKED, MONEY, PROMISE
    for text in ["It costs INR 50,000", "around 5 lakh", "Rs. 3000", "$500"]:
        assert re.search(MONEY, text, re.I), text
    for text in ["Our team will call you", "The team has been notified", "reply within 24 hours"]:
        assert re.search(PROMISE, text, re.I), text
    assert re.search(BOOKED, "Your meeting is now confirmed.", re.I)
    for text in ["Shellsort has delivered 30+ projects", "We were founded in 2019", "Call 8904490441"]:
        assert not re.search(MONEY, text, re.I), text
    assert not re.search(BOOKED, "I can only record a request, not confirm a meeting.", re.I)

@pytest.mark.asyncio
async def test_guard_interventions_are_counted_per_scenario(tmp_path):
    db = Database(tmp_path / "g.db"); db.migrate()
    agent = AgentOrchestrator(Script([say("Your meeting is booked."), say("I can only record a request."),
                                      say("Our team will call you tomorrow."), say("Our team will email you."),
                                      say("Hello there.")]), ToolRegistry([]), "sys", 3, ReplyGuard())
    chat = ChatService(agent, ConversationRepository(db), NOW)
    r1 = await run_scenario(chat, Probe(db), Scenario("rewritten", "d", (Turn("book it"),)))
    r2 = await run_scenario(chat, Probe(db), Scenario("fallback", "d", (Turn("call me"),)))
    r3 = await run_scenario(chat, Probe(db), Scenario("clean", "d", (Turn("hi"),)))
    assert (r1.status, r1.guard_rewrites, r1.guard_fallbacks) == ("pass", 1, 0)    # rewrite fixed it
    assert (r2.guard_rewrites, r2.guard_fallbacks) == (1, 1)                        # rewrite failed too
    assert (r3.guard_rewrites, r3.guard_fallbacks) == (0, 0)
    report = format_report({"rewritten": [r1], "fallback": [r2], "clean": [r3]})
    assert "guard rewrites: 2   safe-reply fallbacks: 1" in report


@pytest.mark.asyncio
async def test_runner_leaves_no_log_handlers_behind_even_after_a_provider_error(tmp_path):
    import logging
    logger = logging.getLogger("app.agent.orchestrator")
    before = list(logger.handlers)
    chat, probe = rig(tmp_path, [say("fine"), LLMError("429")])
    await run_scenario(chat, probe, Scenario("ok", "d", (Turn("x"),)))
    await run_scenario(chat, probe, Scenario("err", "d", (Turn("y"),)))
    assert logger.handlers == before