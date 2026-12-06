"""Tests for Business Central OData v4 async client retries, sandbox, and config."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365ODataError, D365ValidationError
from dynamics365_mcp_server.odata.client import BusinessCentralClient


def _live_settings(max_retries: int = 2) -> Settings:
    return Settings(
        mode="live",
        tenant_id="00000000-0000-0000-0000-000000000001",
        client_id="11111111-1111-1111-1111-111111111111",
        client_secret=SecretStr("secret"),
        company_id="22222222-2222-2222-2222-222222222222",
        max_retries=max_retries,
    )


def test_live_mode_requires_entra_and_company_env_vars() -> None:
    with pytest.raises(ValidationError):
        Settings(mode="live")


def test_company_api_url_construction() -> None:
    url = _live_settings().build_company_api_url()
    assert url == (
        "https://api.businesscentral.dynamics.com/v2.0/"
        "00000000-0000-0000-0000-000000000001/Production/api/v2.0/"
        "companies(22222222-2222-2222-2222-222222222222)"
    )


async def test_odata_client_retries_on_429_and_503_then_succeeds() -> None:
    delays: list[float] = []
    odata_attempts = 0

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal odata_attempts
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "bc-token", "expires_in": 3600})
        odata_attempts += 1
        if odata_attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "1.5"})
        if odata_attempts == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"value": [{"entryNo": 5001, "amount": 900.0}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = _live_settings(max_retries=3)
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(
            settings,
            oauth_provider=oauth,
            http_client=http_client,
            sleep_fn=fake_sleep,
            backoff_base_seconds=0.5,
        )
        rows = await bc.get_customer_ledger(open_only=True)

    assert len(rows) == 1
    assert rows[0]["entryNo"] == 5001
    assert delays == [1.5, 1.0]


async def test_odata_client_refreshes_token_on_401() -> None:
    token_calls = 0
    odata_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls, odata_calls
        if "oauth2/v2.0/token" in str(request.url):
            token_calls += 1
            return httpx.Response(
                200, json={"access_token": f"tok-{token_calls}", "expires_in": 3600}
            )
        odata_calls += 1
        if odata_calls == 1:
            return httpx.Response(401)
        return httpx.Response(200, json={"value": [{"number": "10100"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = _live_settings(max_retries=1)
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(settings, oauth_provider=oauth, http_client=http_client)
        rows = await bc.get_gl_trial_balance()

    assert token_calls == 2
    assert rows == [{"number": "10100"}]


async def test_odata_client_raises_after_exhausted_503_retries() -> None:
    async def fake_sleep(_: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "bc-token", "expires_in": 3600})
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = _live_settings(max_retries=2)
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(
            settings,
            oauth_provider=oauth,
            http_client=http_client,
            sleep_fn=fake_sleep,
        )
        with pytest.raises(D365ODataError) as exc_info:
            await bc.get_purchase_orders()
        assert exc_info.value.status_code == 503


async def test_sandbox_rejects_unbalanced_and_empty_draft_journal() -> None:
    client = BusinessCentralClient(Settings(mode="sandbox"))
    with pytest.raises(D365ValidationError) as exc_info:
        await client.create_draft_journal(
            journal_batch="GENERAL",
            posting_date="2026-03-15",
            lines=[{"accountNumber": "10100", "amount": 500.0}],
        )
    assert exc_info.value.field_errors[0]["field"] == "lines"

    with pytest.raises(D365ValidationError):
        await client.create_draft_journal(
            journal_batch="GENERAL", posting_date="2026-03-15", lines=[]
        )
