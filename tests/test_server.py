"""End-to-end tests for all 6 MCP tools in sandbox mode under governance controls."""

from __future__ import annotations

from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult
from pydantic import SecretStr

from dynamics365_mcp_server import __version__
from dynamics365_mcp_server._runtime import ServerDependencies
from dynamics365_mcp_server.cli_approve import main as approve_cli_main
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.server import create_mcp_server

STRONG_TEST_SECRET = "prod-grade-hmac-signing-secret-at-least-32-chars"


def _structured(result: object) -> dict[str, Any]:
    assert isinstance(result, CallToolResult)
    assert isinstance(result.structured_content, dict)
    return result.structured_content


async def test_server_registers_all_six_tools_and_uses_package_version() -> None:
    server = create_mcp_server(ServerDependencies.from_settings(Settings(mode="sandbox")))
    assert server.version == __version__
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

    ledger_data = _structured(await server.call_tool("bc_get_customer_ledger", {"open_only": True}))
    assert ledger_data["mode"] == "sandbox"
    assert ledger_data["count"] == 2
    first_entry = ledger_data["entries"][0]
    assert first_entry["contactEmail"] == "[REDACTED_EMAIL]"
    assert first_entry["contactPhone"] == "[REDACTED_PHONE]"
    assert first_entry["bankIban"] == "[REDACTED_IBAN]"
    assert "[REDACTED_CNIC]" in first_entry["taxIdentityNote"]

    tb_data = _structured(
        await server.call_tool("bc_get_gl_trial_balance", {"account_prefix": "1"})
    )
    assert tb_data["count"] == 2

    po_data = _structured(await server.call_tool("bc_get_purchase_orders", {"status": "Open"}))
    assert po_data["count"] == 1
    assert po_data["purchase_orders"][0]["vendorEmail"] == "[REDACTED_EMAIL]"

    tax_data = _structured(
        await server.call_tool(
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
    )
    assert tax_data["valid"] is True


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


async def test_out_of_band_approval_and_single_use_draft_journal_flow(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps = ServerDependencies.from_settings(
        Settings(
            mode="sandbox",
            read_only=False,
            approval_secret=SecretStr(STRONG_TEST_SECRET),
        )
    )
    server = create_mcp_server(deps)

    journal_args: dict[str, Any] = {
        "journal_batch": "ACCRUALS",
        "posting_date": "2026-03-15",
        "lines": [
            {"accountNumber": "13100", "amount": 2500.0},
            {"accountNumber": "40100", "amount": -2500.0},
        ],
    }

    approval_req = _structured(
        await server.call_tool(
            "bc_request_write_approval",
            {
                "action": "bc_create_draft_journal",
                "payload": journal_args,
                "requester": "finance-lead@example.com",
            },
        )
    )
    assert approval_req["status"] == "pending_human_approval"
    assert "approval_token" not in approval_req
    assert "d365-mcp-approve" in approval_req["operator_command"]
    digest = approval_req["payload_sha256"]

    monkeypatch.setenv("D365_APPROVAL_SECRET", STRONG_TEST_SECRET)
    rc = approve_cli_main(
        [
            "--action",
            "bc_create_draft_journal",
            "--payload-sha256",
            digest,
            "--requester",
            "finance-lead@example.com",
            "--token-only",
        ]
    )
    assert rc == 0
    token = capsys.readouterr().out.strip()

    draft_data = _structured(
        await server.call_tool("bc_create_draft_journal", {**journal_args, "approval_token": token})
    )
    draft = draft_data["draft_journal"]
    assert draft["status"] == "Draft"
    assert draft["posted"] is False
    assert draft["journalId"] == "DRAFT-GJ-0001"

    with pytest.raises(ToolError, match="APPROVAL_TOKEN_REPLAYED"):
        await server.call_tool("bc_create_draft_journal", {**journal_args, "approval_token": token})

    assert [ev.outcome for ev in deps.audit_logger.events] == ["success", "success", "denied"]
