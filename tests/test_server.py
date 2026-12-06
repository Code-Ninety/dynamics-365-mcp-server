"""End-to-end tests for all 6 MCP tools in sandbox mode under governance controls."""

from __future__ import annotations

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from dynamics365_mcp_server._runtime import ServerDependencies
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.server import create_mcp_server


async def test_server_registers_all_six_tools() -> None:
    server = create_mcp_server(ServerDependencies.from_settings(Settings(mode="sandbox")))
    tools = await server.list_tools()
    assert {tool.name for tool in tools} == {
        "bc_get_customer_ledger",
        "bc_get_gl_trial_balance",
        "bc_get_purchase_orders",
        "bc_validate_tax_invoice",
        "bc_request_write_approval",
        "bc_create_draft_journal",
    }


async def test_read_tools_execute_in_sandbox_and_redact_pii() -> None:
    deps = ServerDependencies.from_settings(Settings(mode="sandbox", read_only=True))
    server = create_mcp_server(deps)

    ledger_res = await server.call_tool("bc_get_customer_ledger", {"open_only": True})
    ledger_data = ledger_res.structured_content
    assert ledger_data is not None
    assert ledger_data["mode"] == "sandbox"
    assert ledger_data["count"] == 2
    first_entry = ledger_data["entries"][0]
    assert first_entry["contactEmail"] == "[REDACTED_EMAIL]"
    assert first_entry["contactPhone"] == "[REDACTED_PHONE]"
    assert first_entry["bankIban"] == "[REDACTED_IBAN]"
    assert "[REDACTED_CNIC]" in first_entry["taxIdentityNote"]

    tb_res = await server.call_tool("bc_get_gl_trial_balance", {"account_prefix": "1"})
    assert tb_res.structured_content is not None
    assert tb_res.structured_content["count"] == 2

    po_res = await server.call_tool("bc_get_purchase_orders", {"status": "Open"})
    assert po_res.structured_content is not None
    assert po_res.structured_content["count"] == 1
    assert po_res.structured_content["purchase_orders"][0]["vendorEmail"] == "[REDACTED_EMAIL]"

    tax_res = await server.call_tool(
        "bc_validate_tax_invoice",
        {
            "jurisdiction": "AE_UAE_VAT",
            "invoice_payload": {
                "invoice_number": "UAE-2026-10",
                "issue_date": "2026-03-15",
                "seller_trn": "100234567890123",
                "supply_type": "standard",
                "subtotal": 1000.0,
                "vat_rate": 0.05,
                "vat_amount": 50.0,
                "total_amount": 1050.0,
            },
        },
    )
    assert tax_res.structured_content is not None
    assert tax_res.structured_content["valid"] is True


async def test_write_tools_blocked_in_default_read_only_sandbox() -> None:
    deps = ServerDependencies.from_settings(Settings(mode="sandbox", read_only=True))
    server = create_mcp_server(deps)

    with pytest.raises(ToolError, match="D365_GOVERNANCE_ERROR"):
        await server.call_tool(
            "bc_request_write_approval",
            {"action": "bc_create_draft_journal", "payload": {}, "requester": "ops"},
        )

    with pytest.raises(ToolError, match="D365_GOVERNANCE_ERROR"):
        await server.call_tool(
            "bc_create_draft_journal",
            {
                "journal_batch": "GENERAL",
                "posting_date": "2026-03-15",
                "lines": [
                    {"accountNumber": "10100", "amount": 500.0},
                    {"accountNumber": "40100", "amount": -500.0},
                ],
            },
        )
    assert len(deps.audit_logger.events) == 2
    assert all(ev.outcome == "denied" for ev in deps.audit_logger.events)


async def test_approval_and_draft_journal_flow_succeeds_when_read_only_false() -> None:
    deps = ServerDependencies.from_settings(Settings(mode="sandbox", read_only=False))
    server = create_mcp_server(deps)

    journal_args = {
        "journal_batch": "ACCRUALS",
        "posting_date": "2026-03-15",
        "lines": [
            {"accountNumber": "13100", "amount": 2500.0},
            {"accountNumber": "40100", "amount": -2500.0},
        ],
    }

    approval_res = await server.call_tool(
        "bc_request_write_approval",
        {
            "action": "bc_create_draft_journal",
            "payload": journal_args,
            "requester": "finance-lead@example.com",
        },
    )
    assert approval_res.structured_content is not None
    token = approval_res.structured_content["approval_token"]

    draft_res = await server.call_tool(
        "bc_create_draft_journal",
        {**journal_args, "approval_token": token},
    )
    assert draft_res.structured_content is not None
    draft = draft_res.structured_content["draft_journal"]
    assert draft["status"] == "Draft"
    assert draft["posted"] is False
    assert draft["journalId"] == "DRAFT-GJ-0001"
    assert len(deps.audit_logger.events) == 2
    assert all(ev.outcome == "success" for ev in deps.audit_logger.events)
