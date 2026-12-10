import asyncio
import hmac
import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.agent.llm import LLMError
from app.api.schemas import ActionOut, ChatRequest, ChatResponse
from app.bootstrap import Container

router = APIRouter()


def get_container(request: Request) -> Container:
    return request.app.state.container


def require_admin(request: Request, x_admin_key: str | None = Header(default=None)) -> None:
    expected = get_container(request).admin_api_key
    if not expected:
        raise HTTPException(status_code=404, detail="Not found")        # feature disabled
    if not x_admin_key or not hmac.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid admin key")


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(container: Container = Depends(get_container)) -> dict[str, str]:
    """Readiness: can this instance actually serve? (/health only says the process is alive.)"""
    try:
        await asyncio.to_thread(container.db.ping)
    except Exception:
        logging.getLogger(__name__).exception("Readiness check failed")
        raise HTTPException(status_code=503, detail="not ready")
    return {"status": "ready"}


@router.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, container: Container = Depends(get_container)) -> ChatResponse:
    try:
        result = await container.chat.handle(req.session_id, req.message)
    except LLMError as exc:
        raise HTTPException(
            status_code=503, detail="The AI service is busy or unavailable. Please try again shortly.",
        ) from exc
    return ChatResponse(
        session_id=result.session_id,
        reply=result.reply,
        tools_used=result.tools_used,
        actions=[ActionOut(tool=action.tool, ok=action.ok) for action in result.actions],
    )


@router.get("/api/admin/leads", dependencies=[Depends(require_admin)])
async def list_leads(limit: int = Query(default=50, ge=1, le=200),
                     container: Container = Depends(get_container)) -> list[dict[str, Any]]:
    return await asyncio.to_thread(container.leads.list_leads, limit)
