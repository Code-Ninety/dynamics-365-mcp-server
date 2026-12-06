"""Async OData v4 HTTP transport with connection pooling, retries, and pagination."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365ODataError

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 503})


class ODataHttpTransport:
    """Pooled async HTTP transport for Business Central OData v4 requests."""

    def __init__(
        self,
        settings: Settings,
        *,
        oauth_provider: EntraOAuthProvider | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        backoff_base_seconds: float = 0.5,
    ) -> None:
        self._settings = settings
        self._oauth_provider = oauth_provider
        self._http_client = http_client
        self._owns_http_client = http_client is None
        self._sleep_fn = sleep_fn
        self._backoff_base_seconds = backoff_base_seconds

    def get_http_client(self) -> httpx.AsyncClient:
        """Return the shared async HTTP client, creating one lazily when needed."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=self._settings.http_timeout_seconds)
        return self._http_client

    async def aclose(self) -> None:
        """Close the internally managed HTTP client if owned by this transport."""
        if self._owns_http_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None

    async def get_paginated(
        self,
        url: str,
        *,
        entity_label: str,
        params: dict[str, str] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Follow @odata.nextLink across pages up to max_pages and optional item limit."""
        collected: list[dict[str, Any]] = []
        next_url: str | None = url
        next_params: dict[str, str] | None = params
        for _ in range(self._settings.max_pages):
            if next_url is None:
                break
            payload = await self.request_json(
                "GET", next_url, entity_label=entity_label, params=next_params
            )
            collected.extend(self.extract_odata_list(payload))
            if limit is not None and len(collected) >= limit:
                return collected[:limit]
            raw_next = payload.get("@odata.nextLink")
            if isinstance(raw_next, str) and raw_next:
                next_url = self._validate_next_link(raw_next)
                next_params = None
            else:
                next_url = None
        return collected[:limit] if limit is not None else collected

    def _validate_next_link(self, next_link: str) -> str:
        expected = urlparse(self._settings.odata_base_url)
        candidate = urlparse(next_link)
        if candidate.scheme != expected.scheme or candidate.netloc != expected.netloc:
            raise D365ODataError(
                "Refused @odata.nextLink pointing outside configured Business Central host.",
                details={"next_link_host": candidate.netloc},
            )
        return next_link

    async def request_json(
        self,
        method: str,
        url: str,
        *,
        entity_label: str,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute an authenticated OData request with retry and 401 token refresh."""
        if self._oauth_provider is None:
            raise D365ODataError("Live OData mode requires an EntraOAuthProvider.")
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
                    details={"entity": entity_label},
                )
            if response.status_code == 401 and attempt == 0:
                force_refresh = True
                continue
            if response.status_code >= 400:
                raise D365ODataError(
                    f"Business Central OData request failed with HTTP {response.status_code}.",
                    status_code=response.status_code,
                    details={"entity": entity_label, "body": response.text[:500]},
                )
            return self.parse_json_dict(response)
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
            client = self.get_http_client()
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
    def parse_json_dict(response: httpx.Response) -> dict[str, Any]:
        """Parse an HTTP response as a JSON object."""
        try:
            data = response.json()
        except ValueError as exc:
            raise D365ODataError("Business Central OData response was not valid JSON.") from exc
        if not isinstance(data, dict):
            raise D365ODataError("Business Central OData response JSON must be an object.")
        return data

    @staticmethod
    def extract_odata_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Extract the OData 'value' collection from a JSON response object."""
        rows = payload.get("value")
        if not isinstance(rows, list):
            raise D365ODataError("Business Central OData collection lacked a 'value' array.")
        return [row for row in rows if isinstance(row, dict)]
