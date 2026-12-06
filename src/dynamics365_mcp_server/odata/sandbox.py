"""Deterministic synthetic Business Central dataset for zero-credential sandbox execution."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from dynamics365_mcp_server.exceptions import D365ValidationError


class SandboxDataset:
    """In-memory Business Central ledger, trial balance, purchase order, and draft journal store."""

    def __init__(self) -> None:
        self._customer_ledger: list[dict[str, Any]] = [
            {
                "entryNo": 10401,
                "customerNo": "CUST-PK-001",
                "customerName": "Crescent Industrial Textiles Ltd",
                "documentType": "Invoice",
                "documentNo": "INV-2026-0412",
                "postingDate": "2026-03-01",
                "dueDate": "2026-03-31",
                "currencyCode": "PKR",
                "amount": 1850000.00,
                "remainingAmount": 1850000.00,
                "open": True,
                "contactEmail": "ap@crescent-textiles.example",
                "contactPhone": "+92 300 5550142",
                "bankIban": "PK36SCBL0000001123456702",
                "taxIdentityNote": "Controller CNIC 35202-1234567-1",
            },
            {
                "entryNo": 10402,
                "customerNo": "CUST-AE-002",
                "customerName": "Al Noor Logistics LLC",
                "documentType": "Invoice",
                "documentNo": "INV-2026-0418",
                "postingDate": "2026-03-04",
                "dueDate": "2026-04-03",
                "currencyCode": "AED",
                "amount": 42000.00,
                "remainingAmount": 0.00,
                "open": False,
                "contactEmail": "finance@alnoor-logistics.example",
                "contactPhone": "+971-50-555-0198",
                "bankIban": "AE070331234567890123456",
                "taxIdentityNote": "UAE TRN 100234567890123",
            },
            {
                "entryNo": 10403,
                "customerNo": "CUST-SA-003",
                "customerName": "Riyadh Precision Manufacturing Co",
                "documentType": "Invoice",
                "documentNo": "INV-2026-0425",
                "postingDate": "2026-03-10",
                "dueDate": "2026-04-09",
                "currencyCode": "SAR",
                "amount": 115000.00,
                "remainingAmount": 57500.00,
                "open": True,
                "contactEmail": "treasury@riyadh-precision.example",
                "contactPhone": "+966 55 555 0133",
                "bankIban": "SA0380000000608010167519",
                "taxIdentityNote": "US affiliate tax ref 123-45-6789",
            },
        ]
        self._trial_balance: list[dict[str, Any]] = [
            {
                "accountNumber": "10100",
                "accountName": "Operating Bank - Main",
                "accountType": "Posting",
                "period": "2026-03",
                "netChange": 425000.00,
                "balanceAtDate": 3180000.00,
                "totalDebit": 910000.00,
                "totalCredit": 485000.00,
            },
            {
                "accountNumber": "13100",
                "accountName": "Accounts Receivable - Domestic",
                "accountType": "Posting",
                "period": "2026-03",
                "netChange": 1850000.00,
                "balanceAtDate": 2410000.00,
                "totalDebit": 2100000.00,
                "totalCredit": 250000.00,
            },
            {
                "accountNumber": "21100",
                "accountName": "Accounts Payable - Trade",
                "accountType": "Posting",
                "period": "2026-03",
                "netChange": -320000.00,
                "balanceAtDate": -980000.00,
                "totalDebit": 140000.00,
                "totalCredit": 460000.00,
            },
            {
                "accountNumber": "23100",
                "accountName": "Output VAT / Sales Tax Payable",
                "accountType": "Posting",
                "period": "2026-03",
                "netChange": -192500.00,
                "balanceAtDate": -512500.00,
                "totalDebit": 25000.00,
                "totalCredit": 217500.00,
            },
            {
                "accountNumber": "40100",
                "accountName": "Enterprise Consulting Revenue",
                "accountType": "Posting",
                "period": "2026-03",
                "netChange": -1762500.00,
                "balanceAtDate": -4097500.00,
                "totalDebit": 0.00,
                "totalCredit": 1762500.00,
            },
        ]
        self._purchase_orders: list[dict[str, Any]] = [
            {
                "number": "PO-2026-104",
                "vendorNumber": "VEND-PK-014",
                "vendorName": "Indus Cloud Infrastructure Pvt Ltd",
                "orderDate": "2026-03-02",
                "expectedReceiptDate": "2026-03-18",
                "status": "Open",
                "currencyCode": "PKR",
                "totalAmountExcludingTax": 650000.00,
                "totalAmountIncludingTax": 767000.00,
                "vendorEmail": "orders@indus-cloud.example",
            },
            {
                "number": "PO-2026-109",
                "vendorNumber": "VEND-AE-022",
                "vendorName": "Gulf ERP Hardware Trading LLC",
                "orderDate": "2026-03-06",
                "expectedReceiptDate": "2026-03-20",
                "status": "Released",
                "currencyCode": "AED",
                "totalAmountExcludingTax": 28000.00,
                "totalAmountIncludingTax": 29400.00,
                "vendorEmail": "dispatch@gulf-hardware.example",
            },
        ]
        self._draft_journals: list[dict[str, Any]] = []

    def get_customer_ledger(
        self, *, customer_no: str | None = None, open_only: bool = False, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Query customer ledger entries with optional customer and open-status filters."""
        rows = self._customer_ledger
        if customer_no:
            rows = [r for r in rows if r["customerNo"] == customer_no]
        if open_only:
            rows = [r for r in rows if r["open"] is True]
        return deepcopy(rows[:limit])

    def get_gl_trial_balance(
        self, *, period: str | None = None, account_prefix: str | None = None
    ) -> list[dict[str, Any]]:
        """Query general ledger trial balance rows with optional period and account prefix."""
        rows = self._trial_balance
        if period:
            rows = [r for r in rows if r["period"] == period]
        if account_prefix:
            rows = [r for r in rows if str(r["accountNumber"]).startswith(account_prefix)]
        return deepcopy(rows)

    def get_purchase_orders(
        self, *, status: str | None = None, vendor_no: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Query purchase orders filtered by document status or vendor number."""
        rows = self._purchase_orders
        if status:
            rows = [r for r in rows if str(r["status"]).lower() == status.lower()]
        if vendor_no:
            rows = [r for r in rows if r["vendorNumber"] == vendor_no]
        return deepcopy(rows[:limit])

    def create_draft_journal(
        self, *, journal_batch: str, posting_date: str, lines: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Validate and store a balanced unposted draft general journal batch."""
        if not lines:
            raise D365ValidationError(
                "Draft journal requires at least one journal line.",
                field_errors=[{"field": "lines", "message": "At least one line is required."}],
            )
        total_balance = sum(float(line.get("amount", 0.0)) for line in lines)
        if abs(total_balance) > 0.01:
            raise D365ValidationError(
                "Draft journal lines must balance to zero (debits equal credits).",
                field_errors=[
                    {
                        "field": "lines",
                        "message": f"Net journal balance is {total_balance:.2f}; expected 0.00.",
                    }
                ],
            )
        batch_id = f"DRAFT-GJ-{len(self._draft_journals) + 1:04d}"
        record: dict[str, Any] = {
            "journalId": batch_id,
            "journalBatchName": journal_batch,
            "postingDate": posting_date,
            "status": "Draft",
            "posted": False,
            "lineCount": len(lines),
            "lines": deepcopy(lines),
        }
        self._draft_journals.append(record)
        return deepcopy(record)
