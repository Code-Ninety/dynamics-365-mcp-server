"""Official MCP server exposing governed Dynamics 365 Business Central tools."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from dynamics365_mcp_server._runtime import ServerDependencies, run_governed
from dynamics365_mcp_server.validators.fiscal_tax import SupportedJurisdiction


def create_mcp_server(deps: ServerDependencies | None = None) -> MCPServer:
    """Create and configure the governed Dynamics 365 Business Central MCP server."""
    ctx = deps or ServerDependencies.from_settings()
    server = MCPServer(
        name="dynamics365-mcp-server",
        instructions=(
            "Governed Microsoft Dynamics 365 Business Central MCP server. "
            "Read-only by default with deterministic PII redaction and HMAC write approvals."
        ),
        version="1.0.0",
    )

    @server.tool(
        description="Read Business Central customer ledger entries with PII redaction."
    )
    async def bc_get_customer_ledger(
        customer_no: str | None = None, open_only: bool = False, limit: int = 50
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "customer_no": customer_no,
            "open_only": open_only,
            "limit": limit,
        }

        async def _op() -> dict[str, Any]:
            ctx.rbac.authorize_read("bc_get_customer_ledger")
            entries = await ctx.bc_client.get_customer_ledger(
                customer_no=customer_no, open_only=open_only, limit=limit
            )
            return {"mode": ctx.settings.mode, "count": len(entries), "entries": entries}

        return await run_governed(
            ctx, tool_name="bc_get_customer_ledger", params=params, action_fn=_op
        )

    @server.tool(description="Read Business Central general ledger trial balance rows.")
    async def bc_get_gl_trial_balance(
        period: str | None = None, account_prefix: str | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"period": period, "account_prefix": account_prefix}

        async def _op() -> dict[str, Any]:
            ctx.rbac.authorize_read("bc_get_gl_trial_balance")
            rows = await ctx.bc_client.get_gl_trial_balance(
                period=period, account_prefix=account_prefix
            )
            return {"mode": ctx.settings.mode, "count": len(rows), "accounts": rows}

        return await run_governed(
            ctx, tool_name="bc_get_gl_trial_balance", params=params, action_fn=_op
        )

    @server.tool(
        description="Read Business Central purchase orders filtered by status or vendor number."
    )
    async def bc_get_purchase_orders(
        status: str | None = None, vendor_no: str | None = None, limit: int = 50
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"status": status, "vendor_no": vendor_no, "limit": limit}

        async def _op() -> dict[str, Any]:
            ctx.rbac.authorize_read("bc_get_purchase_orders")
            orders = await ctx.bc_client.get_purchase_orders(
                status=status, vendor_no=vendor_no, limit=limit
            )
            return {"mode": ctx.settings.mode, "count": len(orders), "purchase_orders": orders}

        return await run_governed(
            ctx, tool_name="bc_get_purchase_orders", params=params, action_fn=_op
        )

    @server.tool(
        description="Validate an invoice payload against PK_FBR_IRIS, SA_ZATCA_P2, or AE_UAE_VAT."
    )
    async def bc_validate_tax_invoice(
        jurisdiction: SupportedJurisdiction, invoice_payload: dict[str, Any]
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"jurisdiction": jurisdiction, "invoice_payload": invoice_payload}

        async def _op() -> dict[str, Any]:
            ctx.rbac.authorize_read("bc_validate_tax_invoice")
            return ctx.tax_validator.validate(jurisdiction, invoice_payload).to_dict()

        return await run_governed(
            ctx, tool_name="bc_validate_tax_invoice", params=params, action_fn=_op
        )

    @server.tool(
        description="Issue a short-lived HMAC-SHA256 approval token for a controlled draft write."
    )
    async def bc_request_write_approval(
        action: str, payload: dict[str, Any], requester: str
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"action": action, "payload": payload, "requester": requester}

        async def _op() -> dict[str, Any]:
            ctx.rbac.authorize_read("bc_request_write_approval")
            tok = ctx.rbac.issue_approval_token(
                action=action, payload=payload, requester=requester
            )
            return {
                "approval_token": tok.token,
                "action": tok.action,
                "payload_sha256": tok.payload_sha256,
                "expires_at_epoch": tok.expires_at_epoch,
            }

        return await run_governed(
            ctx,
            tool_name="bc_request_write_approval",
            params=params,
            action_fn=_op,
            redact_output=False,
        )

    @server.tool(
        description=(
            "Create an unposted draft general journal batch. "
            "Requires D365_READ_ONLY=false and a valid HMAC approval token."
        )
    )
    async def bc_create_draft_journal(
        journal_batch: str,
        posting_date: str,
        lines: list[dict[str, Any]],
        approval_token: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "journal_batch": journal_batch,
            "posting_date": posting_date,
            "lines": lines,
        }

        async def _op() -> dict[str, Any]:
            ctx.rbac.authorize_write(
                action="bc_create_draft_journal",
                payload=payload,
                approval_token=approval_token,
            )
            created = await ctx.bc_client.create_draft_journal(
                journal_batch=journal_batch, posting_date=posting_date, lines=lines
            )
            return {"mode": ctx.settings.mode, "draft_journal": created}

        return await run_governed(
            ctx, tool_name="bc_create_draft_journal", params=payload, action_fn=_op
        )

    return server


def main() -> None:
    """CLI entrypoint running the Dynamics 365 Business Central MCP server over stdio."""
    create_mcp_server().run(transport="stdio")


if __name__ == "__main__":
    main()
