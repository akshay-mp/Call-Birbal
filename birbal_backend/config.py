from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    tool_api_key: str = Field(default="", alias="TOOL_API_KEY")
    admin_api_key: str = Field(default="", alias="ADMIN_API_KEY")
    expected_deployment_id: str = Field(default="", alias="EXPECTED_DEPLOYMENT_ID")
    sarvam_webhook_signing_secret: str = Field(
        default="",
        alias="SARVAM_WEBHOOK_SIGNING_SECRET",
    )
    sarvam_webhook_tolerance_seconds: int = Field(
        default=300,
        alias="SARVAM_WEBHOOK_TOLERANCE_SECONDS",
    )

    # Caretaker Web Portal auth & local/volume storage
    data_dir: str = Field(default="./data", alias="DATA_DIR")
    portal_passcode: str = Field(default="", alias="PORTAL_PASSCODE")
    portal_session_secret: str = Field(default="", alias="PORTAL_SESSION_SECRET")
    app_base_url: str = Field(default="", alias="APP_BASE_URL")

    # Sarvam LLM & Document Intelligence (api.sarvam.ai)
    sarvam_api_key: str = Field(default="", alias="SARVAM_API_KEY")
    sarvam_base_url: str = Field(
        default="https://api.sarvam.ai/v2",
        alias="SARVAM_BASE_URL",
    )
    sarvam_doc_ai_base_url: str = Field(
        default="https://api.sarvam.ai",
        alias="SARVAM_DOC_AI_BASE_URL",
    )
    ocr_poll_timeout_seconds: float = Field(default=45.0, alias="OCR_POLL_TIMEOUT_SECONDS")
    sarvam_model: str = Field(default="sarvam-105b", alias="SARVAM_MODEL")
    # Empty = omit reasoning_effort; "null"/"none" = explicit JSON null; or "low"/"medium"/"high".
    sarvam_reasoning_effort: str = Field(default="", alias="SARVAM_REASONING_EFFORT")
    sarvam_use_response_format: bool = Field(default=True, alias="SARVAM_USE_RESPONSE_FORMAT")

    # Sarvam Outbound Voice Agent config (used with Modal secret "Sarvam")
    sarvam_org_id: str = Field(default="", alias="SARVAM_ORG_ID")
    sarvam_workspace_id: str = Field(default="", alias="SARVAM_WORKSPACE_ID")
    sarvam_app_id: str = Field(default="", alias="SARVAM_APP_ID")
    sarvam_outbound_app_id: str = Field(default="", alias="SARVAM_OUTBOUND_APP_ID")
    sarvam_outbound_app_version: int = Field(default=3, alias="SARVAM_OUTBOUND_APP_VERSION")
    sarvam_connection_id: str = Field(default="", alias="SARVAM_CONNECTION_ID")
    sarvam_agent_phone: str = Field(default="", alias="SARVAM_AGENT_PHONE")
    sarvam_webhook_id: str = Field(default="", alias="SARVAM_WEBHOOK_ID")

    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")
    serper_api_key: str = Field(default="", alias="SERPER_API_KEY")

    daily_quota_minutes: float = Field(default=5.0, alias="DAILY_QUOTA_MINUTES")
    request_deadline_seconds: float = Field(default=7.5, alias="REQUEST_DEADLINE_SECONDS")
    search_timeout_seconds: float = Field(default=2.5, alias="SEARCH_TIMEOUT_SECONDS")
    search_grace_seconds: float = Field(default=0.45, alias="SEARCH_GRACE_SECONDS")
    llm_timeout_seconds: float = Field(default=4.2, alias="LLM_TIMEOUT_SECONDS")
    web_cache_ttl_seconds: int = Field(default=900, alias="WEB_CACHE_TTL_SECONDS")

    storage_namespace: str = Field(default="birbal", alias="STORAGE_NAMESPACE")
    local_store_path: str = Field(default="local_store.json", alias="LOCAL_STORE_PATH")
