"""Runtime configuration. Every secret comes from the environment, never from code.

Values are validated at start-up: a bad value fails fast with a clear message, and softer
problems (no API key, agent budget switched off) are listed by `Settings.problems()` and shown
on /api/ready."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"), env_prefix="", extra="ignore", case_sensitive=False
    )

    # --- TinyFish -----------------------------------------------------------------------
    tinyfish_api_key: str = Field(default="", description="Get one at agent.tinyfish.ai/api-keys")
    tinyfish_search_url: str = "https://api.search.tinyfish.ai/"
    tinyfish_fetch_url: str = "https://api.fetch.tinyfish.ai/"
    tinyfish_agent_base: str = "https://agent.tinyfish.ai"
    tinyfish_browser_url: str = "https://api.browser.tinyfish.ai"

    # Account limits and economy. The default account allows 2 concurrent agent runs.
    agent_concurrency: int = Field(2, ge=1, le=20)
    fetch_concurrency: int = Field(6, ge=1, le=50)
    agent_max_duration_s: int = Field(300, ge=300, le=1800)  # TinyFish minimum is 300
    search_timeout_s: float = Field(15.0, gt=0)
    fetch_timeout_s: float = Field(150.0, gt=0)
    agent_timeout_s: float = Field(360.0, gt=0)
    source_timeout_s: float = Field(150.0, gt=0)
    max_agent_runs_per_search: int = Field(6, ge=0, le=50)
    proxy_country: str = "IN"

    # Credit guardrails. Paid calls (Agent, Browser, Monitor) stop once today's spend plus the
    # runs in flight would pass the cap; free Search and Fetch keep working.
    daily_budget_usd: float = Field(3.0, ge=0)
    agent_run_estimate_steps: int = Field(20, ge=1, le=500)

    # Retries, breakers and politeness.
    retry_attempts: int = Field(3, ge=1, le=6)
    retry_base_s: float = Field(0.8, ge=0)
    retry_cap_s: float = Field(8.0, ge=0)
    retry_after_cap_s: float = Field(20.0, ge=0)
    breaker_threshold: int = Field(5, ge=1)
    breaker_cooldown_s: float = Field(30.0, ge=0)
    site_breaker_threshold: int = Field(4, ge=1)
    site_breaker_cooldown_s: float = Field(120.0, ge=0)
    pages_per_site: int = Field(12, ge=1, le=100)
    site_min_interval_s: float = Field(0.25, ge=0)
    cache_ttl_s: float = Field(900.0, ge=0)
    cache_max_items: int = Field(1024, ge=1)

    # Search shape.
    max_concurrent_searches: int = Field(1, ge=1, le=10)
    search_deadline_s: float = Field(300.0, gt=0)
    sponsor_budget_s: float = Field(25.0, gt=0)
    verify_budget_s: float = Field(90.0, gt=0)
    partial_results: bool = True
    partial_limit: int = Field(400, ge=1, le=2000)  # the preview lists everything found so far
    preview_min_interval_s: float = Field(0.6, ge=0.0, le=10.0)  # previews are paced, never a burst

    # Published per-unit rates (USD). Used only to show an estimated cost in the ledger.
    rate_agent_step: float = Field(0.016, ge=0)
    rate_browser_minute: float = Field(0.002, ge=0)
    rate_monitor_run: float = Field(0.005, ge=0)
    rate_search: float = Field(0.0, ge=0)
    rate_fetch: float = Field(0.0, ge=0)
    # Only used to put USD prize pools on the same ranking scale as INR ones. An assumption,
    # shown in the UI; never displayed as a converted price.
    usd_inr_rate: float = Field(85.0, gt=0)

    # --- Optional extras -------------------------------------------------------------
    enable_devfolio: bool = True
    enable_college_sites: bool = True
    enable_browser_receipts: bool = False  # paid TinyBrowser screenshots, off unless asked for
    telegram_webhook_url: str = ""

    # Google Calendar reminders. Off unless all three are set. Google's own addresses live in
    # google_calendar.py, the only module that calls them.
    google_client_id: str = ""
    google_client_secret: str = Field(default="", repr=False)
    google_redirect_uri: str = ""
    google_timeout_s: float = Field(10.0, gt=0, le=60)

    # --- Storage, server and logs --------------------------------------------------------
    data_dir: Path = Path("./.sidedoor")
    cors_origins: str = "http://localhost:5173"
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    @field_validator("tinyfish_search_url", "tinyfish_fetch_url", "tinyfish_agent_base", "tinyfish_browser_url")
    @classmethod
    def _https(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith("https://"):
            raise ValueError("TinyFish endpoints must use https://")
        return v

    @field_validator("proxy_country")
    @classmethod
    def _country(cls, v: str) -> str:
        v = v.strip().upper()
        if len(v) != 2 or not v.isalpha():
            raise ValueError("PROXY_COUNTRY must be a two-letter country code, e.g. IN")
        return v

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper(cls, v: str) -> str:
        return str(v).strip().upper()

    @field_validator("log_format", mode="before")
    @classmethod
    def _lower(cls, v: str) -> str:
        return str(v).strip().lower()

    @field_validator("google_redirect_uri")
    @classmethod
    def _redirect(cls, v: str) -> str:
        v = v.strip()
        u = urlsplit(v)
        safe = u.scheme == "https" or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1"))
        if v and not (safe and u.hostname and u.path == "/api/calendar/callback" and not (u.query or u.fragment)):
            raise ValueError("GOOGLE_REDIRECT_URI must be https:// (or http://localhost) and end in /api/calendar/callback")
        return v

    @field_validator("tinyfish_api_key", "google_client_id", "google_client_secret", mode="before")
    @classmethod
    def _strip(cls, v: str) -> str:
        return str(v or "").strip()

    @model_validator(mode="after")
    def _consistent(self) -> Settings:
        if self.retry_cap_s < self.retry_base_s:
            raise ValueError("RETRY_CAP_S must be at least RETRY_BASE_S")
        if self.source_timeout_s >= self.search_deadline_s:
            raise ValueError("SOURCE_TIMEOUT_S must be shorter than SEARCH_DEADLINE_S")
        return self

    # --- derived -----------------------------------------------------------------------
    @property
    def db_path(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir / "sidedoor.sqlite3"

    @property
    def has_tinyfish(self) -> bool:
        return bool(self.tinyfish_api_key)

    @property
    def has_google(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.google_redirect_uri)

    @property
    def agent_run_estimate_usd(self) -> float:
        return round(self.agent_run_estimate_steps * self.rate_agent_step, 4)

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def problems(self) -> list[dict[str, str]]:
        """Non-fatal issues worth showing to whoever runs the server."""
        out: list[dict[str, str]] = []
        if not self.has_tinyfish:
            out.append({"level": "error", "code": "missing_api_key",
                        "message": "TINYFISH_API_KEY is not set; searches are refused (no fake data)."})
        if self.daily_budget_usd <= 0:
            out.append({"level": "warning", "code": "agent_disabled",
                        "message": "DAILY_BUDGET_USD is 0, so TinyAgent never runs; sources that need it report as failed."})
        elif self.daily_budget_usd < self.agent_run_estimate_usd:
            out.append({"level": "warning", "code": "budget_below_one_run",
                        "message": f"DAILY_BUDGET_USD ({self.daily_budget_usd}) is below one agent run "
                                   f"(~${self.agent_run_estimate_usd})."})
        if self.max_agent_runs_per_search == 0:
            out.append({"level": "warning", "code": "agent_runs_zero",
                        "message": "MAX_AGENT_RUNS_PER_SEARCH is 0; only free tiers run."})
        if self.agent_concurrency > 2:
            out.append({"level": "info", "code": "agent_concurrency",
                        "message": "AGENT_CONCURRENCY is above the default account limit of 2."})
        if (self.google_client_id or self.google_client_secret) and not self.has_google:
            out.append({"level": "warning", "code": "google_incomplete",
                        "message": "Google Calendar reminders stay off until GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET "
                                   "and GOOGLE_REDIRECT_URI are all set."})
        if "*" in self.cors_list:
            out.append({"level": "warning", "code": "cors_wildcard", "message": "CORS allows any origin."})
        return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
