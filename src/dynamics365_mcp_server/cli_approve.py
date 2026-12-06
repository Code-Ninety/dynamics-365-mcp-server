"""Out-of-band operator CLI for minting single-use HMAC-SHA256 write approval tokens."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from dynamics365_mcp_server.config import (
    DEFAULT_SANDBOX_APPROVAL_SECRET,
    MIN_APPROVAL_SECRET_LENGTH,
)
from dynamics365_mcp_server.exceptions import D365GovernanceError
from dynamics365_mcp_server.governance.approval import WRITE_TOOLS, mint_approval_token


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the out-of-band approval CLI."""
    parser = argparse.ArgumentParser(
        prog="d365-mcp-approve",
        description=(
            "Mint a single-use HMAC-SHA256 write approval token out-of-band for a "
            "human-reviewed Business Central MCP payload digest."
        ),
    )
    parser.add_argument(
        "--action",
        required=True,
        choices=sorted(WRITE_TOOLS),
        help="Controlled write tool name being approved.",
    )
    parser.add_argument(
        "--payload-sha256",
        required=True,
        help="Canonical 64-character lowercase SHA-256 hex digest of the reviewed payload.",
    )
    parser.add_argument(
        "--requester",
        required=True,
        help="Identity of the human approver or requester recorded in token claims.",
    )
    parser.add_argument(
        "--ttl",
        type=int,
        default=None,
        help="Token validity window in seconds (30-3600; defaults to D365_APPROVAL_TTL_SECONDS).",
    )
    parser.add_argument(
        "--token-only",
        action="store_true",
        help="Print only the signed approval token string instead of JSON metadata.",
    )
    return parser


def _resolve_ttl(cli_ttl: int | None) -> int:
    if cli_ttl is not None:
        return cli_ttl
    raw_env = os.environ.get("D365_APPROVAL_TTL_SECONDS", "300")
    try:
        return int(raw_env)
    except ValueError as exc:
        raise D365GovernanceError(
            f"Invalid D365_APPROVAL_TTL_SECONDS value: {raw_env!r}."
        ) from exc


def _resolve_secret() -> str:
    secret = os.environ.get("D365_APPROVAL_SECRET", "")
    if (
        not secret
        or secret == DEFAULT_SANDBOX_APPROVAL_SECRET
        or len(secret) < MIN_APPROVAL_SECRET_LENGTH
    ):
        raise D365GovernanceError(
            "D365_APPROVAL_SECRET must be set to a non-default secret of at least 32 characters."
        )
    return secret


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for human operators to mint out-of-band write approval tokens."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        secret = _resolve_secret()
        ttl_seconds = _resolve_ttl(args.ttl)
        issued = mint_approval_token(
            action=args.action,
            payload_sha256=args.payload_sha256,
            requester=args.requester,
            approval_secret=secret,
            ttl_seconds=ttl_seconds,
        )
    except D365GovernanceError as exc:
        print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2

    if args.token_only:
        print(issued.token)
    else:
        print(
            json.dumps(
                {
                    "approval_token": issued.token,
                    "action": issued.action,
                    "payload_sha256": issued.payload_sha256,
                    "expires_at_epoch": issued.expires_at_epoch,
                    "jti": issued.jti,
                },
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
