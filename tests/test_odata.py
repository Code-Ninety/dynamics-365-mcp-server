"""Tests for Business Central OData v4 async client retries, sandbox, and config."""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider
from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import D365ODataError, D365ValidationError
from dynamics365_mcp_server.odata.client import BusinessCentralClient
from dynamics365_mcp_server.odata.query import escape_odata_string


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


def test_custom_al_api_url_and_odata_escaping() -> None:
    cfg = Settings(
        mode="live",
        tenant_id="00000000-0000-0000-0000-000000000001",
        client_id="11111111-1111-1111-1111-111111111111",
        client_secret=SecretStr("secret"),
        company_id="22222222-2222-2222-2222-222222222222",
        al_api_publisher="acme",
        al_api_group="finance",
        al_api_version="v1.0",
    )
    assert cfg.build_custom_api_url().endswith(
        "/api/acme/finance/v1.0/companies(22222222-2222-2222-2222-222222222222)"
    )
    assert escape_odata_string("O'Brien") == "O''Brien"
    for malicious in (
        "CUST' or '1' eq '1",
        "CUST\n$select=secret",
        "CUST;DROP",
        "CUST--comment",
    ):
        with pytest.raises(D365ValidationError):
            escape_odata_string(malicious)


async def test_live_customer_ledger_and_trial_balance_endpoints_and_filters() -> None:
    captured_requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "bc-token", "expires_in": 3600})
        captured_requests.append((request.url.path, request.url.query.decode("utf-8")))
        return httpx.Response(200, json={"value": [{"number": "10100"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = _live_settings()
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(settings, oauth_provider=oauth, http_client=http_client)
        await bc.get_customer_ledger(customer_no="O'Brien", open_only=True, limit=10)
        await bc.get_gl_trial_balance(period="2026-03", account_prefix="1")

    ledger_path, ledger_query = captured_requests[0]
    assert ledger_path.endswith(
        "/api/codeninety/governance/v1.0/"
        "companies(22222222-2222-2222-2222-222222222222)/customerLedgerEntries"
    )
    ledger_params = parse_qs(ledger_query)
    assert ledger_params["$filter"] == ["customerNumber eq 'O''Brien' and remainingAmount ne 0"]

    tb_path, tb_query = captured_requests[1]
    assert tb_path.endswith(
        "/api/v2.0/companies(22222222-2222-2222-2222-222222222222)/trialBalances"
    )
    tb_params = parse_qs(tb_query)
    assert tb_params["$filter"] == [
        "dateFilter ge 2026-03-01 and dateFilter le 2026-03-31 and startswith(number,'1')"
    ]


async def test_live_create_draft_journal_resolves_batch_and_posts_lines() -> None:
    calls: list[tuple[str, str, dict[str, object] | None]] = []
    batch_guid = "33333333-3333-3333-3333-333333333333"

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "bc-token", "expires_in": 3600})
        if request.method == "GET" and request.url.path.endswith("/journals"):
            calls.append(("GET", str(request.url), None))
            return httpx.Response(200, json={"value": [{"id": batch_guid, "code": "GENERAL"}]})
        if request.method == "POST" and f"/journals({batch_guid})/journalLines" in request.url.path:
            import json as _json

            body = _json.loads(request.content.decode("utf-8"))
            calls.append(("POST", request.url.path, body))
            return httpx.Response(201, json={"id": f"line-{len(calls)}", **body})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = _live_settings()
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(settings, oauth_provider=oauth, http_client=http_client)
        created = await bc.create_draft_journal(
            journal_batch="GENERAL",
            posting_date="2026-03-15",
            lines=[
                {"accountNumber": "10100", "amount": 500.0, "description": "Debit cash"},
                {"accountNumber": "40100", "amount": -500.0, "description": "Credit revenue"},
            ],
        )

    assert created["journalId"] == batch_guid
    assert created["lineCount"] == 2
    assert calls[0][0] == "GET"
    assert "code+eq+%27GENERAL%27" in calls[0][1] or "code%20eq%20%27GENERAL%27" in calls[0][1]
    assert calls[1][0] == "POST"
    assert calls[1][2] == {
        "accountType": "G/L Account",
        "accountNumber": "10100",
        "documentNumber": "DRAFT-0001",
        "postingDate": "2026-03-15",
        "amount": 500.0,
        "description": "Debit cash",
    }


async def test_odata_pagination_follows_next_link_and_respects_max_pages() -> None:
    page_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal page_calls
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "bc-token", "expires_in": 3600})
        page_calls += 1
        if page_calls == 1:
            return httpx.Response(
                200,
                json={
                    "value": [{"number": "10100"}],
                    "@odata.nextLink": "https://api.businesscentral.dynamics.com/v2.0/next?page=2",
                },
            )
        if page_calls == 2:
            return httpx.Response(
                200,
                json={
                    "value": [{"number": "13100"}],
                    "@odata.nextLink": "https://api.businesscentral.dynamics.com/v2.0/next?page=3",
                },
            )
        return httpx.Response(200, json={"value": [{"number": "21100"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = Settings(
            mode="live",
            tenant_id="00000000-0000-0000-0000-000000000001",
            client_id="11111111-1111-1111-1111-111111111111",
            client_secret=SecretStr("secret"),
            company_id="22222222-2222-2222-2222-222222222222",
            max_pages=2,
        )
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(settings, oauth_provider=oauth, http_client=http_client)
        rows = await bc.get_gl_trial_balance()

    assert page_calls == 2
    assert [row["number"] for row in rows] == ["10100", "13100"]


async def test_client_pools_internal_http_client_and_closes_on_aclose() -> None:
    settings = _live_settings()
    oauth = EntraOAuthProvider(settings)
    bc = BusinessCentralClient(settings, oauth_provider=oauth)
    client_first = bc._transport.get_http_client()
    client_second = bc._transport.get_http_client()
    assert client_first is client_second
    assert not client_first.is_closed
    await bc.aclose()
    assert client_first.is_closed
    await oauth.aclose()


async def test_odata_rejects_cross_host_next_link() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "bc-token", "expires_in": 3600})
        return httpx.Response(
            200,
            json={
                "value": [{"number": "10100"}],
                "@odata.nextLink": "https://evil.example/steal-token",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        settings = _live_settings()
        oauth = EntraOAuthProvider(settings, http_client=http_client)
        bc = BusinessCentralClient(settings, oauth_provider=oauth, http_client=http_client)
        with pytest.raises(D365ODataError, match="outside configured Business Central host"):
            await bc.get_gl_trial_balance()
