"""Structured JSON audit logger with deterministic SHA-256 parameter hashing."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from dynamics365_mcp_server.governance.approval import hash_payload

_LOGGER = logging.getLogger("dynamics365_mcp_server.audit")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """Immutable audit record emitted for every MCP tool execution attempt."""

    timestamp_utc: str
    tool_name: str
    mode: str
    outcome: str
    params_sha256: str
    read_only: bool
    error_code: str | None = None


class AuditLogger:
    """Emits structured JSON audit records without persisting raw PII or secrets."""

    def __init__(self, *, sink: Callable[[str], None] | None = None) -> None:
        self._sink = sink
        self._events: list[AuditEvent] = []

    @property
    def events(self) -> tuple[AuditEvent, ...]:
        """Return an immutable snapshot of recorded audit events."""
        return tuple(self._events)

    def record(
        self,
        *,
        tool_name: str,
        mode: str,
        outcome: str,
        params: dict[str, Any],
        read_only: bool,
        error_code: str | None = None,
    ) -> AuditEvent:
        """Hash parameters with SHA-256, record the event, and emit structured JSON."""
        event = AuditEvent(
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            tool_name=tool_name,
            mode=mode,
            outcome=outcome,
            params_sha256=hash_payload(params),
            read_only=read_only,
            error_code=error_code,
        )
        self._events.append(event)
        serialized = json.dumps(asdict(event), separators=(",", ":"), sort_keys=True)
        if self._sink is not None:
            self._sink(serialized)
        else:
            _LOGGER.info(serialized)
        return event
