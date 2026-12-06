"""OData query escaping, date-filter construction, and draft journal validation helpers."""

from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

from dynamics365_mcp_server.exceptions import D365ValidationError

_GUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_YEAR_RE = re.compile(r"^(\d{4})$")
_DATE_RANGE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})$")
_ODATA_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r";"),
    re.compile(r"--"),
    re.compile(r"/\*|\*/"),
    re.compile(r"\$\w+\s*="),
    re.compile(r"'\s*(?:or|and|not)\b", re.IGNORECASE),
    re.compile(r"\b(?:eq|ne|gt|ge|lt|le)\b", re.IGNORECASE),
)


def escape_odata_string(value: str, *, field_name: str = "filter_value") -> str:
    """Validate and escape an OData string literal, rejecting injection tokens."""
    if not isinstance(value, str):
        raise D365ValidationError(
            f"{field_name} must be a string.",
            field_errors=[{"field": field_name, "message": "Expected a string value."}],
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise D365ValidationError(
            f"{field_name} contains disallowed control characters.",
            field_errors=[{"field": field_name, "message": "Control characters are rejected."}],
        )
    for pattern in _ODATA_INJECTION_PATTERNS:
        if pattern.search(value):
            raise D365ValidationError(
                f"{field_name} contains disallowed OData filter syntax.",
                field_errors=[{"field": field_name, "message": "Disallowed OData filter token."}],
            )
    return value.replace("'", "''")


def validate_guid(value: str, *, field_name: str = "id") -> str:
    """Validate that an OData entity identifier is a canonical UUID/GUID."""
    if not _GUID_RE.match(value):
        raise D365ValidationError(
            f"{field_name} must be a valid GUID.",
            field_errors=[{"field": field_name, "message": f"Invalid GUID '{value}'."}],
        )
    return value


def build_trial_balance_date_filter(period: str) -> str:
    """Translate a period specifier into a Business Central trialBalances dateFilter clause."""
    cleaned = escape_odata_string(period.strip(), field_name="period")
    if month_match := _MONTH_RE.match(cleaned):
        year, month = int(month_match.group(1)), int(month_match.group(2))
        if not 1 <= month <= 12:
            raise D365ValidationError(
                f"Invalid month in period '{period}'.",
                field_errors=[{"field": "period", "message": "Month must be 01..12."}],
            )
        last_day = calendar.monthrange(year, month)[1]
        return (
            f"dateFilter ge {year:04d}-{month:02d}-01 "
            f"and dateFilter le {year:04d}-{month:02d}-{last_day:02d}"
        )

    if range_match := _DATE_RANGE_RE.match(cleaned):
        start = _parse_iso_date(range_match.group(1), "period")
        end = _parse_iso_date(range_match.group(2), "period")
        if start > end:
            raise D365ValidationError(
                "Trial balance period start date cannot exceed end date.",
                field_errors=[{"field": "period", "message": "Start date must be <= end date."}],
            )
        return f"dateFilter ge {start.isoformat()} and dateFilter le {end.isoformat()}"

    if year_match := _YEAR_RE.match(cleaned):
        year = int(year_match.group(1))
        return f"dateFilter ge {year:04d}-01-01 and dateFilter le {year:04d}-12-31"

    parsed = _parse_iso_date(cleaned, "period")
    return f"dateFilter le {parsed.isoformat()}"


def _parse_iso_date(raw: str, field_name: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise D365ValidationError(
            f"{field_name} '{raw}' must be YYYY, YYYY-MM, "
            "YYYY-MM-DD, or YYYY-MM-DD..YYYY-MM-DD.",
            field_errors=[{"field": field_name, "message": f"Invalid date/period '{raw}'."}],
        ) from exc


def validate_journal_lines(
    lines: list[dict[str, Any]],
    *,
    posting_date: str,
    journal_batch: str,
) -> list[dict[str, Any]]:
    """Validate draft journal balance and normalize lines into BC API v2.0 journalLines payloads."""
    _parse_iso_date(posting_date, "posting_date")
    if not lines:
        raise D365ValidationError(
            "Draft journal requires at least one journal line.",
            field_errors=[{"field": "lines", "message": "At least one line is required."}],
        )

    normalized: list[dict[str, Any]] = []
    running_total = 0.0
    for idx, line in enumerate(lines, start=1):
        account = str(line.get("accountNumber") or line.get("account_number") or "").strip()
        if not account:
            raise D365ValidationError(
                f"Journal line {idx} is missing accountNumber.",
                field_errors=[{"field": f"lines[{idx - 1}].accountNumber", "message": "Required."}],
            )
        raw_amount = line.get("amount")
        if not isinstance(raw_amount, (int, float)) or isinstance(raw_amount, bool):
            raise D365ValidationError(
                f"Journal line {idx} has an invalid numeric amount.",
                field_errors=[{"field": f"lines[{idx - 1}].amount", "message": "Must be numeric."}],
            )
        amount = float(raw_amount)
        running_total += amount
        line_date = str(line.get("postingDate") or posting_date)
        _parse_iso_date(line_date, f"lines[{idx - 1}].postingDate")
        normalized.append(
            {
                "accountType": str(line.get("accountType") or "G/L Account"),
                "accountNumber": account,
                "documentNumber": str(line.get("documentNumber") or f"DRAFT-{idx:04d}"),
                "postingDate": line_date,
                "amount": amount,
                "description": str(line.get("description") or f"Draft journal {journal_batch}"),
            }
        )

    if abs(running_total) > 0.01:
        raise D365ValidationError(
            "Draft journal lines must balance to zero (debits equal credits).",
            field_errors=[
                {
                    "field": "lines",
                    "message": f"Net journal balance is {running_total:.2f}; expected 0.00.",
                }
            ],
        )
    return normalized
