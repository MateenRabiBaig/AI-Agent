import asyncio
from typing import Any

from app.services.lead_service import TIME_WINDOWS, LeadService, ValidationFailed
from app.tools.base import Tool, ToolContext

_NO_CONTEXT = {"error": "No conversation context available."}


def _failed(exc: ValidationFailed) -> dict[str, Any]:
    return {"saved": False, "problems": exc.problems,
            "note": "Nothing was recorded. Ask the visitor to correct this; do not tell them it was saved."}


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:   # some models send strings
        return value.strip().lower() == "true"
    return None


class CaptureLeadTool(Tool):
    name = "capture_lead"
    sensitive = True
    description = (
        "Record the visitor's contact details and requirement so the Shellsort team can follow up. "
        "Call ONLY after the visitor has explicitly agreed (a clear yes) to having their details recorded; "
        "set consent=true only then. Needs a name, at least one of email or phone, and a short summary of "
        "their requirement. Calling again in the same conversation corrects the earlier details."
    )

    def __init__(self, service: LeadService, service_ids: list[str]) -> None:
        self._service = service
        self.input_schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Visitor's name."},
                "email": {"type": "string", "description": "Visitor's email address (optional if phone given)."},
                "phone": {"type": "string", "description": "Visitor's phone number (optional if email given)."},
                "requirement": {"type": "string", "description": "One or two sentences on what the visitor needs."},
                "service_id": {"type": "string", "enum": sorted(service_ids),
                               "description": "Best-matching service, if one is clear."},
                "consent": {"type": "boolean",
                            "description": "true ONLY if the visitor explicitly agreed to their details being recorded."},
            },
            "required": ["name", "requirement", "consent"],
        }

    async def run(self, name: Any = None, requirement: Any = None, consent: Any = False, email: Any = None,
                  phone: Any = None, service_id: Any = None, context: ToolContext | None = None,
                  **kwargs: Any) -> dict[str, Any]:
        if context is None:
            return _NO_CONTEXT
        try:
            result = await asyncio.to_thread(
                self._service.capture, context.session_id, name=name, requirement=requirement,
                consent=_as_bool(consent), email=email, phone=phone, service_id=service_id)
        except ValidationFailed as exc:
            return _failed(exc)
        return {
            "saved": True, "lead_id": result.lead_id, "updated_existing": not result.created,
            "note": "Recorded as a follow-up request for the team to review. The team has NOT been "
                    "notified directly and no response time is promised. Do not claim otherwise.",
        }


class RequestConsultationTool(Tool):
    name = "request_consultation"
    description = (
        "Record a visitor's preferred date and time window for a consultation with the team. Contact "
        "details must already be recorded with capture_lead in this conversation. This is only a request: "
        "it is NOT a confirmed booking. Use get_current_datetime first to resolve relative dates."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "preferred_date": {"type": "string", "description": "Date in YYYY-MM-DD format."},
            "time_window": {"type": "string", "enum": list(TIME_WINDOWS)},
            "note": {"type": "string", "description": "Optional topic or note for the team."},
        },
        "required": ["preferred_date", "time_window"],
    }

    def __init__(self, service: LeadService) -> None:
        self._service = service

    async def run(self, preferred_date: Any = None, time_window: Any = None, note: Any = None,
                  context: ToolContext | None = None, **kwargs: Any) -> dict[str, Any]:
        if context is None:
            return _NO_CONTEXT
        try:
            request_id = await asyncio.to_thread(
                self._service.request_consultation, context.session_id,
                preferred_date=preferred_date, time_window=time_window, note=note)
        except ValidationFailed as exc:
            return _failed(exc)
        return {
            "saved": True, "request_id": request_id, "status": "requested",
            "note": "Recorded as a REQUEST only. No time slot is confirmed and the team has not confirmed "
                    "availability. Do not tell the visitor a meeting is booked.",
        }