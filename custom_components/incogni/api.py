"""Incogni API client."""
from __future__ import annotations

import logging
import time
from typing import Any

import aiohttp

from .const import (
    API_BASE_URL,
    API_BROKERS_PATH,
    API_LOGIN_PATH,
    API_STATS_PATH,
    TOKEN_REFRESH_MARGIN,
)

_LOGGER = logging.getLogger(__name__)

# Broker severity mapping based on Incogni broker categories.
# Categories returned by the API are mapped to three risk levels:
#   high   – brokers that aggregate or expose particularly sensitive data
#   medium – brokers likely to include personal information
#   low    – brokers focused on marketing or other less-sensitive uses
# These category strings correspond to the `category` field in each broker
# record returned by the /api/removal-requests endpoint.
SEVERITY_MAP = {
    "data_aggregators": "high",
    "financial_information": "high",
    "court_and_public_records": "high",
    "real_estate_data": "medium",
    "people_search_sites": "medium",
    "recruitment": "medium",
    "marketing": "low",
    "other": "low",
}


class IncogniAuthError(Exception):
    """Authentication error."""


class IncogniConnectionError(Exception):
    """Connection error."""


class IncogniApiError(Exception):
    """General API error."""


class IncogniApiClient:
    """Client to interact with the Incogni web API."""

    def __init__(
        self,
        email: str,
        password: str,
        session: aiohttp.ClientSession,
    ) -> None:
        """Initialise the API client."""
        self._email = email
        self._password = password
        self._session = session
        self._access_token: str | None = None
        self._token_expiry: float = 0.0
        self._headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        }

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    async def authenticate(self) -> None:
        """Log in and obtain an access token."""
        url = f"{API_BASE_URL}{API_LOGIN_PATH}"
        payload = {"email": self._email, "password": self._password}
        try:
            async with self._session.post(
                url, json=payload, headers=self._headers
            ) as response:
                if response.status == 401:
                    raise IncogniAuthError("Invalid credentials")
                if response.status == 422:
                    raise IncogniAuthError("Invalid request format")
                if response.status not in (200, 201):
                    text = await response.text()
                    raise IncogniApiError(
                        f"Login failed with status {response.status}: {text}"
                    )
                data: dict[str, Any] = await response.json()
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(
                f"Cannot connect to Incogni: {err}"
            ) from err

        # Extract access token - try common response shapes
        token = (
            data.get("access_token")
            or data.get("token")
            or data.get("accessToken")
            or (data.get("data") or {}).get("access_token")
            or (data.get("data") or {}).get("token")
        )
        if not token:
            raise IncogniAuthError(
                "Login succeeded but no access token found in response"
            )

        self._access_token = token
        # Some APIs return expires_in (seconds), fall back to 3600
        expires_in = (
            data.get("expires_in")
            or data.get("expiresIn")
            or (data.get("data") or {}).get("expires_in")
            or 3600
        )
        self._token_expiry = time.monotonic() + int(expires_in)
        _LOGGER.debug("Incogni: authenticated successfully")

    async def _ensure_token(self) -> None:
        """Re-authenticate if the token is missing or about to expire."""
        if (
            self._access_token is None
            or time.monotonic() >= self._token_expiry - TOKEN_REFRESH_MARGIN
        ):
            await self.authenticate()

    def _auth_headers(self) -> dict[str, str]:
        """Return headers with the Bearer token."""
        return {**self._headers, "Authorization": f"Bearer {self._access_token}"}

    # ------------------------------------------------------------------
    # API calls
    # ------------------------------------------------------------------

    async def get_stats(self) -> dict[str, Any]:
        """Fetch dashboard statistics."""
        await self._ensure_token()
        url = f"{API_BASE_URL}{API_STATS_PATH}"
        try:
            async with self._session.get(url, headers=self._auth_headers()) as resp:
                if resp.status == 401:
                    # Token may have expired; force re-auth once
                    await self.authenticate()
                    async with self._session.get(
                        url, headers=self._auth_headers()
                    ) as resp2:
                        resp2.raise_for_status()
                        return await resp2.json()
                resp.raise_for_status()
                return await resp.json()
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(f"Cannot connect to Incogni: {err}") from err
        except aiohttp.ClientResponseError as err:
            raise IncogniApiError(f"Unexpected response: {err}") from err

    async def get_brokers(self, page: int = 1, per_page: int = 500) -> dict[str, Any]:
        """Fetch broker overview."""
        await self._ensure_token()
        url = f"{API_BASE_URL}{API_BROKERS_PATH}"
        params = {"page": page, "per_page": per_page}
        try:
            async with self._session.get(
                url, headers=self._auth_headers(), params=params
            ) as resp:
                if resp.status == 401:
                    await self.authenticate()
                    async with self._session.get(
                        url, headers=self._auth_headers(), params=params
                    ) as resp2:
                        resp2.raise_for_status()
                        return await resp2.json()
                resp.raise_for_status()
                return await resp.json()
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(f"Cannot connect to Incogni: {err}") from err
        except aiohttp.ClientResponseError as err:
            raise IncogniApiError(f"Unexpected response: {err}") from err

    # ------------------------------------------------------------------
    # Parsed helpers
    # ------------------------------------------------------------------

    @staticmethod
    def parse_stats(raw: dict[str, Any]) -> dict[str, int]:
        """Parse stats response into a flat dict with known keys."""
        # Try several possible response shapes
        data = raw.get("data") or raw

        def _get(keys: list[str], default: int = 0) -> int:
            for k in keys:
                v = data.get(k)
                if v is not None:
                    return int(v)
            return default

        return {
            "completed": _get(
                ["completed", "completed_count", "completedCount"]
            ),
            "in_progress": _get(
                ["in_progress", "in_progress_count", "inProgressCount", "inprogress"]
            ),
            "total_sent": _get(
                ["total_sent", "total", "total_count", "totalCount", "totalSent"]
            ),
            "scheduled": _get(
                ["scheduled", "scheduled_count", "scheduledCount"]
            ),
        }

    @staticmethod
    def parse_brokers(raw: dict[str, Any]) -> list[dict[str, Any]]:
        """Parse broker list from the API response."""
        # Various possible response shapes
        items: list[Any] = (
            raw.get("data")
            or raw.get("removal_requests")
            or raw.get("brokers")
            or raw.get("items")
            or []
        )
        if not isinstance(items, list):
            items = []

        result: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            broker_info = item.get("broker") or item
            category = (
                broker_info.get("category")
                or item.get("category")
                or "other"
            )
            severity = SEVERITY_MAP.get(category, "low")
            result.append(
                {
                    "id": item.get("id") or broker_info.get("id"),
                    "name": (
                        broker_info.get("name")
                        or item.get("broker_name")
                        or item.get("name")
                        or "Unknown"
                    ),
                    "status": (
                        item.get("status")
                        or item.get("state")
                        or "unknown"
                    ),
                    "category": category,
                    "severity": severity,
                    "last_updated": item.get("updated_at") or item.get("updatedAt"),
                }
            )
        return result
