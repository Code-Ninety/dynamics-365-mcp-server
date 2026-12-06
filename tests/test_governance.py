"""Tests for default-deny RBAC, HMAC approval tokens, PII redaction, and audit logging."""

from __future__ import annotations

import json

import pytest

from dynamics365_mcp_server.exceptions import D365GovernanceError
from dynamics365_mcp_server.governance.audit_logger import AuditLogger
from dynamics365_mcp_server.governance.pii_redactor import PIIRedactor
from dynamics365_mcp_server.governance.rbac import RBACPolicy


def test_rbac_blocks_writes_and_approvals_when_read_only_true() -> None:
    policy = RBACPolicy(read_only=True, approval_secret="test-secret-key")
    policy.authorize_read("bc_get_customer_ledger")

    with pytest.raises(D365GovernanceError, match="D365_READ_ONLY=true"):
        policy.issue_approval_token(
            action="bc_create_draft_journal",
            payload={"journal_batch": "DEFAULT"},
            requester="auditor@example.com",
        )

    with pytest.raises(D365GovernanceError, match="D365_READ_ONLY=true"):
        policy.authorize_write(
            action="bc_create_draft_journal",
            payload={"journal_batch": "DEFAULT"},
            approval_token="anything.sig",
        )


def test_rbac_rejects_unknown_read_and_write_tools() -> None:
    policy = RBACPolicy(read_only=False, approval_secret="test-secret-key")
    with pytest.raises(D365GovernanceError, match="allowlist"):
        policy.authorize_read("bc_delete_company")
    with pytest.raises(D365GovernanceError, match="allowlist"):
        policy.authorize_write(action="bc_post_ledger", payload={}, approval_token="a.b")


def test_rbac_rejects_forged_hmac_signature() -> None:
    policy = RBACPolicy(read_only=False, approval_secret="super-secret-signing-key")
    payload = {"journal_batch": "GENERAL", "posting_date": "2026-03-15", "lines": []}
    issued = policy.issue_approval_token(
        action="bc_create_draft_journal", payload=payload, requester="controller@example.com"
    )
    encoded, _sig = issued.token.split(".", 1)
    with pytest.raises(D365GovernanceError, match="signature"):
        policy.authorize_write(
            action="bc_create_draft_journal",
            payload=payload,
            approval_token=f"{encoded}.forged-signature",
        )


def test_rbac_rejects_tampered_payload_and_expired_token() -> None:
    now = [2000.0]
    policy = RBACPolicy(
        read_only=False,
        approval_secret="super-secret-signing-key",
        approval_ttl_seconds=120,
        clock=lambda: now[0],
    )
    payload = {"journal_batch": "GENERAL", "posting_date": "2026-03-15", "lines": []}
    issued = policy.issue_approval_token(
        action="bc_create_draft_journal", payload=payload, requester="controller@example.com"
    )

    with pytest.raises(D365GovernanceError, match="payload digest"):
        policy.authorize_write(
            action="bc_create_draft_journal",
            payload={"journal_batch": "TAMPERED", "posting_date": "2026-03-15", "lines": []},
            approval_token=issued.token,
        )

    now[0] = 2125.0
    with pytest.raises(D365GovernanceError, match="expired"):
        policy.authorize_write(
            action="bc_create_draft_journal",
            payload=payload,
            approval_token=issued.token,
        )


def test_rbac_accepts_valid_approval_token_when_read_only_false() -> None:
    policy = RBACPolicy(read_only=False, approval_secret="super-secret-signing-key")
    payload = {"journal_batch": "GENERAL", "posting_date": "2026-03-15", "lines": []}
    issued = policy.issue_approval_token(
        action="bc_create_draft_journal", payload=payload, requester="controller@example.com"
    )
    claims = policy.authorize_write(
        action="bc_create_draft_journal", payload=payload, approval_token=issued.token
    )
    assert claims["req"] == "controller@example.com"
    assert claims["act"] == "bc_create_draft_journal"


def test_pii_redactor_handles_nested_structures_and_preserves_business_ids() -> None:
    redactor = PIIRedactor(enabled=True)
    raw = {
        "documentNo": "INV-2026-0412",
        "postingDate": "2026-03-01",
        "amount": 1850000.0,
        "contacts": [
            {
                "email": "cfo@crescent.example",
                "phone": "+92 300 5550142",
                "iban": "PK36SCBL0000001123456702",
                "groupedIban": "GB29 NWBK 6016 1331 9268 19",
            },
            ("CNIC 35202-1234567-1", "SSN 123-45-6789", "local 0300-5550199"),
        ],
    }

    cleaned = redactor.redact(raw)

    assert cleaned["documentNo"] == "INV-2026-0412"
    assert cleaned["postingDate"] == "2026-03-01"
    assert cleaned["amount"] == 1850000.0
    assert cleaned["contacts"][0]["email"] == "[REDACTED_EMAIL]"
    assert cleaned["contacts"][0]["phone"] == "[REDACTED_PHONE]"
    assert cleaned["contacts"][0]["iban"] == "[REDACTED_IBAN]"
    assert cleaned["contacts"][0]["groupedIban"] == "[REDACTED_IBAN]"
    assert cleaned["contacts"][1] == (
        "CNIC [REDACTED_CNIC]",
        "SSN [REDACTED_SSN]",
        "local [REDACTED_PHONE]",
    )
    assert raw["contacts"][0]["email"] == "cfo@crescent.example"


def test_pii_redactor_can_be_disabled() -> None:
    redactor = PIIRedactor(enabled=False)
    sample = {"email": "keep@example.com"}
    assert redactor.redact(sample) == sample


def test_audit_logger_emits_json_with_sha256_parameter_hash() -> None:
    emitted: list[str] = []
    logger = AuditLogger(sink=emitted.append)

    event = logger.record(
        tool_name="bc_get_customer_ledger",
        mode="sandbox",
        outcome="success",
        params={"customer_no": "CUST-PK-001", "secret_note": "35202-1234567-1"},
        read_only=True,
    )

    assert len(emitted) == 1
    parsed = json.loads(emitted[0])
    assert parsed["tool_name"] == "bc_get_customer_ledger"
    assert parsed["params_sha256"] == event.params_sha256
    assert len(parsed["params_sha256"]) == 64
    assert "35202-1234567-1" not in emitted[0]
