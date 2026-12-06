"""Typed environment configuration for the Dynamics 365 Business Central MCP server."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables with safe defaults."""

    model_config = SettingsConfigDict(
        env_prefix="D365_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mode: Literal["sandbox", "live"] = Field(
        default="sandbox",
        description="Execution backend: synthetic sandbox or live Business Central OData.",
    )
    read_only: bool = Field(
        default=True,
        description="Default-deny write guard. Must be explicitly set false to allow draft writes.",
    )
    approval_secret: SecretStr = Field(
        default=SecretStr("sandbox-default-approval-secret-change-in-prod"),
        description="HMAC-SHA256 secret used to sign and verify write approval tokens.",
    )
    approval_ttl_seconds: int = Field(
        default=300,
        ge=30,
        le=3600,
        description="Validity window in seconds for HMAC write approval tokens.",
    )
    redact_pii: bool = Field(
        default=True,
        description="Deterministically redact IBAN, CNIC, SSN, email, and phone fields in outputs.",
    )

    tenant_id: str | None = Field(default=None, description="Microsoft Entra ID directory tenant.")
    client_id: str | None = Field(default=None, description="Entra ID app registration client ID.")
    client_secret: SecretStr | None = Field(
        default=None,
        description="Entra ID app registration client secret.",
    )

    environment_name: str = Field(
        default="Production",
        description="Dynamics 365 Business Central environment name.",
    )
    company_id: str | None = Field(
        default=None,
        description="Business Central company GUID for OData v4 endpoints.",
    )
    odata_base_url: str = Field(
        default="https://api.businesscentral.dynamics.com/v2.0",
        description="Base URL for Dynamics 365 Business Central API v2.0.",
    )
    http_timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)
    max_retries: int = Field(default=3, ge=0, le=6)

    @model_validator(mode="after")
    def _validate_live_credentials(self) -> Settings:
        if self.mode == "live":
            missing: list[str] = []
            if not self.tenant_id:
                missing.append("D365_TENANT_ID")
            if not self.client_id:
                missing.append("D365_CLIENT_ID")
            if self.client_secret is None or not self.client_secret.get_secret_value():
                missing.append("D365_CLIENT_SECRET")
            if not self.company_id:
                missing.append("D365_COMPANY_ID")
            if missing:
                joined = ", ".join(missing)
                raise ValueError(f"D365_MODE=live requires environment variables: {joined}")
        return self

    def build_company_api_url(self) -> str:
        """Build the Business Central API v2.0 company root URL."""
        base = self.odata_base_url.rstrip("/")
        tenant = self.tenant_id or "sandbox-tenant"
        company = self.company_id or "sandbox-company"
        return f"{base}/{tenant}/{self.environment_name}/api/v2.0/companies({company})"
