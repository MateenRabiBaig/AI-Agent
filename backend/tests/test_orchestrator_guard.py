import pytest

from app.agent.guard import ReplyGuard
from app.agent.llm import LLMResponse, ToolCall
from app.agent.orchestrator import SAFE_REPLY, AgentOrchestrator
from app.tools.datetime_tool import CurrentDateTimeTool
from app.tools.registry import ToolRegistry


class RecordingLLM:
    def __init__(self, responses):
        self._r = iter(responses)
        self.calls = []                                   # (messages, tools) for each call

    async def complete(self, system, messages, tools):
        self.calls.append((list(messages), list(tools)))
        return next(self._r)


def agent(llm, guard=True):
    return AgentOrchestrator(llm, ToolRegistry([CurrentDateTimeTool()]), "sys", 4, ReplyGuard() if guard else None)


BAD = "Great, your meeting is booked for Monday."
GOOD = "I've recorded that as a request; the team hasn't confirmed a time."


@pytest.mark.asyncio
async def test_clean_reply_costs_one_llm_call_and_is_unchanged():
    llm = RecordingLLM([LLMResponse(text="Shellsort builds web and mobile apps.")])
    result = await agent(llm).run([], "what do you do?")
    assert result.reply == "Shellsort builds web and mobile apps." and len(llm.calls) == 1


@pytest.mark.asyncio
async def test_bad_draft_is_rewritten_once_without_tools_and_never_stored():
    llm = RecordingLLM([LLMResponse(text=BAD), LLMResponse(text=GOOD)])
    result = await agent(llm).run([], "book it")
    assert result.reply == GOOD and len(llm.calls) == 2
    assert llm.calls[1][1] == []                                       # the rewrite call had no tools
    assert "cannot be sent" in llm.calls[1][0][-1]["content"]          # the model was told why
    stored = " ".join(str(m.get("content")) for m in result.messages)
    assert BAD not in stored and "cannot be sent" not in stored        # neither draft nor correction persisted
    assert result.messages[-1] == {"role": "assistant", "content": GOOD}


@pytest.mark.asyncio
async def test_second_violation_falls_back_to_safe_reply_not_a_loop():
    llm = RecordingLLM([LLMResponse(text=BAD), LLMResponse(text="Our team will call you tomorrow.")])
    result = await agent(llm).run([], "book it")
    assert result.reply == SAFE_REPLY and len(llm.calls) == 2          # exactly one retry, no loop


@pytest.mark.asyncio
async def test_empty_rewrite_also_falls_back():
    llm = RecordingLLM([LLMResponse(text=BAD), LLMResponse(text="")])
    assert (await agent(llm).run([], "book it")).reply == SAFE_REPLY


@pytest.mark.asyncio
async def test_guard_checks_the_final_reply_after_tool_use():
    llm = RecordingLLM([
        LLMResponse(tool_calls=[ToolCall("t1", "get_current_datetime", "{}", {})]),
        LLMResponse(text=BAD), LLMResponse(text=GOOD),
    ])
    result = await agent(llm).run([], "book it")
    assert result.reply == GOOD and result.tools_used == ["get_current_datetime"]


@pytest.mark.asyncio
async def test_without_a_guard_behaviour_is_unchanged():
    llm = RecordingLLM([LLMResponse(text=BAD)])
    assert (await agent(llm, guard=False).run([], "book it")).reply == BAD