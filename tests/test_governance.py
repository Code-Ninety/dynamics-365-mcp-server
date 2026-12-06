"""Tests for default-deny RBAC, out-of-band HMAC approvals, replay guard, and PII redaction."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from dynamics365_mcp_server.cli_approve import main as approve_cli_main
from dynamics365_mcp_server.config import DEFAULT_SANDBOX_APPROVAL_SECRET, Settings
from dynamics365_mcp_server.exceptions import D365GovernanceError
from dynamics365_mcp_server.governance.approval import hash_payload, mint_approval_token
from dynamics365_mcp_server.governance.audit_logger import AuditLogger
from dynamics365_mcp_server.governance.pii_redactor import PIIRedactor
from dynamics365_mcp_server.governance.rbac import RBACPolicy

STRONG_TEST_SECRET = "prod-grade-hmac-signing-secret-at-least-32-chars"
SAMPLE_PAYLOAD: dict[str, Any] = {
    "journal_batch": "GENERAL",
    "posting_date": "2026-03-15",
    "lines": [],
}


def test_rbac_blocks_writes_and_approvals_when_read_only_true() -> None:
    policy = RBACPolicy(read_only=True, approval_secret=STRONG_TEST_SECRET)
    policy.authorize_read("bc_get_customer_ledger")

    with pytest.raises(D365GovernanceError, match="D365_READ_ONLY=true"):
        policy.create_approval_request(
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
    policy = RBACPolicy(read_only=False, approval_secret=STRONG_TEST_SECRET)
    with pytest.raises(D365GovernanceError, match="allowlist"):
        policy.authorize_read("bc_delete_company")
    with pytest.raises(D365GovernanceError, match="allowlist"):
        policy.authorize_write(action="bc_post_ledger", payload={}, approval_token="a.b")


def test_rbac_rejects_forged_hmac_signature() -> None:
    policy = RBACPolicy(read_only=False, approval_secret=STRONG_TEST_SECRET)
    issued = mint_approval_token(
        action="bc_create_draft_journal",
        payload_sha256=hash_payload(SAMPLE_PAYLOAD),
        requester="controller@example.com",
        approval_secret=STRONG_TEST_SECRET,
    )
    encoded, _sig = issued.token.split(".", 1)
    with pytest.raises(D365GovernanceError, match="signature"):
        policy.authorize_write(
            action="bc_create_draft_journal",
            payload=SAMPLE_PAYLOAD,
            approval_token=f"{encoded}.forged-signature",
        )


def test_rbac_rejects_tampered_payload_and_expired_token() -> None:
    now = [2000.0]
    policy = RBACPolicy(
        read_only=False,
        approval_secret=STRONG_TEST_SECRET,
        approval_ttl_seconds=120,
        clock=lambda: now[0],
    )
    issued = mint_approval_token(
        action="bc_create_draft_journal",
        payload_sha256=hash_payload(SAMPLE_PAYLOAD),
        requester="controller@example.com",
        approval_secret=STRONG_TEST_SECRET,
        ttl_seconds=120,
        now_epoch=2000,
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
            payload=SAMPLE_PAYLOAD,
            approval_token=issued.token,
        )


def test_rbac_accepts_valid_token_once_then_blocks_jti_replay_and_prunes_expired() -> None:
    now = [5000.0]
    policy = RBACPolicy(
        read_only=False,
        approval_secret=STRONG_TEST_SECRET,
        approval_ttl_seconds=60,
        clock=lambda: now[0],
    )
    issued = mint_approval_token(
        action="bc_create_draft_journal",
        payload_sha256=hash_payload(SAMPLE_PAYLOAD),
        requester="controller@example.com",
        approval_secret=STRONG_TEST_SECRET,
        ttl_seconds=60,
        now_epoch=5000,
    )
    claims = policy.authorize_write(
        action="bc_create_draft_journal", payload=SAMPLE_PAYLOAD, approval_token=issued.token
    )
    assert claims["req"] == "controller@example.com"
    assert claims["act"] == "bc_create_draft_journal"

    with pytest.raises(D365GovernanceError) as replay_exc:
        policy.authorize_write(
            action="bc_create_draft_journal", payload=SAMPLE_PAYLOAD, approval_token=issued.token
        )
    assert replay_exc.value.code == "APPROVAL_TOKEN_REPLAYED"

    # Advance past expiry and authorize a fresh token to verify expired jti pruning.
    now[0] = 5100.0
    second = mint_approval_token(
        action="bc_create_draft_journal",
        payload_sha256=hash_payload(SAMPLE_PAYLOAD),
        requester="controller@example.com",
        approval_secret=STRONG_TEST_SECRET,
        ttl_seconds=60,
        now_epoch=5100,
    )
    policy.authorize_write(
        action="bc_create_draft_journal", payload=SAMPLE_PAYLOAD, approval_token=second.token
    )
    assert issued.jti not in policy._consumed_jtis
    assert second.jti in policy._consumed_jtis


def test_settings_rejects_default_or_short_approval_secret_in_live_write_mode() -> None:
    base_live = {
        "mode": "live",
        "read_only": False,
        "tenant_id": "00000000-0000-0000-0000-000000000001",
        "client_id": "11111111-1111-1111-1111-111111111111",
        "client_secret": SecretStr("client-secret"),
        "company_id": "22222222-2222-2222-2222-222222222222",
    }
    with pytest.raises(ValidationError, match="D365_APPROVAL_SECRET"):
        Settings(**base_live)  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="32 characters"):
        Settings(
            **base_live,  # type: ignore[arg-type]
            approval_secret=SecretStr("too-short-secret"),
        )

    valid = Settings(
        **base_live,  # type: ignore[arg-type]
        approval_secret=SecretStr(STRONG_TEST_SECRET),
    )
    assert valid.read_only is False


def test_cli_approve_mints_out_of_band_token_and_rejects_weak_secrets(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    digest = hash_payload({"journal_batch": "GENERAL"})
    monkeypatch.setenv("D365_APPROVAL_SECRET", DEFAULT_SANDBOX_APPROVAL_SECRET)
    rc_weak = approve_cli_main(
        [
            "--action",
            "bc_create_draft_journal",
            "--payload-sha256",
            digest,
            "--requester",
            "ops@example.com",
        ]
    )
    assert rc_weak == 2
    assert "32 characters" in capsys.readouterr().err

    monkeypatch.setenv("D365_APPROVAL_SECRET", STRONG_TEST_SECRET)
    rc_ok = approve_cli_main(
        [
            "--action",
            "bc_create_draft_journal",
            "--payload-sha256",
            digest,
            "--requester",
            "ops@example.com",
        ]
    )
    assert rc_ok == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["action"] == "bc_create_draft_journal"
    assert out_json["payload_sha256"] == digest
    assert "." in out_json["approval_token"]


def test_pii_redactor_handles_nested_structures_and_preserves_business_ids() -> None:
    redactor = PIIRedactor(enabled=True)
    raw: dict[str, Any] = {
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
    contacts: list[Any] = cleaned["contacts"]
    assert contacts[0]["email"] == "[REDACTED_EMAIL]"
    assert contacts[0]["phone"] == "[REDACTED_PHONE]"
    assert contacts[0]["iban"] == "[REDACTED_IBAN]"
    assert contacts[0]["groupedIban"] == "[REDACTED_IBAN]"
    assert contacts[1] == (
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
