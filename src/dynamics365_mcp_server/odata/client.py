"""Async Business Central OData v4 client with exponential backoff and sandbox fallback."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365ODataError
from dynamics365_mcp_server.odata.sandbox import SandboxDataset

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 503})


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
        self._oauth_provider = oauth_provider
        self._sandbox = sandbox or SandboxDataset()
        self._http_client = http_client
        self._sleep_fn = sleep_fn
        self._backoff_base_seconds = backoff_base_seconds

    async def get_customer_ledger(
        self, *, customer_no: str | None = None, open_only: bool = False, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Fetch customer ledger entries from sandbox or Business Central OData v4."""
        if self._settings.mode == "sandbox":
            return self._sandbox.get_customer_ledger(
                customer_no=customer_no, open_only=open_only, limit=limit
            )
        filters: list[str] = []
        if customer_no:
            filters.append(f"customerNumber eq '{customer_no}'")
        if open_only:
            filters.append("remainingAmount ne 0")
        params: dict[str, str] = {"$top": str(limit)}
        if filters:
            params["$filter"] = " and ".join(filters)
        return self._extract_odata_list(
            await self._request("GET", "customerLedgerEntries", params=params)
        )

    async def get_gl_trial_balance(
        self, *, period: str | None = None, account_prefix: str | None = None
    ) -> list[dict[str, Any]]:
        """Fetch general ledger trial balance rows from sandbox or OData v4."""
        if self._settings.mode == "sandbox":
            return self._sandbox.get_gl_trial_balance(period=period, account_prefix=account_prefix)
        params: dict[str, str] = {}
        if account_prefix:
            params["$filter"] = f"startswith(number,'{account_prefix}')"
        return self._extract_odata_list(await self._request("GET", "trialBalance", params=params))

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
            filters.append(f"status eq '{status}'")
        if vendor_no:
            filters.append(f"vendorNumber eq '{vendor_no}'")
        params: dict[str, str] = {"$top": str(limit)}
        if filters:
            params["$filter"] = " and ".join(filters)
        return self._extract_odata_list(
            await self._request("GET", "purchaseOrders", params=params)
        )

    async def create_draft_journal(
        self, *, journal_batch: str, posting_date: str, lines: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Create an unposted draft general journal batch (never auto-posted)."""
        if self._settings.mode == "sandbox":
            return self._sandbox.create_draft_journal(
                journal_batch=journal_batch, posting_date=posting_date, lines=lines
            )
        body = {"code": journal_batch, "postingDate": posting_date, "journalLines": lines}
        return await self._request("POST", "journals", json_body=body)

    async def _request(
        self,
        method: str,
        entity_path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self._oauth_provider is None:
            raise D365ODataError("Live OData mode requires an EntraOAuthProvider.")

        url = f"{self._settings.build_company_api_url()}/{entity_path.lstrip('/')}"
        attempts = self._settings.max_retries + 1
        force_refresh = False

        for attempt in range(attempts):
            token = await self._oauth_provider.get_access_token(force_refresh=force_refresh)
            force_refresh = False
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            response = await self._send_once(
                method, url, headers=headers, params=params, json_body=json_body
            )

            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt < self._settings.max_retries:
                    await self._sleep_fn(self._compute_retry_delay(response, attempt))
                    continue
                raise D365ODataError(
                    f"Business Central OData returned HTTP {response.status_code} "
                    f"after {attempts} attempts.",
                    status_code=response.status_code,
                    details={"entity": entity_path},
                )
            if response.status_code == 401 and attempt == 0:
                force_refresh = True
                continue
            if response.status_code >= 400:
                raise D365ODataError(
                    f"Business Central OData request failed with HTTP {response.status_code}.",
                    status_code=response.status_code,
                    details={"entity": entity_path, "body": response.text[:500]},
                )
            return self._parse_json_dict(response)

        raise D365ODataError("Business Central OData request exhausted all retry attempts.")

    async def _send_once(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, str] | None,
        json_body: dict[str, Any] | None,
    ) -> httpx.Response:
        try:
            if self._http_client is not None:
                return await self._http_client.request(
                    method, url, headers=headers, params=params, json=json_body
                )
            async with httpx.AsyncClient(timeout=self._settings.http_timeout_seconds) as client:
                return await client.request(
                    method, url, headers=headers, params=params, json=json_body
                )
        except httpx.HTTPError as exc:
            raise D365ODataError(f"Business Central OData transport error: {exc}") from exc

    def _compute_retry_delay(self, response: httpx.Response, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            try:
                parsed = float(retry_after)
                if parsed >= 0:
                    return parsed
            except ValueError:
                pass
        return self._backoff_base_seconds * float(2**attempt)

    @staticmethod
    def _parse_json_dict(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError as exc:
            raise D365ODataError("Business Central OData response was not valid JSON.") from exc
        if not isinstance(data, dict):
            raise D365ODataError("Business Central OData response JSON must be an object.")
        return data

    @staticmethod
    def _extract_odata_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
        rows = payload.get("value")
        if not isinstance(rows, list):
            raise D365ODataError("Business Central OData collection lacked a 'value' array.")
        return [row for row in rows if isinstance(row, dict)]
