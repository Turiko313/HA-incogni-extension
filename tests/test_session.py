"""Regression tests for concurrent refresh using only synthetic credentials."""

import asyncio
import time
from unittest.mock import Mock

import pytest

from custom_components.incogni.api import IncogniApiClient


async def test_concurrent_refresh_is_serialized(monkeypatch: pytest.MonkeyPatch) -> None:
    client = IncogniApiClient("user@example.invalid", "fake", Mock())
    calls = 0

    async def refresh() -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        client._is_authenticated = True
        client._access_token = "temporary"
        client._token_expiry = time.monotonic() + 7200

    monkeypatch.setattr(client, "_authenticate_unlocked", refresh)
    tasks = [client._ensure_authenticated() for _ in range(20)]
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=5)
    assert calls == 1
    client._token_expiry = time.monotonic() - 1
    await client._ensure_authenticated()
    assert calls == 2


def test_invalidation_clears_session_state() -> None:
    client = IncogniApiClient("user@example.invalid", "fake", Mock())
    client._is_authenticated = True
    client._access_token = "temporary"
    client._token_expiry = time.monotonic() + 7200
    assert client._token_is_valid()
    client._invalidate_auth()
    assert client._access_token is None
    assert not client._token_is_valid()
    assert client._token_expiry == 0
