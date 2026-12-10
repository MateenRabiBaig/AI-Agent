"""Did a tool call actually achieve something? Judged from what the tool returned, not from its name."""
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class ToolOutcome:
    tool: str
    ok: bool


def tool_succeeded(output: str, is_error: bool = False) -> bool:
    """False for errors, rejected saves (`saved: false`) and estimates that could not be produced.

    A lookup that simply found nothing still counts as having worked: the tool did its job.
    """
    if is_error:
        return False
    try:
        data = json.loads(output)
    except (TypeError, ValueError):
        return False
    if not isinstance(data, dict) or "error" in data:
        return False
    if "saved" in data:
        return data["saved"] is True
    if "estimable" in data:
        return data["estimable"] is True
    return True