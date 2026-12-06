"""Structured fiscal invoice validator for FBR IRIS, ZATCA Phase 2, and UAE 5% VAT."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from dynamics365_mcp_server.exceptions import D365ValidationError
from dynamics365_mcp_server.validators._rules import (
    add_error,
    validate_fbr_iris,
    validate_uae_vat,
    validate_zatca_p2,
)

SupportedJurisdiction = Literal["PK_FBR_IRIS", "SA_ZATCA_P2", "AE_UAE_VAT"]


@dataclass(frozen=True, slots=True)
class TaxValidationResult:
    """Structured validation outcome with exact field-level error diagnostics."""

    valid: bool
    jurisdiction: str
    field_errors: list[dict[str, str]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize validation result into a JSON-compatible dictionary."""
        return {
            "valid": self.valid,
            "jurisdiction": self.jurisdiction,
            "field_errors": self.field_errors,
            "summary": self.summary,
        }


class FiscalTaxValidator:
    """Deterministic fiscal compliance validator for MENA and Pakistan Business Central tax."""

    def validate(
        self,
        jurisdiction: str,
        payload: dict[str, Any],
        *,
        raise_on_error: bool = False,
    ) -> TaxValidationResult:
        """Validate an invoice payload for the given fiscal jurisdiction."""
        errors: list[dict[str, str]] = []
        if jurisdiction == "PK_FBR_IRIS":
            validate_fbr_iris(payload, errors)
        elif jurisdiction == "SA_ZATCA_P2":
            validate_zatca_p2(payload, errors)
        elif jurisdiction == "AE_UAE_VAT":
            validate_uae_vat(payload, errors)
        else:
            add_error(
                errors,
                "jurisdiction",
                "UNSUPPORTED_JURISDICTION",
                (
                    f"Unsupported jurisdiction '{jurisdiction}'. "
                    "Expected one of: PK_FBR_IRIS, SA_ZATCA_P2, AE_UAE_VAT."
                ),
            )

        result = TaxValidationResult(
            valid=len(errors) == 0,
            jurisdiction=jurisdiction,
            field_errors=errors,
            summary={
                "error_count": len(errors),
                "invoice_number": payload.get("invoice_number") or payload.get("invoice_uuid"),
            },
        )
        if raise_on_error and not result.valid:
            raise D365ValidationError(
                f"Fiscal tax validation failed for {jurisdiction} with {len(errors)} error(s).",
                field_errors=errors,
                details={"jurisdiction": jurisdiction},
            )
        return result
