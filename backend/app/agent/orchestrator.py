import json
import logging
from dataclasses import dataclass, field
from typing import Any

from app.agent.guard import ReplyGuard
from app.agent.llm import LLMClient
from app.agent.outcomes import ToolOutcome, tool_succeeded
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

FALLBACK_REPLY = "I'm having trouble completing that. Could you rephrase or try again?"
SAFE_REPLY = (
    "I want to be careful here: I can't confirm bookings, promise follow-up times or quote prices myself. "
    "Please use the company's contact details on the website to confirm, or ask me something else about "
    "Shellsort's services."
)


@dataclass
class AgentResult:
    reply: str
    messages: list[dict[str, Any]]
    tools_used: list[str] = field(default_factory=list)
    outcomes: list[ToolOutcome] = field(default_factory=list)      # one per tool call, same order as tools_used


class AgentOrchestrator:
    def __init__(self, llm: LLMClient, registry: ToolRegistry, system_prompt: str, max_steps: int,
                 guard: ReplyGuard | None = None) -> None:
        self._llm = llm
        self._registry = registry
        self._system = system_prompt
        self._max_steps = max_steps
        self._guard = guard

    async def run(self, history: list[dict[str, Any]], user_message: str,
                  context: ToolContext | None = None) -> AgentResult:
        messages = [*history, {"role": "user", "content": user_message}]
        tools_used: list[str] = []
        outcomes: list[ToolOutcome] = []

        for step in range(self._max_steps):
            resp = await self._llm.complete(self._system, messages, self._registry.schemas())

            if not resp.tool_calls:
                reply = await self._checked_reply(resp.text.strip(), messages)
                messages.append({"role": "assistant", "content": reply})
                return AgentResult(reply, messages, tools_used, outcomes)

            messages.append(resp.to_message())
            for call in resp.tool_calls:
                shown = "<redacted>" if self._registry.is_sensitive(call.name) else call.raw_arguments
                logger.info("step=%d tool=%s args=%s", step, call.name, shown)
                if call.arguments is None:
                    output, failed = json.dumps({"error": "Arguments were not valid JSON. Retry with a valid JSON object."}), True
                else:
                    output, failed = await self._registry.execute(call.name, call.arguments, context)
                tools_used.append(call.name)
                outcomes.append(ToolOutcome(call.name, tool_succeeded(output, failed)))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": output})

        logger.warning("Agent hit max_steps=%d", self._max_steps)
        messages.append({"role": "assistant", "content": FALLBACK_REPLY})
        return AgentResult(FALLBACK_REPLY, messages, tools_used, outcomes)

    async def aclose(self) -> None:
        close = getattr(self._llm, "aclose", None)      # optional: test doubles need not implement it
        if close is not None:
            await close()

    async def _checked_reply(self, draft: str, messages: list[dict[str, Any]]) -> str:
        """Return the draft if it passes the guard; otherwise one rewrite, then a safe fallback.

        The rejected draft and the correction are NOT added to the stored conversation.
        """
        if not draft:
            return FALLBACK_REPLY
        if self._guard is None:
            return draft
        problems = self._guard.check(draft, messages)
        if not problems:
            return draft

        logger.warning("Reply guard rejected a draft: %s", "; ".join(problems))
        correction = (
            "Your draft reply cannot be sent because " + "; and ".join(problems) + ". "
            "Rewrite the reply to the visitor without those claims. Do not mention this correction."
        )
        trial = [*messages, {"role": "assistant", "content": draft}, {"role": "user", "content": correction}]
        retry = await self._llm.complete(self._system, trial, [])      # rewrite only: no tools
        revised = retry.text.strip()
        if revised and not self._guard.check(revised, messages):
            return revised
        logger.warning("Reply guard: the rewrite also failed; using the safe fallback reply")
        return SAFE_REPLY