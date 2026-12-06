"""Async Microsoft Entra ID OAuth 2.0 client-credentials token provider."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365AuthError

BUSINESS_CENTRAL_SCOPE = "https://api.businesscentral.dynamics.com/.default"
TOKEN_EXPIRY_BUFFER_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class TokenCacheEntry:
    """Cached OAuth 2.0 bearer token with monotonic expiration timestamp."""

    access_token: str
    expires_at_monotonic: float


class EntraOAuthProvider:
    """Thread-safe async OAuth 2.0 client-credentials provider with expiry buffering."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
        expiry_buffer_seconds: float = TOKEN_EXPIRY_BUFFER_SECONDS,
    ) -> None:
        self._settings = settings
        self._http_client = http_client
        self._owns_http_client = http_client is None
        self._clock = clock
        self._expiry_buffer_seconds = expiry_buffer_seconds
        self._lock = asyncio.Lock()
        self._cached: TokenCacheEntry | None = None

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=self._settings.http_timeout_seconds)
        return self._http_client

    async def aclose(self) -> None:
        """Close the internally managed HTTP client if owned by this provider."""
        if self._owns_http_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None

    @property
    def token_endpoint(self) -> str:
        """Return the Microsoft Entra ID v2.0 OAuth token URL for the configured tenant."""
        if not self._settings.tenant_id:
            raise D365AuthError("Missing D365_TENANT_ID for Entra ID OAuth token endpoint.")
        return (
            f"https://login.microsoftonline.com/{self._settings.tenant_id}/oauth2/v2.0/token"
        )

    def _is_cached_valid(self) -> bool:
        if self._cached is None:
            return False
        return self._clock() < (self._cached.expires_at_monotonic - self._expiry_buffer_seconds)

    async def get_access_token(self, *, force_refresh: bool = False) -> str:
        """Return a valid bearer token, refreshing if missing, expired, or within buffer."""
        if not force_refresh and self._is_cached_valid():
            assert self._cached is not None
            return self._cached.access_token

        async with self._lock:
            if not force_refresh and self._is_cached_valid():
                assert self._cached is not None
                return self._cached.access_token
            entry = await self._fetch_token()
            self._cached = entry
            return entry.access_token

    async def _fetch_token(self) -> TokenCacheEntry:
        if (
            not self._settings.tenant_id
            or not self._settings.client_id
            or self._settings.client_secret is None
        ):
            raise D365AuthError(
                "Entra ID credentials (D365_TENANT_ID, D365_CLIENT_ID, D365_CLIENT_SECRET) "
                "are required to acquire an OAuth token."
            )

        payload = {
            "grant_type": "client_credentials",
            "client_id": self._settings.client_id,
            "client_secret": self._settings.client_secret.get_secret_value(),
            "scope": BUSINESS_CENTRAL_SCOPE,
        }

        client = self._get_http_client()
        response = await self._post_token_request(client, payload)

        return self._parse_token_response(response)

    async def _post_token_request(
        self,
        client: httpx.AsyncClient,
        payload: dict[str, str],
    ) -> httpx.Response:
        try:
            response = await client.post(self.token_endpoint, data=payload)
        except httpx.HTTPError as exc:
            raise D365AuthError(f"Entra ID token request failed: {exc}") from exc

        if response.status_code >= 400:
            raise D365AuthError(
                f"Entra ID token endpoint returned HTTP {response.status_code}.",
                details={"status_code": response.status_code},
            )
        return response

    def _parse_token_response(self, response: httpx.Response) -> TokenCacheEntry:
        try:
            body = response.json()
        except ValueError as exc:
            raise D365AuthError("Entra ID token response was not valid JSON.") from exc

        if not isinstance(body, dict):
            raise D365AuthError("Entra ID token response JSON must be an object.")

        access_token = body.get("access_token")
        expires_in_raw = body.get("expires_in", 3600)
        if not isinstance(access_token, str) or not access_token:
            raise D365AuthError("Entra ID token response omitted 'access_token'.")
        if not isinstance(expires_in_raw, (int, float)) or expires_in_raw <= 0:
            raise D365AuthError("Entra ID token response contained invalid 'expires_in'.")

        expires_at = self._clock() + float(expires_in_raw)
        return TokenCacheEntry(access_token=access_token, expires_at_monotonic=expires_at)
