"""Deterministic recursive PII redactor for ERP payloads and tool responses."""

from __future__ import annotations

import re
from typing import Any

# Ordered from highest specificity to lowest so structured IDs are not misclassified.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+\b")
_IBAN_COMPACT_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_IBAN_GROUPED_RE = re.compile(
    r"\b[A-Z]{2}\d{2}(?:\s[A-Z0-9]{4}){2,7}(?:\s[A-Z0-9]{1,4})?\b"
)
_CNIC_RE = re.compile(r"\b\d{5}-\d{7}-\d\b")
_SSN_RE = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_PHONE_INTL_RE = re.compile(
    r"(?<!\w)\+\d{1,3}[\s.-]?(?:\(\d{1,4}\)[\s.-]?)?(?:\d[\s.-]?){7,12}\d\b"
)
_PHONE_LOCAL_RE = re.compile(
    r"(?<!\w)(?:03\d{2}[-\s]?\d{7}|\(\d{3}\)\s?\d{3}[-\s]\d{4})\b"
)


class PIIRedactor:
    """Deterministically redacts IBAN, CNIC, SSN, email, and phone values across nested data."""

    def __init__(self, *, enabled: bool = True) -> None:
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        """Whether redaction is active."""
        return self._enabled

    def redact_text(self, value: str) -> str:
        """Redact all recognized PII patterns from a single string."""
        if not self._enabled or not value:
            return value

        redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
        redacted = _IBAN_GROUPED_RE.sub("[REDACTED_IBAN]", redacted)
        redacted = _IBAN_COMPACT_RE.sub("[REDACTED_IBAN]", redacted)
        redacted = _CNIC_RE.sub("[REDACTED_CNIC]", redacted)
        redacted = _SSN_RE.sub("[REDACTED_SSN]", redacted)
        redacted = _PHONE_INTL_RE.sub("[REDACTED_PHONE]", redacted)
        redacted = _PHONE_LOCAL_RE.sub("[REDACTED_PHONE]", redacted)
        return redacted

    def redact(self, payload: Any) -> Any:
        """Recursively redact PII in dicts, lists, tuples, and strings without mutating input."""
        if not self._enabled:
            return payload

        if isinstance(payload, str):
            return self.redact_text(payload)
        if isinstance(payload, dict):
            return {
                self.redact(key) if isinstance(key, str) else key: self.redact(val)
                for key, val in payload.items()
            }
        if isinstance(payload, list):
            return [self.redact(item) for item in payload]
        if isinstance(payload, tuple):
            return tuple(self.redact(item) for item in payload)
        return payload
