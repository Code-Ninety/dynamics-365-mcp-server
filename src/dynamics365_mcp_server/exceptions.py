"""Domain exception hierarchy for the Dynamics 365 Business Central MCP server."""

from __future__ import annotations

from typing import Any


class D365MCPError(Exception):
    """Base exception for all Dynamics 365 MCP server errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "D365_MCP_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details: dict[str, Any] = details or {}


class D365AuthError(D365MCPError):
    """Raised when Entra ID OAuth configuration or token acquisition fails."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "D365_AUTH_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)


class D365GovernanceError(D365MCPError):
    """Raised when RBAC policy or HMAC write-approval verification denies execution."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "D365_GOVERNANCE_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)


class D365ODataError(D365MCPError):
    """Raised when a Business Central OData v4 request fails or exhausts retries."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str = "D365_ODATA_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        merged_details: dict[str, Any] = dict(details or {})
        if status_code is not None:
            merged_details["status_code"] = status_code
        super().__init__(message, code=code, details=merged_details)
        self.status_code = status_code


class D365ValidationError(D365MCPError):
    """Raised when input arguments or fiscal tax payloads fail structural validation."""

    def __init__(
        self,
        message: str,
        *,
        field_errors: list[dict[str, str]] | None = None,
        code: str = "D365_VALIDATION_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        merged_details: dict[str, Any] = dict(details or {})
        if field_errors is not None:
            merged_details["field_errors"] = field_errors
        super().__init__(message, code=code, details=merged_details)
        self.field_errors: list[dict[str, str]] = field_errors or []
