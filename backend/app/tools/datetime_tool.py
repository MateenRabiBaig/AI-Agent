from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo
from app.tools.base import Tool

class CurrentDateTimeTool(Tool):
    name = "get_current_datetime"
    description = (
        "Returns the current date and time in the company's local timezone. Use before "
        "suggesting consultation dates or interpreting relative dates like 'next week'."
    )
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, tz_name: str = "Asia/Kolkata") -> None:
        self._tz_name = tz_name
        self._tz = ZoneInfo(tz_name)

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        now = datetime.now(self._tz)
        return {"iso": now.isoformat(), "weekday": now.strftime("%A"), "timezone": self._tz_name}