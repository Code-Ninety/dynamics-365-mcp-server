"""Default-deny RBAC and HMAC-SHA256 write-approval verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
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


@dataclass(frozen=True, slots=True)
class ApprovalToken:
    """Issued HMAC-SHA256 approval token bound to a write action and payload digest."""

    token: str
    action: str
    payload_sha256: str
    expires_at_epoch: int


def hash_payload(payload: dict[str, Any]) -> str:
    """Compute a canonical SHA-256 hex digest for a JSON-serializable parameter mapping."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class RBACPolicy:
    """Default-deny policy engine requiring explicit read_only=False and HMAC approval."""

    def __init__(
        self,
        *,
        read_only: bool,
        approval_secret: str,
        approval_ttl_seconds: int = 300,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._read_only = read_only
        self._secret_bytes = approval_secret.encode("utf-8")
        self._ttl_seconds = approval_ttl_seconds
        self._clock = clock

    @property
    def read_only(self) -> bool:
        """Whether write tools are unconditionally blocked."""
        return self._read_only

    def authorize_read(self, tool_name: str) -> None:
        """Verify that the named tool is an allowed read/validation operation."""
        if tool_name not in READ_TOOLS:
            raise D365GovernanceError(
                f"Tool '{tool_name}' is not permitted by read-only RBAC allowlist.",
                details={"tool": tool_name},
            )

    def issue_approval_token(
        self,
        *,
        action: str,
        payload: dict[str, Any],
        requester: str,
    ) -> ApprovalToken:
        """Issue a short-lived HMAC-SHA256 approval token bound to an action and payload."""
        if action not in WRITE_TOOLS:
            raise D365GovernanceError(
                f"Cannot issue approval token for unknown write action '{action}'.",
                details={"action": action},
            )
        if self._read_only:
            raise D365GovernanceError(
                "Server is running with D365_READ_ONLY=true; write approvals are disabled.",
                details={"action": action, "read_only": True},
            )

        now = int(self._clock())
        expires_at = now + self._ttl_seconds
        payload_digest = hash_payload(payload)
        claims = {
            "act": action,
            "phd": payload_digest,
            "req": requester,
            "iat": now,
            "exp": expires_at,
            "jti": secrets.token_hex(8),
        }
        encoded_claims = self._b64url_encode(
            json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        signature = self._sign(encoded_claims)
        return ApprovalToken(
            token=f"{encoded_claims}.{signature}",
            action=action,
            payload_sha256=payload_digest,
            expires_at_epoch=expires_at,
        )

    def authorize_write(
        self,
        *,
        action: str,
        payload: dict[str, Any],
        approval_token: str | None,
    ) -> dict[str, Any]:
        """Enforce read_only=False and validate an HMAC approval token for a write tool."""
        if action not in WRITE_TOOLS:
            raise D365GovernanceError(
                f"Write tool '{action}' is not in the governance write allowlist.",
                details={"action": action},
            )
        if self._read_only:
            raise D365GovernanceError(
                "Write denied: D365_READ_ONLY=true blocks all Business Central mutations.",
                details={"action": action, "read_only": True},
            )
        if not approval_token or "." not in approval_token:
            raise D365GovernanceError(
                "Write denied: missing or malformed HMAC approval token.",
                details={"action": action},
            )

        encoded_claims, provided_sig = approval_token.split(".", 1)
        expected_sig = self._sign(encoded_claims)
        if not hmac.compare_digest(provided_sig, expected_sig):
            raise D365GovernanceError(
                "Write denied: invalid HMAC approval token signature.",
                details={"action": action},
            )

        claims = self._decode_claims(encoded_claims)
        if claims.get("act") != action:
            raise D365GovernanceError(
                "Write denied: approval token action mismatch.",
                details={"expected_action": action, "token_action": claims.get("act")},
            )

        expected_digest = hash_payload(payload)
        if claims.get("phd") != expected_digest:
            raise D365GovernanceError(
                "Write denied: approval token payload digest does not match request.",
                details={"action": action},
            )

        exp = claims.get("exp")
        if not isinstance(exp, int) or int(self._clock()) > exp:
            raise D365GovernanceError(
                "Write denied: HMAC approval token has expired.",
                details={"action": action},
            )
        return claims

    def _sign(self, encoded_claims: str) -> str:
        digest = hmac.new(
            self._secret_bytes,
            encoded_claims.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return self._b64url_encode(digest)

    @staticmethod
    def _b64url_encode(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    @staticmethod
    def _decode_claims(encoded_claims: str) -> dict[str, Any]:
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
