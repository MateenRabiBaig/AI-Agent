import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import APIError, AsyncOpenAI

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Raised when the LLM provider fails (rate limit, outage, bad key)."""


@dataclass
class ToolCall:
    id: str
    name: str
    raw_arguments: str
    arguments: dict[str, Any] | None   # None = model sent invalid JSON
    extra_content: dict[str, Any] | None = None


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)

    def to_message(self) -> dict[str, Any]:
        """Assistant message in OpenAI format, safe to append to history."""
        msg: dict[str, Any] = {"role": "assistant", "content": self.text or None}
        if self.tool_calls:
            tool_calls = []
            for call in self.tool_calls:
                payload = {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.raw_arguments or "{}"},
                }
                if call.extra_content is not None:
                    payload["extra_content"] = call.extra_content
                tool_calls.append(payload)
            msg["tool_calls"] = tool_calls
        return msg


class LLMClient(Protocol):
    async def complete(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMResponse: ...


class OpenAICompatibleLLM:
    """Works with Groq, Gemini (OpenAI endpoint), OpenAI, Ollama, etc."""

    def __init__(self, api_key: str, base_url: str, model: str,
                 max_tokens: int, temperature: float) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=3)
        self._model = model
        self._max_tokens = max_tokens
        self._temperature = temperature

    async def aclose(self) -> None:
        """Release the HTTP connection pool. Must run while the event loop is still alive."""
        await self._client.close()

    async def complete(self, system, messages, tools) -> LLMResponse:
        try:
            resp = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "system", "content": system}, *messages],
                tools=tools or None,
                tool_choice="auto" if tools else None,
                max_tokens=self._max_tokens,
                temperature=self._temperature,
            )
        except APIError as exc:
            logger.error("LLM provider error: %s", exc)
            raise LLMError(str(exc)) from exc

        msg = resp.choices[0].message
        calls: list[ToolCall] = []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    args = None
            except json.JSONDecodeError:
                args = None
            # Gemini can require its thought signature when replaying the call.
            extra_content = (tc.model_extra or {}).get("extra_content")
            calls.append(ToolCall(tc.id, tc.function.name, raw, args, extra_content))
        return LLMResponse(text=msg.content or "", tool_calls=calls)
