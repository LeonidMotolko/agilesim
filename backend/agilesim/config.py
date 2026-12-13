"""Application settings, read from ``AGILESIM_*`` environment variables or a local ``.env``."""

from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_DEVELOPMENT = "development"
DEFAULT_JWT_SECRET = "development-only-secret-change-me-0123456789"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGILESIM_", env_file=".env", extra="ignore")

    app_env: str = ENV_DEVELOPMENT
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    # Runtime connection: a limited login role (member of app_write), never a superuser.
    database_url: str | None = None
    # Schema owner used only by migrations; falls back to ``database_url`` when unset.
    migration_database_url: str | None = None
    # Signing key of access tokens. The default is for local development only: set a long random
    # value in every shared environment (the application refuses the default outside development).
    jwt_secret: str = DEFAULT_JWT_SECRET
    access_token_minutes: int = 480
    log_level: str = "INFO"
    # Folder with the built frontend. Set only in the all-in-one image (see ``agilesim.site``).
    static_dir: Path | None = None
    # Load the demo data (it brings the scenario's backlog cards) once, when the database has no
    # cards yet. For hosts where nobody can run a SQL script by hand; see ``agilesim.db.migrate``.
    load_demo_data: bool = False
    demo_data_file: Path = Path("db/demo/demo_data.sql")
    # Load the scenario's catalogue (18 backlog cards, the emergency card, the start board) once,
    # when the database has no cards yet. On by default: a game cannot start without it.
    load_backlog: bool = True
    backlog_file: Path = Path("db/demo/backlog.sql")
    # E-mails of the facilitators who may use the administration pages (US-28), comma-separated
    # in AGILESIM_ADMIN_EMAILS. Nobody is an administrator by default.
    admin_emails: str = ""

    # Live updates (agilesim.live, docs/deployment.md): one LISTEN connection per process pushes
    # every committed version change to the open event streams. Off: no listener, the streams
    # send only "ready" and pings, and the browsers keep polling the version.
    live_enabled: bool = True
    # A comment line on every stream this often, so proxies keep an idle stream open and a
    # client that left is noticed.
    live_ping_seconds: float = Field(default=15.0, gt=0)
    # A stream ends after this time and the browser opens a new one: no stream lives for ever,
    # and a reconnect checks the access token again.
    live_max_seconds: float = Field(default=1800.0, gt=0)
    # The browser's wait before it reconnects, sent in the "ready" event.
    live_retry_ms: int = Field(default=3000, ge=0)
    # Changes a stream may have waiting; a slower client gets "resync" instead.
    live_queue_size: int = Field(default=100, ge=1)

    # AI assistant (docs/ai-assistant.md). Without a key the assistant is switched off and the
    # game works as before. The key lives only in the environment (Render), never in the code.
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str = "https://api.anthropic.com"
    # Tool use and the retrospective draft need reasoning; the event proposal is a short,
    # structured task, so a faster and cheaper model is enough.
    assistant_chat_model: str = "claude-sonnet-5-5"
    assistant_fast_model: str = "claude-haiku-5-5"
    assistant_timeout_seconds: float = 45.0
    # US-23: when the AI has not answered the retrospective draft within this time, a template
    # text filled from the metrics is offered instead.
    assistant_retro_timeout_seconds: float = 10.0
    assistant_max_tool_rounds: int = 6
    # Requests per facilitator in a sliding window: protects the budget and the provider limits.
    assistant_rate_limit: int = 30
    assistant_rate_window_seconds: int = 600
    # Requests of all facilitators together per day: anyone can register as a facilitator, so a
    # per-account limit alone does not protect the API budget.
    assistant_daily_limit: int = 300

    @property
    def assistant_enabled(self) -> bool:
        return self.anthropic_api_key is not None and bool(
            self.anthropic_api_key.get_secret_value().strip()
        )

    def is_admin(self, email: str) -> bool:
        allowed = {item.strip().lower() for item in self.admin_emails.split(",") if item.strip()}
        return email.strip().lower() in allowed

    @property
    def access_token_ttl(self) -> timedelta:
        return timedelta(minutes=self.access_token_minutes)


@lru_cache
def get_settings() -> Settings:
    return Settings()
