import pytest

from app.agent.llm import LLMResponse, ToolCall
from app.agent.orchestrator import AgentOrchestrator
from app.tools.datetime_tool import CurrentDateTimeTool
from app.tools.registry import ToolRegistry


class ScriptedLLM:
    def __init__(self, responses):
        self._responses = iter(responses)

    async def complete(self, system, messages, tools):
        return next(self._responses)


def _agent(responses, tools):
    return AgentOrchestrator(ScriptedLLM(responses), ToolRegistry(tools), "sys", max_steps=3)


@pytest.mark.asyncio
async def test_agent_calls_tool_then_answers():
    agent = _agent([
        LLMResponse(tool_calls=[ToolCall("t1", "get_current_datetime", "{}", {})]),
        LLMResponse(text="Done."),
    ], [CurrentDateTimeTool()])
    result = await agent.run([], "what day is it?")
    assert result.reply == "Done."
    assert result.tools_used == ["get_current_datetime"]
    assert any(m["role"] == "tool" for m in result.messages)


@pytest.mark.asyncio
async def test_unknown_tool_is_reported_not_crashed():
    agent = _agent([
        LLMResponse(tool_calls=[ToolCall("t1", "nope", "{}", {})]),
        LLMResponse(text="Sorry."),
    ], [])
    assert (await agent.run([], "hi")).reply == "Sorry."


@pytest.mark.asyncio
async def test_invalid_json_arguments_are_fed_back_to_model():
    agent = _agent([
        LLMResponse(tool_calls=[ToolCall("t1", "get_current_datetime", "{bad", None)]),
        LLMResponse(text="Recovered."),
    ], [CurrentDateTimeTool()])
    result = await agent.run([], "hi")
    tool_msg = next(m for m in result.messages if m["role"] == "tool")
    assert "not valid JSON" in tool_msg["content"]
    assert result.reply == "Recovered."


@pytest.mark.asyncio
async def test_step_cap_stops_runaway_loop():
    looping = [LLMResponse(tool_calls=[ToolCall(f"t{i}", "get_current_datetime", "{}", {})]) for i in range(5)]
    result = await _agent(looping, [CurrentDateTimeTool()]).run([], "loop")
    assert "trouble" in result.reply