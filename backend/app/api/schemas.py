from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


class ActionOut(BaseModel):
    tool: str
    ok: bool                       # did the call achieve something (saved, estimated, found)?


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tools_used: list[str]
    actions: list[ActionOut] = []  # added later: older clients simply ignore it