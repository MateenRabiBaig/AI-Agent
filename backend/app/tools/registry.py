import json
import logging
from typing import Any

from app.tools.base import Tool, ToolContext

logger = logging.getLogger(__name__)


class ToolRegistry:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {t.name: t for t in tools}

    def schemas(self) -> list[dict[str, Any]]:
        return [t.to_llm_schema() for t in self._tools.values()]

    def is_sensitive(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.sensitive)

    async def execute(self, name: str, args: dict[str, Any],
                      context: ToolContext | None = None) -> tuple[str, bool]:
        """Returns (json_string, is_error)."""
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"Unknown tool: {name}"}), True
        try:
            # context goes LAST so a model-supplied "context" argument can never override it
            result = await tool.run(**{**args, "context": context})
            return json.dumps(result, default=str), False
        except Exception as exc:  # tool failures must not kill the conversation
            logger.exception("Tool %s failed", name)
            return json.dumps({"error": str(exc)}), True