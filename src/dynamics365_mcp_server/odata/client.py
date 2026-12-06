"""Async Business Central OData v4 client with custom AL API and sandbox fallback."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365ODataError
from dynamics365_mcp_server.odata.query import (
    build_trial_balance_date_filter,
    escape_odata_string,
    validate_guid,
    validate_journal_lines,
)
from dynamics365_mcp_server.odata.sandbox import SandboxDataset
from dynamics365_mcp_server.odata.transport import ODataHttpTransport


class BusinessCentralClient:
    """Dual-mode Business Central client supporting sandbox simulation and OData v4 HTTP."""

    def __init__(
        self,
        settings: Settings,
        *,
        oauth_provider: EntraOAuthProvider | None = None,
        sandbox: SandboxDataset | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        backoff_base_seconds: float = 0.5,
    ) -> None:
        self._settings = settings
        self._sandbox = sandbox or SandboxDataset()
        self._transport = ODataHttpTransport(
            settings,
            oauth_provider=oauth_provider,
            http_client=http_client,
            sleep_fn=sleep_fn,
            backoff_base_seconds=backoff_base_seconds,
        )

    async def __aenter__(self) -> BusinessCentralClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the internally managed HTTP client if owned by this client."""
        await self._transport.aclose()

    async def get_customer_ledger(
        self, *, customer_no: str | None = None, open_only: bool = False, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Fetch customer ledger entries via sandbox or custom Business Central AL API."""
        if self._settings.mode == "sandbox":
            return self._sandbox.get_customer_ledger(
                customer_no=customer_no, open_only=open_only, limit=limit
            )
        filters: list[str] = []
        if customer_no:
            safe_customer = escape_odata_string(customer_no, field_name="customer_no")
            filters.append(f"customerNumber eq '{safe_customer}'")
        if open_only:
            filters.append("remainingAmount ne 0")
        params: dict[str, str] = {"$top": str(limit)}
        if filters:
            params["$filter"] = " and ".join(filters)
        url = f"{self._settings.build_custom_api_url()}/customerLedgerEntries"
        return await self._transport.get_paginated(
            url, entity_label="customerLedgerEntries", params=params, limit=limit
        )

    async def get_gl_trial_balance(
        self, *, period: str | None = None, account_prefix: str | None = None
    ) -> list[dict[str, Any]]:
        """Fetch general ledger trial balance rows from sandbox or BC API v2.0 trialBalances."""
        if self._settings.mode == "sandbox":
            return self._sandbox.get_gl_trial_balance(period=period, account_prefix=account_prefix)
        filters: list[str] = []
        if period:
            filters.append(build_trial_balance_date_filter(period))
        if account_prefix:
            safe_prefix = escape_odata_string(account_prefix, field_name="account_prefix")
            filters.append(f"startswith(number,'{safe_prefix}')")
        params: dict[str, str] = {}
        if filters:
            params["$filter"] = " and ".join(filters)
        url = f"{self._settings.build_company_api_url()}/trialBalances"
        return await self._transport.get_paginated(url, entity_label="trialBalances", params=params)

    async def get_purchase_orders(
        self, *, status: str | None = None, vendor_no: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Fetch purchase orders from sandbox or Business Central OData v4."""
        if self._settings.mode == "sandbox":
            return self._sandbox.get_purchase_orders(
                status=status, vendor_no=vendor_no, limit=limit
            )
        filters: list[str] = []
        if status:
            filters.append(f"status eq '{escape_odata_string(status, field_name='status')}'")
        if vendor_no:
            safe_vendor = escape_odata_string(vendor_no, field_name="vendor_no")
            filters.append(f"vendorNumber eq '{safe_vendor}'")
        params: dict[str, str] = {"$top": str(limit)}
        if filters:
            params["$filter"] = " and ".join(filters)
        url = f"{self._settings.build_company_api_url()}/purchaseOrders"
        return await self._transport.get_paginated(
            url, entity_label="purchaseOrders", params=params, limit=limit
        )

    async def create_draft_journal(
        self, *, journal_batch: str, posting_date: str, lines: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Create an unposted draft general journal batch (never auto-posted)."""
        if self._settings.mode == "sandbox":
            return self._sandbox.create_draft_journal(
                journal_batch=journal_batch, posting_date=posting_date, lines=lines
            )
        safe_batch = escape_odata_string(journal_batch, field_name="journal_batch")
        normalized_lines = validate_journal_lines(
            lines, posting_date=posting_date, journal_batch=journal_batch
        )
        base_url = self._settings.build_company_api_url()
        journals_payload = await self._transport.request_json(
            "GET",
            f"{base_url}/journals",
            entity_label="journals",
            params={"$filter": f"code eq '{safe_batch}'"},
        )
        batches = self._transport.extract_odata_list(journals_payload)
        if not batches:
            raise D365ODataError(
                f"Journal batch '{journal_batch}' was not found in Business Central.",
                status_code=404,
                details={"journal_batch": journal_batch},
            )
        journal_id = validate_guid(str(batches[0].get("id") or ""), field_name="journalId")
        lines_url = f"{base_url}/journals({journal_id})/journalLines"
        created_lines = [
            await self._transport.request_json(
                "POST", lines_url, entity_label="journalLines", json_body=line_body
            )
            for line_body in normalized_lines
        ]
        return {
            "journalId": journal_id,
            "journalBatchName": journal_batch,
            "postingDate": posting_date,
            "status": "Draft",
            "posted": False,
            "lineCount": len(created_lines),
            "lines": created_lines,
        }
