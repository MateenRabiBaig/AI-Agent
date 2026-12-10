import pytest

from app.db.database import Database
from app.db.repositories import ConsultationRepository, LeadRepository
from app.services.lead_service import LeadService, ValidationFailed
from tests.helpers import IDS, IST, datetime


def make(tmp_path, hour=10):
    db = Database(tmp_path / "t.db")
    db.migrate()
    clock = lambda: datetime(2026, 12, 8, hour, 0, tzinfo=IST)       # Tuesday 8 Dec 2026
    return LeadService(LeadRepository(db), ConsultationRepository(db), IDS, clock), LeadRepository(db)


GOOD = dict(name="Asha Rao", requirement="Need a school management app", consent=True, email="Asha@Example.com")


def problems(svc, **over):
    with pytest.raises(ValidationFailed) as exc:
        svc.capture("c1", **{**GOOD, **over})
    return " | ".join(exc.value.problems)


def test_valid_capture_normalises_and_saves(tmp_path):
    svc, repo = make(tmp_path)
    res = svc.capture("c1", **GOOD, phone="+91 98765-43210", service_id="mobile-application-development")
    assert res.created
    rec = repo.get_by_conversation("c1")
    assert rec.email == "asha@example.com" and rec.phone == "+919876543210"


def test_second_capture_in_same_conversation_updates(tmp_path):
    svc, repo = make(tmp_path)
    a = svc.capture("c1", **GOOD)
    b = svc.capture("c1", **{**GOOD, "name": "Asha K"})
    assert a.lead_id == b.lead_id and not b.created
    assert repo.get_by_conversation("c1").name == "Asha K"


@pytest.mark.parametrize("consent", [False, None, "yes", 1, "true"])
def test_consent_must_be_literal_true(tmp_path, consent):
    svc, repo = make(tmp_path)
    assert "consent" in problems(svc, consent=consent).lower()
    assert repo.get_by_conversation("c1") is None                   # nothing stored


@pytest.mark.parametrize("over, fragment", [
    ({"name": ""}, "name"),
    ({"name": "A"}, "name"),
    ({"email": "not-an-email"}, "email"),
    ({"email": None}, "contact method"),
    ({"email": None, "phone": "123"}, "7 to 15 digits"),
    ({"requirement": "hi"}, "summary"),
    ({"service_id": "made-up"}, "Unknown service_id"),
])
def test_invalid_input_reports_what_to_fix(tmp_path, over, fragment):
    assert fragment in problems(make(tmp_path)[0], **over)


def test_all_problems_reported_together(tmp_path):
    msg = problems(make(tmp_path)[0], name="", consent=False, email="bad")
    assert "name" in msg and "consent" in msg.lower() and "email" in msg


def test_control_characters_and_overlong_text_are_cleaned(tmp_path):
    svc, repo = make(tmp_path)
    svc.capture("c1", **{**GOOD, "name": "Asha\x00\nRao", "requirement": "x" * 5000})
    rec = repo.get_by_conversation("c1")
    assert rec.name == "Asha Rao" and len(rec.requirement) == 1000


# ---------- consultations ----------
def with_lead(tmp_path, **kw):
    svc, repo = make(tmp_path, **kw)
    svc.capture("c1", **GOOD)
    return svc


def test_consultation_requires_a_lead_first(tmp_path):
    svc, _ = make(tmp_path)
    with pytest.raises(ValidationFailed) as exc:
        svc.request_consultation("c1", preferred_date="2026-12-10", time_window="morning")
    assert "contact details" in exc.value.problems[0]


def test_valid_consultation_is_recorded_as_requested(tmp_path):
    svc = with_lead(tmp_path)
    rid = svc.request_consultation("c1", preferred_date="2026-12-10", time_window="Afternoon", note="  pricing\n")
    row = svc.list_leads()[0]["consultation_requests"][0]
    assert rid == row["id"] and row["status"] == "requested"
    assert (row["preferred_date"], row["time_window"], row["note"]) == ("2026-12-10", "afternoon", "pricing")


@pytest.mark.parametrize("date_, window, fragment", [
    ("2026-12-07", "morning", "in the past"),
    ("2025-01-01", "morning", "in the past"),
    ("2027-03-01", "morning", "within the next 60 days"),
    ("next friday", "morning", "YYYY-MM-DD"),
    ("2026-02-30", "morning", "YYYY-MM-DD"),
    ("2026-12-10", "midnight", "time_window"),
])
def test_bad_consultation_inputs_are_rejected(tmp_path, date_, window, fragment):
    svc = with_lead(tmp_path)
    with pytest.raises(ValidationFailed) as exc:
        svc.request_consultation("c1", preferred_date=date_, time_window=window)
    assert fragment in " ".join(exc.value.problems)


def test_today_is_allowed_and_boundary_day_60_is_allowed(tmp_path):
    svc = with_lead(tmp_path)
    svc.request_consultation("c1", preferred_date="2026-12-08", time_window="evening")
    svc.request_consultation("c1", preferred_date="2027-02-06", time_window="evening")   # exactly +60 days


def test_company_timezone_decides_what_today_is(tmp_path):
    # 00:30 IST on 9 Dec is still 8 Dec in UTC. "Today" must follow the company clock (IST).
    db = Database(tmp_path / "tz.db"); db.migrate()
    clock = lambda: datetime(2026, 12, 9, 0, 30, tzinfo=IST)
    svc = LeadService(LeadRepository(db), ConsultationRepository(db), IDS, clock)
    svc.capture("c1", **GOOD)
    with pytest.raises(ValidationFailed):
        svc.request_consultation("c1", preferred_date="2026-12-08", time_window="morning")
    svc.request_consultation("c1", preferred_date="2026-12-09", time_window="morning")


def test_consultation_limit_per_lead(tmp_path):
    svc = with_lead(tmp_path)
    for _ in range(3):
        svc.request_consultation("c1", preferred_date="2026-12-10", time_window="morning")
    with pytest.raises(ValidationFailed) as exc:
        svc.request_consultation("c1", preferred_date="2026-12-10", time_window="morning")
    assert "At most 3" in exc.value.problems[0]