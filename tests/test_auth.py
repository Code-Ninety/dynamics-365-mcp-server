"""Tests for Entra ID OAuth 2.0 client-credentials token provider and caching."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365AuthError


def _live_settings() -> Settings:
    return Settings(
        mode="live",
        tenant_id="00000000-0000-0000-0000-000000000001",
        client_id="11111111-1111-1111-1111-111111111111",
        client_secret=SecretStr("test-secret"),
        company_id="22222222-2222-2222-2222-222222222222",
    )


async def test_oauth_caches_token_and_refreshes_inside_60s_buffer() -> None:
    now = [1000.0]
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path.endswith("/oauth2/v2.0/token")
        return httpx.Response(200, json={"access_token": f"tok-{calls}", "expires_in": 300})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = EntraOAuthProvider(
            _live_settings(),
            http_client=client,
            clock=lambda: now[0],
            expiry_buffer_seconds=60.0,
        )
        assert await provider.get_access_token() == "tok-1"
        now[0] = 1230.0
        assert await provider.get_access_token() == "tok-1"
        assert calls == 1

        now[0] = 1245.0
        assert await provider.get_access_token() == "tok-2"
        assert calls == 2


async def test_oauth_force_refresh_bypasses_valid_cache() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"access_token": f"tok-{calls}", "expires_in": 3600})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = EntraOAuthProvider(_live_settings(), http_client=client, clock=lambda: 100.0)
        assert await provider.get_access_token() == "tok-1"
        assert await provider.get_access_token(force_refresh=True) == "tok-2"
        assert calls == 2


async def test_oauth_raises_auth_error_on_http_failure() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_client"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = EntraOAuthProvider(_live_settings(), http_client=client)
        with pytest.raises(D365AuthError, match="HTTP 401"):
            await provider.get_access_token()


async def test_oauth_raises_on_malformed_token_payload() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"expires_in": 3600})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = EntraOAuthProvider(_live_settings(), http_client=client)
        with pytest.raises(D365AuthError, match="access_token"):
            await provider.get_access_token()


async def test_oauth_raises_when_sandbox_settings_lack_credentials() -> None:
    provider = EntraOAuthProvider(Settings(mode="sandbox"))
    with pytest.raises(D365AuthError):
        await provider.get_access_token()
