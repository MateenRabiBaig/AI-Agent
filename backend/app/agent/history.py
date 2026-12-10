from typing import Any


def trim_history(messages: list[dict[str, Any]], max_messages: int = 24) -> list[dict[str, Any]]:
    """Keep roughly the last `max_messages`, always starting on a user message.

    Cutting at a user boundary guarantees we never keep a tool result whose originating
    assistant tool call was dropped, which providers reject.
    """
    if len(messages) <= max_messages:
        return messages
    for i in range(len(messages) - max_messages, len(messages)):
        if messages[i].get("role") == "user":
            return messages[i:]
    for i in range(len(messages) - 1, -1, -1):          # window held no user message: keep the last turn
        if messages[i].get("role") == "user":
            return messages[i:]
    return messages[-max_messages:]