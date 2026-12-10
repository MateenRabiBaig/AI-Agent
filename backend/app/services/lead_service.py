"""Validation and rules for leads and consultation requests. No SQL, no LLM."""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable

from app.db.repositories import ConsultationRepository, LeadRepository

CONSENT_STATEMENT = (
    "Visitor agreed in the chat to have their contact details and requirement recorded "
    "so that Shellsort Technologies can follow up."
)
TIME_WINDOWS = ("morning", "afternoon", "evening")

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


class ValidationFailed(Exception):
    """Input the visitor can fix. `problems` are phrased so the agent can relay them."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class CaptureResult:
    lead_id: int
    created: bool


def _clean(value: Any, max_len: int) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()[:max_len]


class LeadService:
    def __init__(self, leads: LeadRepository, consultations: ConsultationRepository,
                 known_service_ids: set[str], now: Callable[[], datetime],
                 max_consultations_per_lead: int = 3, booking_window_days: int = 60) -> None:
        self._leads = leads
        self._consultations = consultations
        self._service_ids = known_service_ids
        self._now = now                      # injected so tests control the clock
        self._max_consultations = max_consultations_per_lead
        self._window_days = booking_window_days

    def capture(self, conversation_id: str, *, name: Any, requirement: Any, consent: Any,
                email: Any = None, phone: Any = None, service_id: Any = None) -> CaptureResult:
        problems: list[str] = []
        if consent is not True:
            problems.append("Explicit consent is required: ask the visitor whether their details may be "
                            "recorded for follow-up, and only proceed after a clear yes.")
        name_c = _clean(name, 100)
        if len(name_c) < 2:
            problems.append("A name is required.")

        email_c = _clean(email, 254).lower() or None
        if email_c and not _EMAIL.match(email_c):
            problems.append("The email address does not look valid.")
        phone_c = None
        if _clean(phone, 40):
            digits = re.sub(r"\D", "", str(phone))
            if not 7 <= len(digits) <= 15:
                problems.append("The phone number should have 7 to 15 digits.")
            else:
                phone_c = ("+" if str(phone).strip().startswith("+") else "") + digits
        if not email_c and not phone_c and not any("email" in p or "phone" in p for p in problems):
            problems.append("At least one contact method (email or phone) is required.")

        requirement_c = _clean(requirement, 1000)
        if len(requirement_c) < 5:
            problems.append("A short summary of what the visitor needs is required.")
        service_c = _clean(service_id, 100) or None
        if service_c and service_c not in self._service_ids:
            problems.append(f"Unknown service_id. Valid values: {sorted(self._service_ids)}.")
        if problems:
            raise ValidationFailed(problems)

        lead_id, created = self._leads.upsert_for_conversation(
            conversation_id, name=name_c, email=email_c, phone=phone_c, service_id=service_c,
            requirement=requirement_c, consent_statement=CONSENT_STATEMENT, now=self._now().isoformat())
        return CaptureResult(lead_id, created)

    def request_consultation(self, conversation_id: str, *, preferred_date: Any,
                             time_window: Any, note: Any = None) -> int:
        lead = self._leads.get_by_conversation(conversation_id)
        if lead is None:
            raise ValidationFailed(["No contact details have been recorded in this conversation yet. "
                                    "Collect them (with consent) first."])
        problems: list[str] = []
        today = self._now().date()
        parsed: date | None = None
        try:
            parsed = date.fromisoformat(str(preferred_date).strip())
        except ValueError:
            problems.append("preferred_date must be a real date in YYYY-MM-DD format.")
        if parsed is not None:
            if parsed < today:
                problems.append(f"preferred_date is in the past (today is {today.isoformat()}).")
            elif parsed > today + timedelta(days=self._window_days):
                problems.append(f"preferred_date must be within the next {self._window_days} days.")
        window = str(time_window).strip().lower()
        if window not in TIME_WINDOWS:
            problems.append(f"time_window must be one of {list(TIME_WINDOWS)}.")
        if not problems and self._consultations.count_for_lead(lead.id) >= self._max_consultations:
            problems.append(f"At most {self._max_consultations} consultation requests can be recorded per visitor.")
        if problems:
            raise ValidationFailed(problems)
        return self._consultations.add(lead.id, parsed.isoformat(), window, _clean(note, 500) or None,
                                       self._now().isoformat())

    def list_leads(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._leads.list_with_consultations(limit)