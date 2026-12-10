import logging

import pytest

from app.agent.llm import LLMResponse, ToolCall
from app.agent.orchestrator import AgentOrchestrator
from app.tools.base import Tool, ToolContext
from app.tools.registry import ToolRegistry


class ScriptedLLM:
    def __init__(self, responses): self._r = iter(responses)
    async def complete(self, system, messages, tools): return next(self._r)


class WhoAmI(Tool):
    name = "whoami"
    description = "x"
    input_schema = {"type": "object", "properties": {}}

    async def run(self, context=None, **kwargs):
        return {"session": context.session_id if context else None}


class Secret(Tool):
    name = "secret"
    description = "x"
    input_schema = {"type": "object", "properties": {}}
    sensitive = True

    async def run(self, **kwargs):
        return {"ok": True}


class Capture(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, record): self.lines.append(record.getMessage())


def agent_for(tool, args_json):
    llm = ScriptedLLM([LLMResponse(tool_calls=[ToolCall("t1", tool.name, args_json, {})]), LLMResponse(text="done")])
    return AgentOrchestrator(llm, ToolRegistry([tool]), "sys", 3)


@pytest.mark.asyncio
async def test_context_reaches_the_tool():
    result = await agent_for(WhoAmI(), "{}").run([], "hi", ToolContext("sess-42"))
    tool_msg = next(m for m in result.messages if m["role"] == "tool")
    assert '"sess-42"' in tool_msg["content"]


@pytest.mark.asyncio
async def test_model_supplied_context_argument_cannot_override_real_context():
    result = await agent_for(WhoAmI(), '{"context": "evil"}').run([], "hi", ToolContext("sess-42"))
    tool_msg = next(m for m in result.messages if m["role"] == "tool")
    assert '"sess-42"' in tool_msg["content"] and "evil" not in tool_msg["content"]


@pytest.mark.asyncio
async def test_sensitive_tool_arguments_are_not_logged_but_normal_ones_are():
    handler = Capture()
    log = logging.getLogger("app.agent.orchestrator")
    log.addHandler(handler); log.setLevel(logging.INFO)
    try:
        await agent_for(Secret(), '{"email": "private@x.com"}').run([], "hi")
        await agent_for(WhoAmI(), '{"visible": "yes"}').run([], "hi")
    finally:
        log.removeHandler(handler)
    text = "\n".join(handler.lines)
    assert "private@x.com" not in text and "<redacted>" in text
    assert '"visible"' in text