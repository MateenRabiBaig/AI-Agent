from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]   # .../backend


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Shellsort AI Assistant"
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_max_tokens: int = 1024
    llm_temperature: float = 0.2
    agent_max_steps: int = 6
    app_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    knowledge_dir: Path = BASE_DIR / "data" / "knowledge"
    knowledge_search_limit: int = 4
    estimator_enabled: bool = True
    pricing_file: Path = BASE_DIR / "data" / "pricing.yaml"
    database_path: Path = BASE_DIR / "data" / "app.db"
    frontend_dir: Path = BASE_DIR.parent / "frontend" / "public"    # the chat UI, served from the same origin
    history_max_messages: int = 24
    consultation_window_days: int = 60
    max_consultations_per_lead: int = 3
    admin_api_key: str | None = None             # unset = admin endpoints disabled
    enable_docs: bool = True                      # Swagger UI at /docs. Set false in production.
    rate_limit_per_minute: int = 20               # per client IP, on /api/chat only. 0 = unlimited
    daily_request_cap: int = 3000                 # global ceiling on chat requests per day (protects LLM quota). 0 = unlimited
    trusted_proxy_count: int = 0                  # how many reverse proxies sit in front (0 = none: never trust X-Forwarded-For)
    max_body_bytes: int = 16384                   # largest accepted request body
    retention_days: int = 30                      # delete chat transcripts older than this. 0 = keep forever. Leads are kept.
    retention_interval_hours: float = 24
    hsts_enabled: bool = False                    # enable ONLY when served over HTTPS
    embed_origins: list[str] = []                 # sites allowed to embed the chat in an <iframe>
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()