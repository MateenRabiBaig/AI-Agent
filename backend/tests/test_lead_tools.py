import json

import pytest

from app.db.database import Database
from app.db.repositories import ConsultationRepository, LeadRepository
from app.services.lead_service import LeadService
from app.tools.base import ToolContext
from app.tools.lead_tools import CaptureLeadTool, RequestConsultationTool
from app.tools.registry import ToolRegistry
from tests.helpers import IDS, IST, datetime


def setup(tmp_path):
    db = Database(tmp_path / "t.db"); db.migrate()
    svc = LeadService(LeadRepository(db), ConsultationRepository(db), IDS,
                      lambda: datetime(2026, 12, 8, 10, 0, tzinfo=IST))
    return svc, ToolRegistry([CaptureLeadTool(svc, sorted(IDS)), RequestConsultationTool(svc)])


async def call(reg, name, args, session="s1"):
    out, is_error = await reg.execute(name, args, ToolContext(session))
    assert not is_error
    return json.loads(out)


GOOD = {"name": "Asha Rao", "email": "a@x.com", "requirement": "Need a school app", "consent": True}


@pytest.mark.asyncio
async def test_capture_then_consultation_flow_is_linked_by_server_side_session(tmp_path):
    svc, reg = setup(tmp_path)
    r = await call(reg, "capture_lead", GOOD)
    assert r["saved"] and "NOT been notified" in r["note"]
    c = await call(reg, "request_consultation", {"preferred_date": "2026-12-10", "time_window": "morning"})
    assert c["saved"] and c["status"] == "requested" and "REQUEST only" in c["note"]
    assert svc.list_leads()[0]["consultation_requests"][0]["preferred_date"] == "2026-12-10"


@pytest.mark.asyncio
async def test_no_consent_means_nothing_is_saved_and_model_is_told_so(tmp_path):
    svc, reg = setup(tmp_path)
    r = await call(reg, "capture_lead", {**GOOD, "consent": False})
    assert r["saved"] is False and "consent" in r["problems"][0].lower()
    assert "do not tell them it was saved" in r["note"].lower()
    assert svc.list_leads() == []


@pytest.mark.asyncio
async def test_consent_sent_as_string_true_is_accepted_but_other_strings_are_not(tmp_path):
    svc, reg = setup(tmp_path)
    assert (await call(reg, "capture_lead", {**GOOD, "consent": "true"}, "a"))["saved"]
    assert not (await call(reg, "capture_lead", {**GOOD, "consent": "maybe"}, "b"))["saved"]


@pytest.mark.asyncio
async def test_model_cannot_choose_or_spoof_the_session(tmp_path):
    svc, reg = setup(tmp_path)
    await call(reg, "capture_lead", {**GOOD, "context": "evil", "session_id": "other", "conversation_id": "other"}, "real")
    # the lead belongs to the server-provided session, and another session cannot attach consultations to it
    r = await call(reg, "request_consultation", {"preferred_date": "2026-12-10", "time_window": "morning"}, "other")
    assert r["saved"] is False and "contact details" in r["problems"][0]


@pytest.mark.asyncio
async def test_consultation_before_lead_is_refused(tmp_path):
    _, reg = setup(tmp_path)
    r = await call(reg, "request_consultation", {"preferred_date": "2026-12-10", "time_window": "morning"})
    assert r["saved"] is False


@pytest.mark.asyncio
async def test_missing_context_is_a_clean_error_not_a_crash(tmp_path):
    _, reg = setup(tmp_path)
    out, _ = await reg.execute("capture_lead", GOOD, None)
    assert "error" in json.loads(out)


def test_schema_shape_and_sensitivity_flag(tmp_path):
    _, reg = setup(tmp_path)
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in reg.schemas()}
    assert by_name["capture_lead"]["required"] == ["name", "requirement", "consent"]
    assert by_name["capture_lead"]["properties"]["consent"]["type"] == "boolean"
    assert by_name["request_consultation"]["properties"]["time_window"]["enum"] == ["morning", "afternoon", "evening"]
    assert reg.is_sensitive("capture_lead") and not reg.is_sensitive("request_consultation")