"""Default-deny RBAC and single-use HMAC-SHA256 write-approval verification."""

from __future__ import annotations

import hmac
import shlex
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from dynamics365_mcp_server.exceptions import D365GovernanceError
from dynamics365_mcp_server.governance.approval import (
    READ_TOOLS,
    WRITE_TOOLS,
    ApprovalRequest,
    decode_claims,
    hash_payload,
    sign_claims,
)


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
        self._consumed_jtis: dict[str, int] = {}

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

    def create_approval_request(
        self,
        *,
        action: str,
        payload: dict[str, Any],
        requester: str,
    ) -> ApprovalRequest:
        """Prepare a pending out-of-band human approval request without minting a token."""
        if action not in WRITE_TOOLS:
            raise D365GovernanceError(
                f"Cannot request approval for unknown write action '{action}'.",
                details={"action": action},
            )
        if self._read_only:
            raise D365GovernanceError(
                "Server is running with D365_READ_ONLY=true; write approvals are disabled.",
                details={"action": action, "read_only": True},
            )
        if not requester.strip():
            raise D365GovernanceError("requester must be a non-empty identity string.")

        now = int(self._clock())
        payload_digest = hash_payload(payload)
        requested_at = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        operator_command = (
            f"d365-mcp-approve --action {shlex.quote(action)} "
            f"--payload-sha256 {payload_digest} "
            f"--requester {shlex.quote(requester.strip())}"
        )
        return ApprovalRequest(
            status="pending_human_approval",
            action=action,
            requester=requester.strip(),
            payload_sha256=payload_digest,
            requested_at=requested_at,
            ttl_seconds=self._ttl_seconds,
            operator_command=operator_command,
        )

    def authorize_write(
        self,
        *,
        action: str,
        payload: dict[str, Any],
        approval_token: str | None,
    ) -> dict[str, Any]:
        """Enforce read_only=False and validate a single-use HMAC approval token."""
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
        expected_sig = sign_claims(encoded_claims, self._secret_bytes)
        if not hmac.compare_digest(provided_sig, expected_sig):
            raise D365GovernanceError(
                "Write denied: invalid HMAC approval token signature.",
                details={"action": action},
            )

        claims = decode_claims(encoded_claims)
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

        now = int(self._clock())
        exp = claims.get("exp")
        if not isinstance(exp, int) or isinstance(exp, bool) or now > exp:
            raise D365GovernanceError(
                "Write denied: HMAC approval token has expired.",
                details={"action": action},
            )

        jti = claims.get("jti")
        if not isinstance(jti, str) or not jti.strip():
            raise D365GovernanceError(
                "Write denied: approval token is missing a valid 'jti' nonce.",
                details={"action": action},
            )

        self._prune_expired_jtis(now)
        if jti in self._consumed_jtis:
            raise D365GovernanceError(
                "Write denied: HMAC approval token has already been used (replayed).",
                code="APPROVAL_TOKEN_REPLAYED",
                details={"action": action, "jti": jti},
            )
        self._consumed_jtis[jti] = exp
        return claims

    def _prune_expired_jtis(self, now: int) -> None:
        self._consumed_jtis = {k: exp for k, exp in self._consumed_jtis.items() if exp >= now}
