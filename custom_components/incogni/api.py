"""Incogni API client."""
from __future__ import annotations

import logging
import time
from typing import Any

import aiohttp

from .const import (
    API_BASE_URL,
    API_BROKERS_PATH_CANDIDATES,
    API_BROKERS_PATH,
    API_LOGIN_PATH,
    API_STATS_PATH_CANDIDATES,
    API_STATS_PATH,
    GRAPHQL_BASE_URL,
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
        self._is_authenticated = False
        self._last_auth_payload: dict[str, Any] = {}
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
        """Log in and establish an authenticated API session."""
        url = f"{API_BASE_URL}{API_LOGIN_PATH}"
        payload = {"email": self._email, "password": self._password}
        try:
            async with self._session.post(
                url, json=payload, headers=self._headers
            ) as response:
                if response.status not in (200, 201):
                    text = await response.text()
                    raise IncogniApiError(
                        f"Login failed with status {response.status}: {text[:500]}"
                    )
                try:
                    data: dict[str, Any] = await response.json()
                except aiohttp.ContentTypeError as err:
                    text = await response.text()
                    raise IncogniApiError(
                        f"Login response is not JSON: {text[:300]}"
                    ) from err
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(
                f"Cannot connect to Incogni: {err}"
            ) from err
        except aiohttp.ClientError as err:
            raise IncogniApiError(f"HTTP client error during login: {err}") from err

        error_obj = data.get("error") if isinstance(data, dict) else None
        if isinstance(error_obj, dict):
            error_code = error_obj.get("code")
            error_message = error_obj.get("message") or "Authentication failed"
            if error_code in (401, 403):
                raise IncogniAuthError(str(error_message))
            raise IncogniApiError(str(error_message))

        # Extract access token if present; some API variants rely on session cookies.
        token = (
            data.get("access_token")
            or data.get("token")
            or data.get("accessToken")
            or (data.get("data") or {}).get("access_token")
            or (data.get("data") or {}).get("token")
        )
        self._last_auth_payload = data if isinstance(data, dict) else {}
        if token:
            self._access_token = token
            # Some APIs return expires_in (seconds), fall back to 3600
            expires_in = (
                data.get("expires_in")
                or data.get("expiresIn")
                or (data.get("data") or {}).get("expires_in")
                or 3600
            )
            self._token_expiry = time.monotonic() + int(expires_in)

        self._is_authenticated = True
        _LOGGER.debug(
            "Incogni: authenticated successfully (token=%s, cookie_count=%s, auth_keys=%s)",
            "yes" if self._access_token else "no",
            len(self._session.cookie_jar) if hasattr(self._session.cookie_jar, '__len__') else '?',
            sorted(data.keys()) if isinstance(data, dict) else '?',
        )

    async def _ensure_token(self) -> None:
        """Re-authenticate if the current auth context is missing/expired."""
        if not self._is_authenticated:
            await self.authenticate()
            return

        if self._access_token is not None and (
            time.monotonic() >= self._token_expiry - TOKEN_REFRESH_MARGIN
        ):
            await self.authenticate()

    def _auth_headers(self) -> dict[str, str]:
        """Return headers, adding Bearer token only when available."""
        headers = {**self._headers}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        return headers

    async def _request_json_with_reauth(
        self,
        paths: tuple[str, ...],
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Request JSON from the first matching endpoint with one re-auth retry."""
        await self._ensure_token()

        last_error: Exception | None = None

        for path in paths:
            url = f"{API_BASE_URL}{path}"
            for attempt in (1, 2):
                try:
                    async with self._session.get(
                        url, headers=self._auth_headers(), params=params
                    ) as resp:
                        if resp.status == 404:
                            break

                        if resp.status in (401, 403) and attempt == 1:
                            await self.authenticate()
                            continue

                        if resp.status >= 400:
                            text = await resp.text()
                            raise IncogniApiError(
                                f"Request failed for {path} with status {resp.status}: {text[:500]}"
                            )

                        payload: dict[str, Any] = await resp.json()
                        error_obj = payload.get("error") if isinstance(payload, dict) else None
                        if isinstance(error_obj, dict):
                            code = error_obj.get("code")
                            msg = error_obj.get("message") or "Unexpected API error"
                            if code in (401, 403) and attempt == 1:
                                await self.authenticate()
                                continue
                            if code in (401, 403):
                                raise IncogniAuthError(str(msg))
                            raise IncogniApiError(str(msg))

                        return payload
                except aiohttp.ClientConnectionError as err:
                    last_error = IncogniConnectionError(
                        f"Cannot connect to Incogni: {err}"
                    )
                    break
                except aiohttp.ClientError as err:
                    last_error = IncogniApiError(f"Unexpected response: {err}")
                    break
                except IncogniApiError as err:
                    last_error = err
                    break

        if last_error is not None:
            raise last_error

        auth_keys = sorted(self._last_auth_payload.keys()) if self._last_auth_payload else []
        raise IncogniApiError(
            f"No compatible endpoint found for this API call (auth payload keys: {auth_keys})"
        )

    async def _get_authenticated_user(self) -> dict[str, Any]:
        """Fetch authenticated user payload from the auth backend."""
        if not self._access_token:
            raise IncogniApiError("No token available to call authenticated-user endpoint")

        url = f"{API_BASE_URL}/auth/api/authenticated-user"
        payload = {"token": self._access_token}
        try:
            async with self._session.post(
                url,
                json=payload,
                headers=self._headers,
            ) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    raise IncogniApiError(
                        f"authenticated-user failed with status {resp.status}: {text[:500]}"
                    )
                data: dict[str, Any] = await resp.json()
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(f"Cannot connect to Incogni: {err}") from err
        except aiohttp.ClientError as err:
            raise IncogniApiError(f"Unexpected response: {err}") from err

        error_obj = data.get("error") if isinstance(data, dict) else None
        if isinstance(error_obj, dict):
            code = error_obj.get("code")
            msg = error_obj.get("message") or "authenticated-user call failed"
            if code in (401, 403):
                raise IncogniAuthError(str(msg))
            raise IncogniApiError(str(msg))

        return data

    async def _post_graphql(
        self,
        operation_name: str,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call Incogni GraphQL endpoint."""
        await self._ensure_token()

        payload = {
            "operationName": operation_name,
            "query": query,
            "variables": variables or {},
        }
        headers = {
            **self._auth_headers(),
            "x-apollo-operation-name": operation_name,
            "apollo-require-preflight": "true",
            "Origin": "https://incogni.com",
            "Referer": "https://incogni.com/app",
        }
        try:
            async with self._session.post(
                GRAPHQL_BASE_URL,
                json=payload,
                headers=headers,
            ) as resp:
                if resp.status in (401, 403):
                    raise IncogniAuthError("GraphQL authentication failed")
                if resp.status >= 400:
                    text = await resp.text()
                    raise IncogniApiError(
                        f"GraphQL request failed with status {resp.status}: {text[:500]}"
                    )
                data: dict[str, Any] = await resp.json()
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(f"Cannot connect to Incogni: {err}") from err
        except aiohttp.ClientError as err:
            raise IncogniApiError(f"Unexpected GraphQL response: {err}") from err

        if data.get("errors"):
            raise IncogniApiError(f"GraphQL returned errors: {data['errors']}")

        _LOGGER.debug("GraphQL %s response keys: %s", operation_name, list(data.keys()) if isinstance(data, dict) else type(data))
        return data

    async def _get_broker_details_graphql(self) -> dict[str, Any]:
        """Fetch broker details via GraphQL used by the website app."""
        query = (
            "query BrokerDetails($isPolling: Boolean) {"
            " brokerDetails(isPolling: $isPolling) {"
            "   messageCode"
            "   compliance { avgResolutionTime compliant inconsistent resistant undetermined __typename }"
            "   overview {"
            "     all { lastMonth total __typename }"
            "     in_progress { lastMonth total __typename }"
            "     monitoring { lastMonth total __typename }"
            "     suppressed { lastMonth total __typename }"
            "     __typename"
            "   }"
            "   __typename"
            " }"
            "}"
        )
        payload = await self._post_graphql(
            "BrokerDetails",
            query,
            {"isPolling": True},
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        details = data.get("brokerDetails") if isinstance(data, dict) else None
        if not isinstance(details, dict):
            raise IncogniApiError("GraphQL BrokerDetails payload missing brokerDetails")
        return details

    async def _get_dashboard_activity_log_graphql(
        self,
        page: int = 1,
        page_size: int = 200,
    ) -> list[dict[str, Any]]:
        """Fetch dashboard activity log records via GraphQL."""
        query = (
            "query DashboardActivityLog($fetchOptions: FetchActivityLogDto!) {"
            " dashboardActivityLog(options: $fetchOptions) {"
            "   records {"
            "     createdAt"
            "     activityLogStatus"
            "     brokerName"
            "     __typename"
            "   }"
            "   __typename"
            " }"
            "}"
        )
        payload = await self._post_graphql(
            "DashboardActivityLog",
            query,
            {"fetchOptions": {"page": page, "pageSize": page_size}},
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        activity = data.get("dashboardActivityLog") if isinstance(data, dict) else None
        records = activity.get("records") if isinstance(activity, dict) else None
        if not isinstance(records, list):
            return []
        return [r for r in records if isinstance(r, dict)]

    async def _get_dashboard_activity_log_graphql_all(
        self,
        page_size: int = 200,
        max_pages: int = 50,
    ) -> list[dict[str, Any]]:
        """Fetch all dashboard activity log records through pagination."""
        all_records: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            records = await self._get_dashboard_activity_log_graphql(
                page=page,
                page_size=page_size,
            )
            if not records:
                break
            all_records.extend(records)
            if len(records) < page_size:
                break
        return all_records

    # Full Brokers GraphQL query matching the web app
    _BROKERS_QUERY = (
        "query Brokers($fetchOptions: FetchBrokersDto!) {"
        " brokers(fetchOptions: $fetchOptions) {"
        "   records {"
        "     id"
        "     externalId"
        "     name"
        "     createdAt"
        "     updatedAt"
        "     userStatuses { status __typename }"
        "     type"
        "     description"
        "     severity"
        "     complianceScore"
        "     avgResolutionTime"
        "     recurringInterval"
        "     risks { id name __typename }"
        "     __typename"
        "   }"
        "   messageCode"
        "   totalCount"
        "   __typename"
        " }"
        "}"
    )

    async def _get_brokers_graphql_count(
        self,
        filters: dict[str, str] | None = None,
    ) -> int:
        """Return totalCount for a given filter without fetching all records."""
        payload = await self._post_graphql(
            "Brokers",
            self._BROKERS_QUERY,
            {
                "fetchOptions": {
                    "filters": filters or {},
                    "page": 1,
                    "pageSize": 1,
                }
            },
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        brokers_data = data.get("brokers") if isinstance(data, dict) else None
        if isinstance(brokers_data, dict):
            return int(brokers_data.get("totalCount", 0))
        return 0

    async def _get_brokers_graphql_all(
        self,
        filters: dict[str, str] | None = None,
        page_size: int = 100,
        max_pages: int = 50,
    ) -> list[dict[str, Any]]:
        """Fetch all brokers matching a filter via GraphQL pagination."""
        all_records: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            payload = await self._post_graphql(
                "Brokers",
                self._BROKERS_QUERY,
                {
                    "fetchOptions": {
                        "filters": filters or {},
                        "page": page,
                        "pageSize": page_size,
                    }
                },
            )
            data = payload.get("data") if isinstance(payload, dict) else None
            brokers_data = data.get("brokers") if isinstance(data, dict) else None
            records = brokers_data.get("records") if isinstance(brokers_data, dict) else None
            if not isinstance(records, list) or not records:
                break

            valid = [r for r in records if isinstance(r, dict)]
            all_records.extend(valid)
            if len(valid) < page_size:
                break

        return all_records

    @staticmethod
    def _find_nested_value(obj: Any, candidate_keys: tuple[str, ...]) -> Any | None:
        """Find the first nested value matching one of the candidate keys."""
        if isinstance(obj, dict):
            for key in candidate_keys:
                if key in obj:
                    return obj[key]
            for value in obj.values():
                found = IncogniApiClient._find_nested_value(value, candidate_keys)
                if found is not None:
                    return found
        elif isinstance(obj, list):
            for item in obj:
                found = IncogniApiClient._find_nested_value(item, candidate_keys)
                if found is not None:
                    return found
        return None

    @staticmethod
    def _find_broker_like_list(obj: Any) -> list[dict[str, Any]] | None:
        """Find a nested list that looks like a broker/removal-requests collection."""
        if isinstance(obj, list):
            if obj and all(isinstance(item, dict) for item in obj):
                if any(
                    any(k in item for k in ("broker", "category", "status", "broker_name", "name"))
                    for item in obj
                ):
                    return obj  # type: ignore[return-value]
            for item in obj:
                found = IncogniApiClient._find_broker_like_list(item)
                if found is not None:
                    return found
        elif isinstance(obj, dict):
            for value in obj.values():
                found = IncogniApiClient._find_broker_like_list(value)
                if found is not None:
                    return found
        return None

    # ------------------------------------------------------------------
    # API calls
    # ------------------------------------------------------------------

    async def get_stats(self) -> dict[str, Any]:
        """Fetch dashboard statistics."""
        try:
            return await self._request_json_with_reauth(API_STATS_PATH_CANDIDATES)
        except IncogniApiError as err:
            try:
                details = await self._get_broker_details_graphql()
                overview = details.get("overview") if isinstance(details, dict) else None
                if isinstance(overview, dict):
                    all_data = overview.get("all") or {}
                    in_progress_data = overview.get("in_progress") or {}
                    monitoring = overview.get("monitoring") or {}
                    suppressed = overview.get("suppressed") or {}

                    completed_total = int(suppressed.get("total", 0))
                    in_progress_total = int(in_progress_data.get("total", 0))
                    total_sent = int(all_data.get("total", 0))
                    scheduled_total = int(monitoring.get("total", 0))

                    # Broker severity counts + status counts via Brokers query totalCount
                    brokers_high = 0
                    brokers_medium = 0
                    brokers_low = 0
                    brokers_total = total_sent
                    try:
                        brokers_high = await self._get_brokers_graphql_count({"severity": "high"})
                        brokers_medium = await self._get_brokers_graphql_count({"severity": "medium"})
                        brokers_low = await self._get_brokers_graphql_count({"severity": "low"})
                        brokers_total = await self._get_brokers_graphql_count({})
                        # Also get precise scheduled (monitoring) count from Brokers query
                        scheduled_from_brokers = await self._get_brokers_graphql_count({"status": "monitoring"})
                        if scheduled_from_brokers > 0 or scheduled_total == 0:
                            scheduled_total = scheduled_from_brokers
                        # And precise completed (suppressed) count
                        completed_from_brokers = await self._get_brokers_graphql_count({"status": "suppressed"})
                        if completed_from_brokers > 0 or completed_total == 0:
                            completed_total = completed_from_brokers
                    except (IncogniApiError, IncogniConnectionError) as cnt_err:
                        _LOGGER.debug("GraphQL broker count failed: %s", cnt_err)
                        compliance = details.get("compliance") if isinstance(details, dict) else None
                        if isinstance(compliance, dict):
                            brokers_high = int(compliance.get("resistant", 0))
                            brokers_medium = int(compliance.get("inconsistent", 0))
                            brokers_low = int(compliance.get("compliant", 0)) + int(compliance.get("undetermined", 0))

                    _LOGGER.debug(
                        "Incogni GraphQL stats: completed=%s in_progress=%s total=%s scheduled=%s "
                        "brokers h/m/l/t=%s/%s/%s/%s",
                        completed_total, in_progress_total, total_sent, scheduled_total,
                        brokers_high, brokers_medium, brokers_low, brokers_total,
                    )

                    return {
                        "completed": completed_total,
                        "in_progress": in_progress_total,
                        "total_sent": total_sent,
                        "scheduled": scheduled_total,
                        "brokers_high": brokers_high,
                        "brokers_medium": brokers_medium,
                        "brokers_low": brokers_low,
                        "brokers_total": brokers_total,
                    }
            except (IncogniApiError, IncogniConnectionError) as gql_err:
                _LOGGER.warning("GraphQL stats fallback failed: %s", gql_err)

            user_payload = await self._get_authenticated_user()
            user_data = user_payload.get("data") if isinstance(user_payload, dict) else None
            if not isinstance(user_data, dict):
                raise err

            stats = self._find_nested_value(
                user_data,
                (
                "stats",
                "removal_requests_stats",
                "removalRequestsStats",
                "dashboard_stats",
                "dashboardStats",
                ),
            )
            if isinstance(stats, dict):
                return stats

            raise IncogniApiError(
                "No compatible endpoint found for stats and no stats in authenticated-user payload"
            ) from err

    async def get_brokers(self, page: int = 1, per_page: int = 500) -> dict[str, Any]:
        """Fetch broker overview."""
        params = {"page": page, "per_page": per_page}
        try:
            return await self._request_json_with_reauth(
                API_BROKERS_PATH_CANDIDATES,
                params=params,
            )
        except IncogniApiError as err:
            try:
                all_brokers = await self._get_brokers_graphql_all(filters={}, page_size=100)

                if all_brokers:
                    # Map numeric severity to high/medium/low.
                    # Incogni uses numeric severity; the web app groups:
                    #   high   → severity >= 7
                    #   medium → severity 4-6
                    #   low    → severity <= 3
                    def _map_severity(item: dict[str, Any]) -> str:
                        raw = item.get("severity")
                        if raw is None:
                            return "low"
                        try:
                            val = int(raw)
                        except (TypeError, ValueError):
                            return "low"
                        if val >= 7:
                            return "high"
                        if val >= 4:
                            return "medium"
                        return "low"

                    result: list[dict[str, Any]] = []
                    for item in all_brokers:
                        statuses = item.get("userStatuses")
                        status_val = "unknown"
                        if isinstance(statuses, list) and statuses:
                            first = statuses[0]
                            if isinstance(first, dict) and first.get("status"):
                                status_val = str(first["status"]).lower()

                        result.append(
                            {
                                "id": item.get("id") or item.get("externalId"),
                                "name": item.get("name") or "Unknown",
                                "status": status_val,
                                "category": str(item.get("complianceScore", "unknown")).lower(),
                                "severity": _map_severity(item),
                                "last_updated": item.get("updatedAt") or item.get("createdAt"),
                            }
                        )

                    _LOGGER.debug("Incogni GraphQL brokers: fetched %s records", len(result))
                    return {"data": result}
            except (IncogniApiError, IncogniConnectionError) as gql_err:
                _LOGGER.warning("GraphQL brokers fallback failed: %s", gql_err)

            user_payload = await self._get_authenticated_user()
            user_data = user_payload.get("data") if isinstance(user_payload, dict) else None
            if not isinstance(user_data, dict):
                raise err

            brokers = self._find_nested_value(
                user_data,
                (
                    "brokers",
                    "removal_requests",
                    "removalRequests",
                    "items",
                ),
            )
            if isinstance(brokers, list):
                return {"data": brokers}

            broker_like = self._find_broker_like_list(user_data)
            if broker_like is not None:
                return {"data": broker_like}

            raise IncogniApiError(
                "No compatible endpoint found for brokers and no broker list in authenticated-user payload"
            ) from err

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
                    try:
                        return int(v)
                    except (TypeError, ValueError):
                        continue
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
            "brokers_high": _get(
                ["brokers_high", "high_risk", "high", "resistant"]
            ),
            "brokers_medium": _get(
                ["brokers_medium", "medium_risk", "medium", "inconsistent"]
            ),
            "brokers_low": _get(
                ["brokers_low", "low_risk", "low", "compliant"]
            ),
            "brokers_total": _get(
                ["brokers_total", "total_brokers", "brokers", "all"]
            ),
        }

    @staticmethod
    def parse_brokers(raw: dict[str, Any]) -> list[dict[str, Any]]:
        """Parse broker list from the API response."""
        # Various possible response shapes
        data = raw.get("data") if isinstance(raw, dict) else None
        if isinstance(data, dict):
            items: list[Any] = (
                data.get("removal_requests")
                or data.get("brokers")
                or data.get("items")
                or []
            )
        else:
            items = (
                data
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

            # If the item already has a valid severity (from GraphQL fallback),
            # preserve it instead of re-mapping via SEVERITY_MAP.
            existing_severity = item.get("severity")
            if existing_severity in ("high", "medium", "low"):
                severity = existing_severity
                category = item.get("category") or broker_info.get("category") or "other"
            else:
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

