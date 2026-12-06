"""Jurisdiction-specific fiscal invoice validation rules and shared primitives."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

_PK_NTN_RE = re.compile(r"^\d{7}$")
_PK_CNIC_RE = re.compile(r"^(?:\d{13}|\d{5}-\d{7}-\d)$")
_PK_STRN_RE = re.compile(r"^\d{13}$")
_SA_VAT_RE = re.compile(r"^3\d{13}3$")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_AE_TRN_RE = re.compile(r"^\d{15}$")
_TOLERANCE = 0.05


def add_error(errors: list[dict[str, str]], field: str, code: str, message: str) -> None:
    """Append a structured field-level validation error."""
    errors.append({"field": field, "code": code, "message": message})


def require_non_empty_str(
    payload: dict[str, Any], field: str, errors: list[dict[str, str]]
) -> None:
    val = payload.get(field)
    if not isinstance(val, str) or not val.strip():
        add_error(errors, field, "REQUIRED_FIELD", f"{field} must be a non-empty string.")


def require_iso_date(payload: dict[str, Any], field: str, errors: list[dict[str, str]]) -> None:
    val = payload.get(field)
    if not isinstance(val, str):
        add_error(errors, field, "INVALID_DATE", f"{field} must be an ISO YYYY-MM-DD date.")
        return
    try:
        date.fromisoformat(val)
    except ValueError:
        add_error(errors, field, "INVALID_DATE", f"{field} '{val}' is not ISO YYYY-MM-DD.")


def require_iso_datetime(
    payload: dict[str, Any], field: str, errors: list[dict[str, str]]
) -> None:
    val = payload.get(field)
    if not isinstance(val, str):
        add_error(errors, field, "INVALID_TIMESTAMP", f"{field} must be ISO-8601 timestamp.")
        return
    try:
        datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        add_error(errors, field, "INVALID_TIMESTAMP", f"{field} '{val}' is not ISO-8601.")


def require_float(
    payload: dict[str, Any], field: str, errors: list[dict[str, str]], *, min_val: float
) -> float | None:
    val = payload.get(field)
    if not isinstance(val, (int, float)) or isinstance(val, bool) or float(val) < min_val:
        add_error(errors, field, "INVALID_NUMERIC", f"{field} must be >= {min_val}.")
        return None
    return float(val)


def validate_vat_totals(
    payload: dict[str, Any], *, expected_rates: tuple[float, ...], errors: list[dict[str, str]]
) -> None:
    subtotal = require_float(payload, "subtotal", errors, min_val=0.01)
    vat_rate = require_float(payload, "vat_rate", errors, min_val=0.0)
    vat_amount = require_float(payload, "vat_amount", errors, min_val=0.0)
    total = require_float(payload, "total_amount", errors, min_val=0.01)

    if vat_rate is not None and all(abs(vat_rate - r) > 1e-6 for r in expected_rates):
        allowed = ", ".join(f"{r:.2f}" for r in expected_rates)
        add_error(errors, "vat_rate", "INVALID_VAT_RATE", f"vat_rate must be in: {allowed}.")
    if subtotal is not None and vat_rate is not None and vat_amount is not None:
        expected_vat = round(subtotal * vat_rate, 2)
        if abs(vat_amount - expected_vat) > _TOLERANCE:
            add_error(
                errors, "vat_amount", "VAT_CALCULATION_MISMATCH",
                f"vat_amount {vat_amount:.2f} != expected {expected_vat:.2f}.",
            )
    if subtotal is not None and vat_amount is not None and total is not None:
        expected_total = round(subtotal + vat_amount, 2)
        if abs(total - expected_total) > _TOLERANCE:
            add_error(
                errors, "total_amount", "TOTAL_MISMATCH",
                f"total_amount {total:.2f} != expected {expected_total:.2f}.",
            )


def validate_fbr_iris(payload: dict[str, Any], errors: list[dict[str, str]]) -> None:
    """Validate Pakistan FBR IRIS digital invoicing payload."""
    require_non_empty_str(payload, "invoice_number", errors)
    require_iso_date(payload, "invoice_date", errors)
    seller_ntn = str(payload.get("seller_ntn", ""))
    if not (_PK_NTN_RE.match(seller_ntn) or _PK_CNIC_RE.match(seller_ntn)):
        add_error(
            errors, "seller_ntn", "INVALID_PK_NTN", "seller_ntn must be 7-digit NTN or CNIC."
        )
    tax_rate = require_float(payload, "sales_tax_rate", errors, min_val=0.0)
    if (
        tax_rate is not None
        and tax_rate > 0
        and not _PK_STRN_RE.match(str(payload.get("strn", "")))
    ):
        add_error(errors, "strn", "INVALID_PK_STRN", "strn must be a 13-digit numeric STRN.")
    buyer_type = payload.get("buyer_type")
    if buyer_type not in ("registered", "unregistered"):
        add_error(
            errors, "buyer_type", "INVALID_BUYER_TYPE",
            "buyer_type must be 'registered' or 'unregistered'.",
        )
    elif buyer_type == "registered":
        buyer_ntn = str(payload.get("buyer_ntn", ""))
        if not (_PK_NTN_RE.match(buyer_ntn) or _PK_CNIC_RE.match(buyer_ntn)):
            add_error(
                errors, "buyer_ntn", "INVALID_BUYER_NTN",
                "Registered buyers require a valid 7-digit NTN or CNIC.",
            )
    subtotal = require_float(payload, "subtotal", errors, min_val=0.01)
    sales_tax = require_float(payload, "sales_tax_amount", errors, min_val=0.0)
    further_tax = float(payload.get("further_tax_amount", 0.0) or 0.0)
    total = require_float(payload, "total_amount", errors, min_val=0.01)
    if subtotal is not None and tax_rate is not None and sales_tax is not None:
        expected_tax = round(subtotal * tax_rate, 2)
        if abs(sales_tax - expected_tax) > _TOLERANCE:
            add_error(
                errors, "sales_tax_amount", "TAX_CALCULATION_MISMATCH",
                f"sales_tax_amount {sales_tax:.2f} != expected {expected_tax:.2f}.",
            )
    if subtotal is not None and sales_tax is not None and total is not None:
        expected_total = round(subtotal + sales_tax + further_tax, 2)
        if abs(total - expected_total) > _TOLERANCE:
            add_error(
                errors, "total_amount", "TOTAL_MISMATCH",
                f"total_amount {total:.2f} != expected {expected_total:.2f}.",
            )


def validate_zatca_p2(payload: dict[str, Any], errors: list[dict[str, str]]) -> None:
    """Validate Saudi ZATCA Phase 2 e-invoicing payload."""
    if not _SA_VAT_RE.match(str(payload.get("seller_vat_number", ""))):
        add_error(
            errors, "seller_vat_number", "INVALID_ZATCA_VAT_ID",
            "seller_vat_number must be 15 digits starting and ending with '3'.",
        )
    if not _UUID_RE.match(str(payload.get("invoice_uuid", ""))):
        add_error(errors, "invoice_uuid", "INVALID_INVOICE_UUID", "invoice_uuid must be a UUID.")
    icv = payload.get("icv")
    if not isinstance(icv, int) or isinstance(icv, bool) or icv < 1:
        add_error(errors, "icv", "INVALID_ICV", "icv must be a positive integer >= 1.")
    pih = payload.get("pih")
    if not isinstance(pih, str) or len(pih.strip()) < 16:
        add_error(errors, "pih", "INVALID_PIH", "pih must be a non-empty SHA-256 hash string.")
    if not isinstance(payload.get("qr_tlv_base64"), str) or not payload["qr_tlv_base64"]:
        add_error(errors, "qr_tlv_base64", "MISSING_QR_TLV", "qr_tlv_base64 is required.")
    require_iso_datetime(payload, "issue_timestamp", errors)
    invoice_type = payload.get("invoice_type")
    if invoice_type not in ("standard", "simplified"):
        add_error(
            errors, "invoice_type", "INVALID_ZATCA_INVOICE_TYPE",
            "invoice_type must be 'standard' or 'simplified'.",
        )
    elif invoice_type == "standard" and not _SA_VAT_RE.match(
        str(payload.get("buyer_vat_number", ""))
    ):
        add_error(
            errors, "buyer_vat_number", "INVALID_BUYER_VAT_ID",
            "Standard B2B ZATCA invoices require a 15-digit buyer_vat_number.",
        )
    if payload.get("currency") != "SAR":
        add_error(errors, "currency", "INVALID_CURRENCY", "ZATCA Phase 2 requires SAR currency.")
    validate_vat_totals(payload, expected_rates=(0.15, 0.0), errors=errors)


def validate_uae_vat(payload: dict[str, Any], errors: list[dict[str, str]]) -> None:
    """Validate UAE 5% Federal Tax Authority VAT invoice payload."""
    require_non_empty_str(payload, "invoice_number", errors)
    require_iso_date(payload, "issue_date", errors)
    if not _AE_TRN_RE.match(str(payload.get("seller_trn", ""))):
        add_error(
            errors, "seller_trn", "INVALID_UAE_TRN", "seller_trn must be a 15-digit UAE TRN."
        )
    supply_type = payload.get("supply_type")
    if supply_type not in ("standard", "zero_rated", "exempt"):
        add_error(
            errors, "supply_type", "INVALID_SUPPLY_TYPE",
            "supply_type must be 'standard', 'zero_rated', or 'exempt'.",
        )
        allowed_rates: tuple[float, ...] = (0.05, 0.0)
    elif supply_type == "standard":
        allowed_rates = (0.05,)
    else:
        allowed_rates = (0.0,)
    validate_vat_totals(payload, expected_rates=allowed_rates, errors=errors)
    total = payload.get("total_amount")
    if (
        isinstance(total, (int, float))
        and not isinstance(total, bool)
        and total > 10000.0
        and supply_type == "standard"
        and not str(payload.get("buyer_name", "")).strip()
    ):
        add_error(
            errors, "buyer_name", "MISSING_BUYER_NAME",
            "Full UAE tax invoices over AED 10,000 require buyer_name.",
        )
