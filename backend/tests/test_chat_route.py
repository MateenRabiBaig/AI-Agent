from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent.outcomes import ToolOutcome
from app.api.routes import router
from app.services.chat_service import ChatResult


def test_chat_returns_successful_service_result():
    app = FastAPI()
    app.include_router(router)
    session_id = str(uuid4())
    message = "What services do you offer?"
    result = ChatResult(
        session_id=session_id,
        reply="Explore our mobile development services.",
        tools_used=["list_services"],
        actions=[ToolOutcome("list_services", True)],
    )
    handle = AsyncMock(return_value=result)
    app.state.container = SimpleNamespace(chat=SimpleNamespace(handle=handle))

    with TestClient(app) as client:
        response = client.post("/api/chat", json={"session_id": None, "message": message})

    assert response.status_code == 200
    assert response.json() == {
        "session_id": session_id,
        "reply": result.reply,
        "tools_used": ["list_services"],
        "actions": [{"tool": "list_services", "ok": True}],
    }
    handle.assert_awaited_once_with(None, message)
