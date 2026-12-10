from app.agent.history import trim_history


def turn(i, with_tool=False):
    msgs = [{"role": "user", "content": f"q{i}"}]
    if with_tool:
        msgs += [{"role": "assistant", "content": None, "tool_calls": [{"id": f"t{i}"}]},
                 {"role": "tool", "tool_call_id": f"t{i}", "content": "{}"}]
    msgs.append({"role": "assistant", "content": f"a{i}"})
    return msgs


def flat(turns):
    return [m for t in turns for m in t]


def test_short_history_is_untouched():
    h = flat([turn(1), turn(2)])
    assert trim_history(h, 24) == h


def test_trim_starts_on_a_user_message_and_never_orphans_tool_results():
    h = flat([turn(i, with_tool=True) for i in range(10)])          # 40 messages
    for limit in range(1, 41):
        out = trim_history(h, limit)
        assert out[0]["role"] == "user", f"limit={limit}"
        ids_called = {c["id"] for m in out if m.get("tool_calls") for c in m["tool_calls"]}
        ids_answered = {m["tool_call_id"] for m in out if m["role"] == "tool"}
        assert ids_answered <= ids_called, f"orphaned tool result at limit={limit}"


def test_keeps_most_recent_turn_even_when_it_alone_exceeds_limit():
    h = flat([turn(0), turn(1, with_tool=True)])
    out = trim_history(h, 2)
    assert out[0]["content"] == "q1" and out[-1]["content"] == "a1"