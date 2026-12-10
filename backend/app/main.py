import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.api.routes import router
from app.bootstrap import build_container
from app.core.config import get_settings
from app.core.log_config import configure_logging
from app.security.middleware import (BodyLimitMiddleware, RateLimitMiddleware, RequestContextMiddleware, SecurityHeadersMiddleware)
from app.security.rate_limit import DailyCap, SlidingWindowLimiter
from app.services.retention import retention_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings, container = app.state.settings, app.state.container
    retention = None
    if settings.retention_days > 0:
        retention = asyncio.create_task(
            retention_loop(container.purge_old_conversations, settings.retention_interval_hours * 3600))
    try:
        yield
    finally:
        if retention:
            retention.cancel()
            with suppress(asyncio.CancelledError):
                await retention
        await container.aclose()          # close the LLM HTTP client while the loop is still running


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title=settings.app_name, lifespan=lifespan, redoc_url=None,
        docs_url="/docs" if settings.enable_docs else None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.state.settings = settings
    app.state.container = build_container(settings)

    tz = ZoneInfo(settings.app_timezone)
    # Starlette runs the LAST one added first. Request flow: RequestContext -> SecurityHeaders -> CORS -> RateLimit
    # -> BodyLimit -> app. A blocked request therefore still gets security headers, a request id and CORS headers.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(RateLimitMiddleware,
                       limiter=SlidingWindowLimiter(settings.rate_limit_per_minute, 60),
                       daily_cap=DailyCap(settings.daily_request_cap, lambda: datetime.now(tz)),
                       trusted_proxies=settings.trusted_proxy_count)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Admin-Key"])
    app.add_middleware(SecurityHeadersMiddleware, hsts_enabled=settings.hsts_enabled,
                       embed_origins=settings.embed_origins)
    app.add_middleware(RequestContextMiddleware)

    app.include_router(router)
    if settings.frontend_dir.is_dir():
        # Mounted last so /api and /health win. Same origin as the API, so the UI needs no CORS.
        app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="ui")
    else:
        logging.getLogger(__name__).warning("Chat UI folder not found (%s): API only.", settings.frontend_dir)
    return app


app = create_app()