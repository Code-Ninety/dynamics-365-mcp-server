"""Dependency container and governed execution wrapper for the Business Central MCP server."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365GovernanceError, D365MCPError
from dynamics365_mcp_server.governance.audit_logger import AuditLogger
from dynamics365_mcp_server.governance.pii_redactor import PIIRedactor
from dynamics365_mcp_server.governance.rbac import RBACPolicy
from dynamics365_mcp_server.odata.client import BusinessCentralClient
from dynamics365_mcp_server.validators.fiscal_tax import FiscalTaxValidator


@dataclass(slots=True)
class ServerDependencies:
    """Dependency-injected runtime services backing the Business Central MCP server."""

    settings: Settings
    rbac: RBACPolicy
    redactor: PIIRedactor
    audit_logger: AuditLogger
    bc_client: BusinessCentralClient
    tax_validator: FiscalTaxValidator
    _http_client: httpx.AsyncClient | None = None

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ServerDependencies:
        """Construct default production or sandbox dependencies from typed settings."""
        cfg = settings or Settings()
        http_client = (
            httpx.AsyncClient(timeout=cfg.http_timeout_seconds) if cfg.mode == "live" else None
        )
        oauth = EntraOAuthProvider(cfg, http_client=http_client) if cfg.mode == "live" else None
        return cls(
            settings=cfg,
            rbac=RBACPolicy(
                read_only=cfg.read_only,
                approval_secret=cfg.approval_secret.get_secret_value(),
                approval_ttl_seconds=cfg.approval_ttl_seconds,
            ),
            redactor=PIIRedactor(enabled=cfg.redact_pii),
            audit_logger=AuditLogger(),
            bc_client=BusinessCentralClient(
                cfg, oauth_provider=oauth, http_client=http_client
            ),
            tax_validator=FiscalTaxValidator(),
            _http_client=http_client,
        )

    async def aclose(self) -> None:
        """Release any shared HTTP connection pools held by runtime services."""
        await self.bc_client.aclose()
        if self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None


async def run_governed(
    deps: ServerDependencies,
    *,
    tool_name: str,
    params: dict[str, Any],
    action_fn: Callable[[], Awaitable[dict[str, Any]]],
    redact_output: bool = True,
) -> dict[str, Any]:
    """Execute a tool under RBAC/audit governance, redacting PII and wrapping domain errors."""
    try:
        result = await action_fn()
        output: dict[str, Any] = deps.redactor.redact(result) if redact_output else result
        deps.audit_logger.record(
            tool_name=tool_name,
            mode=deps.settings.mode,
            outcome="success",
            params=params,
            read_only=deps.settings.read_only,
        )
        return output
    except D365MCPError as exc:
        deps.audit_logger.record(
            tool_name=tool_name,
            mode=deps.settings.mode,
            outcome="denied" if isinstance(exc, D365GovernanceError) else "error",
            params=params,
            read_only=deps.settings.read_only,
            error_code=exc.code,
        )
        raise ToolError(f"[{exc.code}] {exc.message}") from exc
