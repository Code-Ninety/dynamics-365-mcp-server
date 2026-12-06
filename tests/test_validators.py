"""Tests for Pakistan FBR IRIS, Saudi ZATCA Phase 2, and UAE 5% VAT invoice validators."""

from __future__ import annotations

from typing import Any

import pytest

from dynamics365_mcp_server.exceptions import D365ValidationError
from dynamics365_mcp_server.validators.fiscal_tax import FiscalTaxValidator
from dynamics365_mcp_server.validators.zatca_tlv import decode_zatca_tlv, encode_zatca_tlv


def _valid_zatca_tags(
    *,
    vat_number: str = "300000000000003",
    total_amount: str = "2300.00",
    vat_amount: str = "300.00",
) -> dict[int, bytes | str]:
    return {
        1: "Riyadh Precision Manufacturing Co",
        2: vat_number,
        3: "2026-03-15T10:30:00Z",
        4: total_amount,
        5: vat_amount,
        6: b"\xaa" * 32,
        7: b"\xbb" * 64,
        8: b"\xcc" * 65,
    }


def _valid_zatca_payload(qr_tlv_base64: str | None = None) -> dict[str, Any]:
    return {
        "seller_vat_number": "300000000000003",
        "buyer_vat_number": "311111111111113",
        "invoice_uuid": "123e4567-e89b-12d3-a456-426614174000",
        "icv": 42,
        "pih": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        "qr_tlv_base64": qr_tlv_base64 or encode_zatca_tlv(_valid_zatca_tags()),
        "issue_timestamp": "2026-03-15T10:30:00Z",
        "invoice_type": "standard",
        "currency": "SAR",
        "subtotal": 2000.0,
        "vat_rate": 0.15,
        "vat_amount": 300.0,
        "total_amount": 2300.0,
    }


def test_fbr_iris_valid_invoice_passes() -> None:
    payload = {
        "invoice_number": "FBR-2026-001",
        "invoice_date": "2026-03-15",
        "seller_ntn": "1234567",
        "strn": "3277876543210",
        "buyer_type": "registered",
        "buyer_ntn": "35202-1234567-1",
        "subtotal": 100000.0,
        "sales_tax_rate": 0.18,
        "sales_tax_amount": 18000.0,
        "total_amount": 118000.0,
    }
    res = FiscalTaxValidator().validate("PK_FBR_IRIS", payload)
    assert res.valid is True
    assert res.field_errors == []


def test_fbr_iris_invalid_invoice_reports_exact_field_errors() -> None:
    invalid_payload = {
        "invoice_number": "",
        "invoice_date": "15-03-2026",
        "seller_ntn": "BAD",
        "strn": "123",
        "buyer_type": "registered",
        "buyer_ntn": "",
        "subtotal": 1000.0,
        "sales_tax_rate": 0.18,
        "sales_tax_amount": 100.0,
        "total_amount": 1200.0,
    }
    res = FiscalTaxValidator().validate("PK_FBR_IRIS", invalid_payload)
    assert res.valid is False
    error_fields = {err["field"] for err in res.field_errors}
    assert {
        "invoice_number",
        "invoice_date",
        "seller_ntn",
        "strn",
        "buyer_ntn",
        "sales_tax_amount",
        "total_amount",
    }.issubset(error_fields)

    with pytest.raises(D365ValidationError) as exc_info:
        FiscalTaxValidator().validate("PK_FBR_IRIS", invalid_payload, raise_on_error=True)
    assert len(exc_info.value.field_errors) >= 6


def test_zatca_phase2_valid_standard_invoice_passes() -> None:
    payload = _valid_zatca_payload()
    decoded = decode_zatca_tlv(payload["qr_tlv_base64"])
    assert set(decoded.keys()) == {1, 2, 3, 4, 5, 6, 7, 8}
    assert decoded[2].decode("utf-8") == "300000000000003"
    res = FiscalTaxValidator().validate("SA_ZATCA_P2", payload)
    assert res.valid is True


def test_zatca_phase2_rejects_malformed_truncated_and_mismatched_tlv() -> None:
    validator = FiscalTaxValidator()

    bad_b64 = validator.validate("SA_ZATCA_P2", _valid_zatca_payload("not!valid!base64"))
    assert bad_b64.valid is False
    assert bad_b64.field_errors[0]["code"] == "INVALID_QR_TLV"

    import base64

    truncated_qr = base64.b64encode(b"\x01\x10Seller").decode("ascii")
    trunc_res = validator.validate("SA_ZATCA_P2", _valid_zatca_payload(truncated_qr))
    assert trunc_res.valid is False
    assert trunc_res.field_errors[0]["code"] == "INVALID_QR_TLV"

    phase1_only = encode_zatca_tlv({k: v for k, v in _valid_zatca_tags().items() if k <= 5})
    missing_p2 = validator.validate("SA_ZATCA_P2", _valid_zatca_payload(phase1_only))
    assert missing_p2.valid is False
    assert missing_p2.field_errors[0]["code"] == "MISSING_QR_TLV_TAGS"

    mismatch_qr = encode_zatca_tlv(
        _valid_zatca_tags(
            vat_number="399999999999993",
            total_amount="9999.00",
            vat_amount="50.00",
        )
    )
    mismatch_res = validator.validate("SA_ZATCA_P2", _valid_zatca_payload(mismatch_qr))
    assert mismatch_res.valid is False
    codes = {err["code"] for err in mismatch_res.field_errors}
    assert {"QR_VAT_MISMATCH", "QR_TOTAL_MISMATCH", "QR_VAT_TOTAL_MISMATCH"}.issubset(codes)

    short_crypto_tags = _valid_zatca_tags()
    short_crypto_tags[6] = b"short"
    short_crypto_res = validator.validate(
        "SA_ZATCA_P2", _valid_zatca_payload(encode_zatca_tlv(short_crypto_tags))
    )
    assert short_crypto_res.valid is False
    assert short_crypto_res.field_errors[0]["code"] == "INVALID_QR_TAG_6"


def test_zatca_phase2_invalid_invoice_reports_exact_field_errors() -> None:
    invalid_payload = {
        "seller_vat_number": "100000000000001",
        "invoice_uuid": "not-a-uuid",
        "icv": 0,
        "pih": "short",
        "qr_tlv_base64": "",
        "issue_timestamp": "bad-ts",
        "invoice_type": "standard",
        "currency": "USD",
        "subtotal": 2000.0,
        "vat_rate": 0.15,
        "vat_amount": 250.0,
        "total_amount": 2250.0,
    }
    res = FiscalTaxValidator().validate("SA_ZATCA_P2", invalid_payload)
    assert res.valid is False
    error_fields = {err["field"] for err in res.field_errors}
    assert {
        "seller_vat_number",
        "invoice_uuid",
        "icv",
        "pih",
        "qr_tlv_base64",
        "buyer_vat_number",
        "currency",
        "vat_amount",
    }.issubset(error_fields)


def test_uae_vat_valid_standard_and_zero_rated_invoices_pass() -> None:
    validator = FiscalTaxValidator()
    standard = {
        "invoice_number": "UAE-INV-2026-77",
        "issue_date": "2026-03-15",
        "seller_trn": "100234567890123",
        "supply_type": "standard",
        "buyer_name": "Emirates Industrial Group LLC",
        "subtotal": 20000.0,
        "vat_rate": 0.05,
        "vat_amount": 1000.0,
        "total_amount": 21000.0,
    }
    zero_rated = {
        "invoice_number": "UAE-EXP-2026-12",
        "issue_date": "2026-03-15",
        "seller_trn": "100234567890123",
        "supply_type": "zero_rated",
        "subtotal": 5000.0,
        "vat_rate": 0.0,
        "vat_amount": 0.0,
        "total_amount": 5000.0,
    }
    assert validator.validate("AE_UAE_VAT", standard).valid is True
    assert validator.validate("AE_UAE_VAT", zero_rated).valid is True


def test_uae_vat_invalid_invoice_reports_exact_field_errors() -> None:
    invalid_payload = {
        "invoice_number": "UAE-INV-2026-78",
        "issue_date": "2026-03-15",
        "seller_trn": "999",
        "supply_type": "standard",
        "subtotal": 20000.0,
        "vat_rate": 0.15,
        "vat_amount": 3000.0,
        "total_amount": 23000.0,
    }
    res = FiscalTaxValidator().validate("AE_UAE_VAT", invalid_payload)
    assert res.valid is False
    error_fields = {err["field"] for err in res.field_errors}
    assert {"seller_trn", "vat_rate", "buyer_name"}.issubset(error_fields)


def test_unsupported_jurisdiction_reports_error() -> None:
    res = FiscalTaxValidator().validate("XX_UNKNOWN", {})
    assert res.valid is False
    assert res.field_errors[0]["code"] == "UNSUPPORTED_JURISDICTION"
