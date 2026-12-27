from __future__ import annotations

import ipaddress
import logging
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("planie.config")

BACKEND_DIR = Path(__file__).resolve().parent
PLANIE_ROOT = BACKEND_DIR.parent
SAMPLE_DATA_DIR = PLANIE_ROOT / "sample_data"
DATA_DIR = BACKEND_DIR / "data"
UPLOADS_DIR = BACKEND_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_JWT_SECRET = "shimizu-dxpedition-planie-2026-secret-key"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PLANIE_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "PLANIE — One-Click AI-Powered Technical Estimation Platform"
    APP_VERSION: str = "2.0.0"
    APP_ENV: str = "development"

    JWT_SECRET: str = Field(
        default=DEFAULT_JWT_SECRET,
        validation_alias=AliasChoices("JWT_SECRET", "PLANIE_JWT_SECRET"),
    )
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_HOURS: int = 24

    DATABASE_URL: str = Field(
        default=f"sqlite:///{(BACKEND_DIR / 'planie.db').as_posix()}",
        validation_alias=AliasChoices("DATABASE_URL", "PLANIE_DB_URL"),
    )
    DB_AUTO_CREATE: bool = True

    HISTORICAL_JSON_PATH: Path = Field(
        default=DATA_DIR / "historical_projects.json",
        validation_alias=AliasChoices("HISTORICAL_JSON_PATH", "PLANIE_HISTORICAL_JSON"),
    )

    # AI / LLM Configuration
    AI_POLICY_MODE: Literal["local_only", "enterprise_approved"] = "local_only"
    LLM_PROVIDER: Literal["auto", "local_llm", "azure_openai", "rule_engine"] = "auto"
    AZURE_OPENAI_ENDPOINT: str | None = None
    AZURE_OPENAI_API_KEY: str | None = None
    AZURE_OPENAI_DEPLOYMENT: str | None = None
    AZURE_OPENAI_API_VERSION: str = "2024-10-21"
    # Kept only so legacy environment variables do not crash startup; always ignored by AI/vision services.
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = Field(
        default="gemini-4-hydrogen",
        validation_alias=AliasChoices("GEMINI_MODEL", "PLANIE_GEMINI_MODEL"),
    )
    OPENAI_API_KEY: str | None = None
    OPENAI_MODEL: str = Field(
        default="gpt-4o-mini",
        validation_alias=AliasChoices("OPENAI_MODEL", "PLANIE_OPENAI_MODEL"),
    )
    LOCAL_LLM_BASE_URL: str = ""
    LOCAL_LLM_MODEL: str = "qwen2.5:3b"
    LOCAL_VISION_MODEL: str = "gemma3:4b"
    LOCAL_LLM_API_KEY: str = "local"
    LLM_NUM_CTX: int = 4096
    LLM_MAX_TOKENS: int = 320
    LOCAL_LLM_KEEP_ALIVE: str = "30m"
    LLM_SMART_TOOL_GATING: bool = True
    AI_CHAT_CACHE_TTL_SECONDS: int = 600
    AI_MAX_CONCURRENCY: int = 1
    AI_KILL_SWITCH: bool = False
    LLM_TIMEOUT_SECONDS: float = 90.0

    # Shared State / Serving / Outbox
    REDIS_URL: str = ""
    WEB_CONCURRENCY: int = 1
    SERVE_FRONTEND_DIST: bool = False
    OUTBOX_SYNC_FALLBACK: bool = True

    # Microsoft Graph / SharePoint Configuration
    SHAREPOINT_TENANT_ID: str | None = None
    SHAREPOINT_CLIENT_ID: str | None = None
    SHAREPOINT_CLIENT_SECRET: str | None = None
    SHAREPOINT_SITE_ID: str | None = None
    SHAREPOINT_LIST_ID: str | None = None
    SHAREPOINT_CACHE_TTL_SECONDS: int = 300
    SHAREPOINT_RETRY_BASE_SECONDS: float = 0.5
    SHAREPOINT_MAX_RETRIES: int = 4
    LOCAL_BENCHMARK_XLSX_PATH: str = ""

    # OCR & Document Vision Extraction
    OCR_MAX_PAGES: int = 10
    OCR_TEXT_DENSITY_THRESHOLD: int = 40
    TESSERACT_CMD: str | None = None

    # Authentication & Microsoft Entra ID (OIDC / SSO)
    AUTH_MODE: Literal["local", "entra", "hybrid"] = "hybrid"
    AUTO_LOCAL_SESSION: bool = False
    DEMO_ACCOUNTS_ENABLED: bool | None = None
    ENTRA_TENANT_ID: str | None = None
    ENTRA_CLIENT_ID: str | None = None
    ENTRA_AUDIENCE: str | None = None
    ENTRA_API_SCOPE: str | None = None
    ENTRA_ROLE_MAP_JSON: str = "{}"

    # HTTP Security, CORS & Rate Limiting
    CORS_ALLOWED_ORIGINS: str = "http://127.0.0.1:5173,http://localhost:5173"
    TRUSTED_PROXY_IPS: str = ""
    MAX_UPLOAD_MB: float = 50.0
    MAX_UPLOAD_FILES: int = 10
    RATE_LIMIT_LOGIN_PER_MINUTE: int = 10
    RATE_LIMIT_CHAT_PER_MINUTE: int = 30

    # Pipeline Execution & SLA
    PIPELINE_STAGE_PACING_SECONDS: float = 0.15
    PIPELINE_SLA_SECONDS: int = 300

    @field_validator(
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_DEPLOYMENT",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "SHAREPOINT_TENANT_ID",
        "SHAREPOINT_CLIENT_ID",
        "SHAREPOINT_CLIENT_SECRET",
        "SHAREPOINT_SITE_ID",
        "SHAREPOINT_LIST_ID",
        "TESSERACT_CMD",
        "DEMO_ACCOUNTS_ENABLED",
        "ENTRA_TENANT_ID",
        "ENTRA_CLIENT_ID",
        "ENTRA_AUDIENCE",
        "ENTRA_API_SCOPE",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, val: Any) -> Any:
        if isinstance(val, str) and val.strip() == "":
            return None
        return val

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _default_sqlite_when_blank(cls, val: Any) -> Any:
        if val is None or (isinstance(val, str) and val.strip() == ""):
            return f"sqlite:///{(BACKEND_DIR / 'planie.db').as_posix()}"
        return val

    @property
    def azure_openai_configured(self) -> bool:
        return bool(
            self.AZURE_OPENAI_ENDPOINT
            and self.AZURE_OPENAI_API_KEY
            and self.AZURE_OPENAI_DEPLOYMENT
        )

    @property
    def local_llm_configured(self) -> bool:
        return bool((self.LOCAL_LLM_BASE_URL or "").strip())

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def trusted_proxy_ips(self) -> set[str]:
        return {ip.strip() for ip in self.TRUSTED_PROXY_IPS.split(",") if ip.strip()}

    def is_trusted_proxy(self, client_host: str | None) -> bool:
        host = (client_host or "").strip()
        if not host:
            return False
        entries = self.trusted_proxy_ips
        if not entries:
            return False
        if host in entries:
            return True
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False
        for entry in entries:
            if "/" not in entry:
                continue
            try:
                if ip in ipaddress.ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
        return False

    @property
    def demo_accounts_active(self) -> bool:
        if self.effective_auth_mode == "entra":
            return False
        if self.DEMO_ACCOUNTS_ENABLED is not None:
            return bool(self.DEMO_ACCOUNTS_ENABLED)
        return self.APP_ENV.strip().lower() != "production"

    @property
    def sharepoint_configured(self) -> bool:
        return bool(
            self.SHAREPOINT_TENANT_ID
            and self.SHAREPOINT_CLIENT_ID
            and self.SHAREPOINT_CLIENT_SECRET
            and self.SHAREPOINT_SITE_ID
            and self.SHAREPOINT_LIST_ID
        )

    @property
    def sharepoint_partially_configured(self) -> bool:
        vals = [
            self.SHAREPOINT_TENANT_ID,
            self.SHAREPOINT_CLIENT_ID,
            self.SHAREPOINT_CLIENT_SECRET,
            self.SHAREPOINT_SITE_ID,
            self.SHAREPOINT_LIST_ID,
        ]
        return any(bool(v) for v in vals) and not all(bool(v) for v in vals)

    @property
    def entra_configured(self) -> bool:
        return bool(self.ENTRA_TENANT_ID and self.ENTRA_CLIENT_ID)

    @property
    def effective_auth_mode(self) -> Literal["local", "entra", "hybrid"]:
        return self.AUTH_MODE

    @property
    def jwt_secret_is_default(self) -> bool:
        return self.JWT_SECRET == DEFAULT_JWT_SECRET


settings = Settings()
