"""Out-of-band HMAC-SHA256 approval request and token minting primitives."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any

from dynamics365_mcp_server.exceptions import D365GovernanceError

READ_TOOLS: frozenset[str] = frozenset(
    {
        "bc_get_customer_ledger",
        "bc_get_gl_trial_balance",
        "bc_get_purchase_orders",
        "bc_validate_tax_invoice",
        "bc_request_write_approval",
    }
)
WRITE_TOOLS: frozenset[str] = frozenset({"bc_create_draft_journal"})
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """Pending out-of-band human approval request returned to an MCP client."""

    status: str
    action: str
    requester: str
    payload_sha256: str
    requested_at: str
    ttl_seconds: int
    operator_command: str


@dataclass(frozen=True, slots=True)
class ApprovalToken:
    """Issued HMAC-SHA256 approval token bound to a write action and payload digest."""

    token: str
    action: str
    payload_sha256: str
    expires_at_epoch: int
    jti: str


def hash_payload(payload: dict[str, Any]) -> str:
    """Compute a canonical SHA-256 hex digest for a JSON-serializable parameter mapping."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def b64url_encode(raw: bytes) -> str:
    """Encode bytes using unpadded URL-safe base64."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign_claims(encoded_claims: str, secret_bytes: bytes) -> str:
    """Compute the base64url HMAC-SHA256 signature for encoded token claims."""
    digest = hmac.new(secret_bytes, encoded_claims.encode("ascii"), hashlib.sha256).digest()
    return b64url_encode(digest)


def decode_claims(encoded_claims: str) -> dict[str, Any]:
    """Decode and parse base64url-encoded JSON claims from an approval token."""
    padding = "=" * (-len(encoded_claims) % 4)
    try:
        raw = base64.urlsafe_b64decode(f"{encoded_claims}{padding}".encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise D365GovernanceError(
            "Write denied: approval token claims could not be decoded."
        ) from exc
    if not isinstance(parsed, dict):
        raise D365GovernanceError("Write denied: approval token claims must be an object.")
    return parsed


def mint_approval_token(
    *,
    action: str,
    payload_sha256: str,
    requester: str,
    approval_secret: str,
    ttl_seconds: int = 300,
    now_epoch: int | None = None,
) -> ApprovalToken:
    """Mint a short-lived HMAC-SHA256 approval token for a reviewed payload digest."""
    if action not in WRITE_TOOLS:
        raise D365GovernanceError(
            f"Cannot issue approval token for unknown write action '{action}'.",
            details={"action": action},
        )
    if not _SHA256_HEX_RE.match(payload_sha256):
        raise D365GovernanceError(
            "payload_sha256 must be a 64-character lowercase hexadecimal SHA-256 digest."
        )
    if not requester.strip():
        raise D365GovernanceError("requester must be a non-empty identity string.")
    if not 30 <= ttl_seconds <= 3600:
        raise D365GovernanceError("ttl_seconds must be between 30 and 3600 seconds.")

    now = int(time.time()) if now_epoch is None else now_epoch
    expires_at = now + ttl_seconds
    jti = secrets.token_hex(16)
    claims = {
        "act": action,
        "phd": payload_sha256,
        "req": requester.strip(),
        "iat": now,
        "exp": expires_at,
        "jti": jti,
    }
    encoded_claims = b64url_encode(
        json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    signature = sign_claims(encoded_claims, approval_secret.encode("utf-8"))
    return ApprovalToken(
        token=f"{encoded_claims}.{signature}",
        action=action,
        payload_sha256=payload_sha256,
        expires_at_epoch=expires_at,
        jti=jti,
    )
