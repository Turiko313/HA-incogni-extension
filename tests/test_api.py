"""Tests for the Incogni API client."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest
from aiohttp import web
from yarl import URL

from custom_components.incogni import api
from custom_components.incogni.api import (
    IncogniApiClient,
    IncogniApiError,
    IncogniAuthError,
    IncogniTwoFactorRequired,
)


def _configure_urls(monkeypatch: pytest.MonkeyPatch, base_url: str) -> None:
    """Point the API client at the local test server."""
    monkeypatch.setattr(api, "API_BASE_URL", base_url)
    monkeypatch.setattr(api, "GRAPHQL_BASE_URL", f"{base_url}/graphql")


async def test_authenticate_establishes_web_session(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Authentication exchanges the login token for the web session."""
    calls: list[str] = []

    async def login(_: web.Request) -> web.Response:
        calls.append("login")
        return web.json_response({"data": {"token": "test-token", "expiresIn": 7200}})

    async def authenticated_user(request: web.Request) -> web.Response:
        calls.append("authenticated-user")
        assert await request.json() == {"token": "test-token"}
        response = web.json_response(
            {"data": {"email": "user@example.com", "emailVerifiedAt": "now"}}
        )
        response.set_cookie("incogni-session", "session-value")
        return response

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    app.router.add_post("/auth/api/authenticated-user", authenticated_user)
    test_client = await aiohttp_client(app, cookie_jar=aiohttp.CookieJar(unsafe=True))
    session = test_client.session
    base_url = str(test_client.make_url("")).rstrip("/")
    _configure_urls(monkeypatch, base_url)

    client = IncogniApiClient("user@example.com", "secret", session)
    await client.authenticate()

    assert calls == ["login", "authenticated-user"]
    assert client._access_token == "test-token"
    assert client._is_authenticated is True
    assert session.cookie_jar.filter_cookies(URL(base_url))[
        "incogni-session"
    ].value == ("session-value")


async def test_invalid_credentials_are_classified_as_auth_error(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An error object returned with HTTP 200 is still an auth failure."""

    async def login(_: web.Request) -> web.Response:
        return web.json_response(
            {"error": {"code": 401, "message": "Invalid credentials."}}
        )

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    test_client = await aiohttp_client(app)
    session = test_client.session
    _configure_urls(monkeypatch, str(test_client.make_url("")).rstrip("/"))

    client = IncogniApiClient("bad@example.com", "wrong", session)
    with pytest.raises(IncogniAuthError, match="Invalid credentials"):
        await client.authenticate()


async def test_two_factor_authentication_has_a_specific_error(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The config flow can explain that browser-based 2FA is required."""

    async def login(_: web.Request) -> web.Response:
        return web.json_response(
            {"data": {"token": "temporary-token", "nextStep": "2fa"}}
        )

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    test_client = await aiohttp_client(app)
    session = test_client.session
    _configure_urls(monkeypatch, str(test_client.make_url("")).rstrip("/"))

    client = IncogniApiClient("user@example.com", "secret", session)
    with pytest.raises(IncogniTwoFactorRequired):
        await client.authenticate()


async def test_dashboard_uses_one_overview_and_one_broker_query(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refresh derives all sensors without six extra count requests."""
    operations: list[str] = []

    async def login(_: web.Request) -> web.Response:
        return web.json_response({"data": {"token": "token"}})

    async def authenticated_user(_: web.Request) -> web.Response:
        return web.json_response({"data": {"emailVerifiedAt": "now"}})

    async def graphql(request: web.Request) -> web.Response:
        body = await request.json()
        operation = body["operationName"]
        operations.append(operation)
        assert request.headers["Authorization"] == "Bearer token"
        assert "messageCode" not in body["query"]

        if operation == "BrokerDetails":
            return web.json_response(
                {
                    "data": {
                        "brokerDetails": {
                            "overview": {
                                "all": {"total": 120},
                                "in_progress": {"total": 40},
                                "monitoring": {"total": 30},
                                "suppressed": {"total": 50},
                            }
                        }
                    }
                }
            )
        assert operation == "Brokers"
        return web.json_response(
            {
                "data": {
                    "brokers": {
                        "totalCount": 3,
                        "records": [
                            {
                                "id": "1",
                                "name": "High broker",
                                "severity": 8,
                                "type": "private",
                                "userStatuses": [{"status": "suppressed"}],
                            },
                            {
                                "id": "2",
                                "name": "Medium broker",
                                "severity": 5,
                                "type": "private",
                                "userStatuses": [{"status": "in_progress"}],
                            },
                            {
                                "id": "3",
                                "name": "Low broker",
                                "severity": 2,
                                "type": "public",
                                "userStatuses": [{"status": "monitoring"}],
                            },
                        ],
                    }
                }
            }
        )

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    app.router.add_post("/auth/api/authenticated-user", authenticated_user)
    app.router.add_post("/graphql", graphql)
    test_client = await aiohttp_client(app, cookie_jar=aiohttp.CookieJar(unsafe=True))
    session = test_client.session
    _configure_urls(monkeypatch, str(test_client.make_url("")).rstrip("/"))

    dashboard = await IncogniApiClient(
        "user@example.com", "secret", session
    ).get_dashboard_data()

    assert sorted(operations) == ["BrokerDetails", "Brokers"]
    assert dashboard["stats"] == {
        "completed": 50,
        "in_progress": 40,
        "total_sent": 120,
        "scheduled": 30,
        "brokers_high": 1,
        "brokers_medium": 1,
        "brokers_low": 1,
        "brokers_total": 3,
    }
    assert [broker["severity"] for broker in dashboard["brokers"]] == [
        "high",
        "medium",
        "low",
    ]


async def test_broker_pagination_accepts_short_pages_and_deduplicates(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Incogni's short, overlapping pages still produce every unique broker."""
    requested_pages: list[int] = []

    async def login(_: web.Request) -> web.Response:
        return web.json_response({"data": {"token": "token"}})

    async def authenticated_user(_: web.Request) -> web.Response:
        return web.json_response({"data": {"emailVerifiedAt": "now"}})

    async def graphql(request: web.Request) -> web.Response:
        body = await request.json()
        options = body["variables"]["fetchOptions"]
        assert options["pageSize"] == 30
        page = options["page"]
        requested_pages.append(page)
        page_ids = {
            1: ("1", "2"),
            2: ("2", "3"),
            3: ("4", "5"),
        }.get(page, ())
        return web.json_response(
            {
                "data": {
                    "brokers": {
                        "totalCount": 5,
                        "records": [
                            {
                                "id": broker_id,
                                "name": f"Broker {broker_id}",
                                "severity": 4,
                                "userStatuses": [{"status": "in_progress"}],
                            }
                            for broker_id in page_ids
                        ],
                    }
                }
            }
        )

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    app.router.add_post("/auth/api/authenticated-user", authenticated_user)
    app.router.add_post("/graphql", graphql)
    test_client = await aiohttp_client(app, cookie_jar=aiohttp.CookieJar(unsafe=True))
    _configure_urls(monkeypatch, str(test_client.make_url("")).rstrip("/"))

    brokers = await IncogniApiClient(
        "user@example.com", "secret", test_client.session
    )._get_brokers_graphql_all()

    assert requested_pages == [1, 2, 3]
    assert [broker["id"] for broker in brokers] == ["1", "2", "3", "4", "5"]


async def test_graphql_reauthenticates_once_after_unauthorized_response(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An expired GraphQL session triggers one transparent login retry."""
    login_count = 0
    graphql_count = 0

    async def login(_: web.Request) -> web.Response:
        nonlocal login_count
        login_count += 1
        return web.json_response({"data": {"token": f"token-{login_count}"}})

    async def authenticated_user(_: web.Request) -> web.Response:
        return web.json_response({"data": {"emailVerifiedAt": "now"}})

    async def graphql(_: web.Request) -> web.Response:
        nonlocal graphql_count
        graphql_count += 1
        if graphql_count == 1:
            return web.json_response(
                {
                    "errors": [
                        {
                            "message": "Unauthorized",
                            "code": "UNAUTHENTICATED",
                            "status": 401,
                        }
                    ],
                    "data": None,
                }
            )
        return web.json_response({"data": {"ok": True}})

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    app.router.add_post("/auth/api/authenticated-user", authenticated_user)
    app.router.add_post("/graphql", graphql)
    test_client = await aiohttp_client(app)
    session = test_client.session
    _configure_urls(monkeypatch, str(test_client.make_url("")).rstrip("/"))

    result = await IncogniApiClient(
        "user@example.com", "secret", session
    )._post_graphql("TestOperation", "query TestOperation { ok }")

    assert result == {"data": {"ok": True}}
    assert login_count == 2
    assert graphql_count == 2


async def test_partial_refresh_does_not_publish_false_zero_values(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A partial API outage fails the refresh so HA keeps the last good state."""

    async def login(_: web.Request) -> web.Response:
        return web.json_response({"data": {"token": "token"}})

    async def authenticated_user(_: web.Request) -> web.Response:
        return web.json_response({"data": {"emailVerifiedAt": "now"}})

    async def graphql(request: web.Request) -> web.Response:
        if (await request.json())["operationName"] == "BrokerDetails":
            return web.json_response(
                {
                    "data": {
                        "brokerDetails": {
                            "overview": {
                                "all": {"total": 120},
                                "in_progress": {"total": 40},
                                "monitoring": {"total": 30},
                                "suppressed": {"total": 50},
                            }
                        }
                    }
                }
            )
        return web.json_response({"error": "temporary"}, status=503)

    async def missing_rest(_: web.Request) -> web.Response:
        return web.json_response({}, status=404)

    app = web.Application()
    app.router.add_post("/auth/api/login", login)
    app.router.add_post("/auth/api/authenticated-user", authenticated_user)
    app.router.add_post("/graphql", graphql)
    app.router.add_get("/api/removal-requests/stats", missing_rest)
    app.router.add_get("/auth/api/removal-requests/stats", missing_rest)
    app.router.add_get("/api/removal-requests", missing_rest)
    app.router.add_get("/auth/api/removal-requests", missing_rest)
    test_client = await aiohttp_client(app)
    session = test_client.session
    _configure_urls(monkeypatch, str(test_client.make_url("")).rstrip("/"))

    with pytest.raises(IncogniApiError, match="Unable to fetch"):
        await IncogniApiClient(
            "user@example.com", "secret", session
        ).get_dashboard_data()


def test_legacy_parsers_are_defensive() -> None:
    """Legacy payloads remain supported and malformed values are harmless."""
    assert IncogniApiClient.parse_stats(
        {
            "data": {
                "completedCount": "12",
                "inProgressCount": "bad",
                "totalCount": 20,
                "scheduledCount": -1,
            }
        }
    ) == {
        "completed": 12,
        "in_progress": 0,
        "total_sent": 20,
        "scheduled": 0,
        "brokers_high": 0,
        "brokers_medium": 0,
        "brokers_low": 0,
        "brokers_total": 0,
    }

    brokers = IncogniApiClient.parse_brokers(
        {
            "data": [
                {
                    "id": "one",
                    "broker": {
                        "name": "Example",
                        "category": "data_aggregators",
                    },
                    "state": "SENT",
                },
                "not-an-object",
            ]
        }
    )
    assert brokers == [
        {
            "id": "one",
            "name": "Example",
            "status": "sent",
            "category": "data_aggregators",
            "severity": "high",
            "last_updated": None,
        }
    ]
