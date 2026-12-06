"""ZATCA Phase 2 binary TLV (Tag-Length-Value) Base64 QR encoder, decoder, and validator."""

from __future__ import annotations

import base64
import binascii
import re
from datetime import datetime
from typing import Any

_SA_VAT_RE = re.compile(r"^3\d{13}3$")
_TOLERANCE = 0.05
_REQUIRED_PHASE2_TAGS: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7, 8)
_MIN_CRYPTO_TAG_LENGTHS: dict[int, tuple[str, int]] = {
    6: ("XML invoice hash", 32),
    7: ("ECDSA signature", 32),
    8: ("ECDSA public key", 32),
}


def _add_qr_error(errors: list[dict[str, str]], code: str, message: str) -> None:
    errors.append({"field": "qr_tlv_base64", "code": code, "message": message})


def encode_zatca_tlv(tags: dict[int, bytes | str]) -> str:
    """Encode ZATCA TLV tags (1..9) into a Base64-encoded binary QR payload."""
    chunks: list[bytes] = []
    for tag in sorted(tags):
        if not 1 <= tag <= 255:
            raise ValueError(f"TLV tag {tag} must be between 1 and 255.")
        raw_val = tags[tag]
        val_bytes = raw_val.encode("utf-8") if isinstance(raw_val, str) else raw_val
        if len(val_bytes) > 255:
            raise ValueError(f"TLV tag {tag} exceeds 255-byte single-byte length limit.")
        chunks.append(bytes((tag, len(val_bytes))) + val_bytes)
    return base64.b64encode(b"".join(chunks)).decode("ascii")


def decode_zatca_tlv(qr_tlv_base64: str) -> dict[int, bytes]:
    """Decode a Base64-encoded ZATCA Phase 2 TLV QR payload into {tag: value_bytes}."""
    if not isinstance(qr_tlv_base64, str) or not qr_tlv_base64.strip():
        raise ValueError("qr_tlv_base64 must be a non-empty Base64 string.")
    try:
        raw = base64.b64decode(qr_tlv_base64.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("qr_tlv_base64 is not valid Base64.") from exc
    if not raw:
        raise ValueError("qr_tlv_base64 decoded to an empty byte sequence.")

    tags: dict[int, bytes] = {}
    offset = 0
    total_len = len(raw)
    while offset < total_len:
        if offset + 2 > total_len:
            raise ValueError(f"Truncated ZATCA TLV frame header at byte offset {offset}.")
        tag, length = raw[offset], raw[offset + 1]
        if tag == 0:
            raise ValueError(f"Invalid ZATCA TLV tag 0 at byte offset {offset}.")
        end = offset + 2 + length
        if end > total_len:
            raise ValueError(
                f"Truncated ZATCA TLV frame for tag {tag}: "
                f"declared {length} bytes, only {total_len - offset - 2} available."
            )
        if tag in tags:
            raise ValueError(f"Duplicate ZATCA TLV tag {tag}.")
        tags[tag] = raw[offset + 2 : end]
        offset = end
    return tags


def _decode_utf8_tag(tags: dict[int, bytes], tag: int) -> str | None:
    try:
        text = tags[tag].decode("utf-8").strip()
    except UnicodeDecodeError:
        return None
    return text if text else None


def validate_zatca_qr_tlv(payload: dict[str, Any], errors: list[dict[str, str]]) -> None:
    """Decode and validate ZATCA Phase 2 QR TLV Tags 1-8 against invoice payload fields."""
    raw_qr = payload.get("qr_tlv_base64")
    if not isinstance(raw_qr, str) or not raw_qr.strip():
        _add_qr_error(errors, "MISSING_QR_TLV", "qr_tlv_base64 is required.")
        return
    try:
        tags = decode_zatca_tlv(raw_qr)
    except ValueError as exc:
        _add_qr_error(errors, "INVALID_QR_TLV", str(exc))
        return

    missing = [tag for tag in _REQUIRED_PHASE2_TAGS if tag not in tags]
    if missing:
        joined = ", ".join(str(t) for t in missing)
        _add_qr_error(
            errors,
            "MISSING_QR_TLV_TAGS",
            f"ZATCA Phase 2 QR TLV is missing required tag(s): {joined}.",
        )
        return

    _validate_text_and_numeric_tags(tags, payload, errors)
    _validate_crypto_tags(tags, errors)


def _validate_text_and_numeric_tags(
    tags: dict[int, bytes],
    payload: dict[str, Any],
    errors: list[dict[str, str]],
) -> None:
    if _decode_utf8_tag(tags, 1) is None:
        _add_qr_error(
            errors,
            "INVALID_QR_SELLER_NAME",
            "ZATCA TLV Tag 1 (Seller Name) must be a non-empty UTF-8 string.",
        )

    qr_vat = _decode_utf8_tag(tags, 2)
    if qr_vat is None or not _SA_VAT_RE.match(qr_vat):
        _add_qr_error(
            errors,
            "INVALID_QR_VAT_NUMBER",
            "ZATCA TLV Tag 2 must be a 15-digit Saudi VAT number.",
        )
    elif (
        isinstance(payload.get("seller_vat_number"), str)
        and qr_vat != payload["seller_vat_number"]
    ):
        _add_qr_error(
            errors,
            "QR_VAT_MISMATCH",
            "ZATCA TLV Tag 2 VAT number does not match seller_vat_number.",
        )

    qr_ts = _decode_utf8_tag(tags, 3)
    if qr_ts is None or not _is_iso_datetime(qr_ts):
        _add_qr_error(
            errors,
            "INVALID_QR_TIMESTAMP",
            "ZATCA TLV Tag 3 must be a valid ISO-8601 timestamp.",
        )

    _check_amount_tag(
        tags=tags,
        tag=4,
        payload_val=payload.get("total_amount"),
        code="QR_TOTAL_MISMATCH",
        label="Invoice Total (Tag 4)",
        errors=errors,
    )
    _check_amount_tag(
        tags=tags,
        tag=5,
        payload_val=payload.get("vat_amount"),
        code="QR_VAT_TOTAL_MISMATCH",
        label="VAT Total (Tag 5)",
        errors=errors,
    )


def _check_amount_tag(
    *,
    tags: dict[int, bytes],
    tag: int,
    payload_val: Any,
    code: str,
    label: str,
    errors: list[dict[str, str]],
) -> None:
    raw = _decode_utf8_tag(tags, tag)
    try:
        parsed = float(raw) if raw is not None else None
    except ValueError:
        parsed = None
    if parsed is None:
        _add_qr_error(errors, code, f"ZATCA TLV {label} must be a valid decimal amount.")
        return
    if (
        isinstance(payload_val, (int, float))
        and not isinstance(payload_val, bool)
        and abs(parsed - float(payload_val)) > _TOLERANCE
    ):
        _add_qr_error(
            errors,
            code,
            f"ZATCA TLV {label} ({parsed:.2f}) != payload ({float(payload_val):.2f}).",
        )


def _validate_crypto_tags(tags: dict[int, bytes], errors: list[dict[str, str]]) -> None:
    for tag, (label, min_len) in _MIN_CRYPTO_TAG_LENGTHS.items():
        if len(tags[tag]) < min_len:
            _add_qr_error(
                errors,
                f"INVALID_QR_TAG_{tag}",
                f"ZATCA Phase 2 TLV Tag {tag} ({label}) must be at least {min_len} bytes.",
            )


def _is_iso_datetime(raw: str) -> bool:
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True
