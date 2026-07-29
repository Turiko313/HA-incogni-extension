"""Asynchronous client for the Incogni web API."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from .const import (
    API_BASE_URL,
    API_BROKERS_PATH_CANDIDATES,
    API_LOGIN_PATH,
    API_STATS_PATH_CANDIDATES,
    GRAPHQL_BASE_URL,
    TOKEN_REFRESH_MARGIN,
)

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

# Categories used by the legacy REST API.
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


class IncogniApiError(Exception):
    """Base Incogni API error."""


class IncogniAuthError(IncogniApiError):
    """Authentication error."""


class IncogniTwoFactorRequired(IncogniAuthError):
    """Two-factor authentication must be completed in a browser."""


class IncogniConnectionError(IncogniApiError):
    """Connection error."""


class IncogniApiClient:
    """Client for the private API used by the Incogni web application."""

    _BROKERS_QUERY = (
        "query Brokers($fetchOptions: FetchBrokersDto!) {"
        " brokers(fetchOptions: $fetchOptions) {"
        "   records {"
        "     id externalId name createdAt updatedAt"
        "     userStatuses { status __typename }"
        "     type severity complianceScore avgResolutionTime recurringInterval"
        "     risks { id name }"
        "   }"
        "   totalCount"
        " }"
        "}"
    )

    _BROKER_DETAILS_QUERY = (
        "query BrokerDetails($isPolling: Boolean) {"
        " brokerDetails(isPolling: $isPolling) {"
        "   compliance {"
        "     avgResolutionTime compliant inconsistent resistant undetermined"
        "   }"
        "   overview {"
        "     all { lastMonth total }"
        "     in_progress { lastMonth total }"
        "     monitoring { lastMonth total }"
        "     suppressed { lastMonth total }"
        "   }"
        " }"
        "}"
    )

    def __init__(
        self,
        email: str,
        password: str,
        session: aiohttp.ClientSession,
    ) -> None:
        """Initialize the client."""
        self._email = email
        self._password = password
        self._session = session
        self._access_token: str | None = None
        self._token_expiry = 0.0
        self._is_authenticated = False
        self._auth_lock = asyncio.Lock()
        self._headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        }

    @staticmethod
    async def _response_json(
        response: aiohttp.ClientResponse, context: str
    ) -> dict[str, Any]:
        """Decode an object response and provide a useful API error."""
        try:
            payload = await response.json()
        except (aiohttp.ContentTypeError, ValueError) as err:
            text = await response.text()
            raise IncogniApiError(
                f"{context} returned an invalid JSON response: {text[:300]}"
            ) from err
        if not isinstance(payload, dict):
            raise IncogniApiError(f"{context} returned an unexpected response")
        return payload

    @staticmethod
    def _api_error(payload: dict[str, Any]) -> tuple[int | None, str] | None:
        """Return an API error code and message, when present."""
        error = payload.get("error")
        if not isinstance(error, dict):
            return None
        raw_code = error.get("code")
        try:
            code = int(raw_code) if raw_code is not None else None
        except (TypeError, ValueError):
            code = None
        return code, str(error.get("message") or "Unexpected Incogni API error")

    def _auth_headers(self) -> dict[str, str]:
        """Return request headers including the current bearer token."""
        headers = dict(self._headers)
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        return headers

    def _token_is_valid(self) -> bool:
        """Return whether the current authentication context is still valid."""
        return self._is_authenticated and (
            self._access_token is None
            or time.monotonic() < self._token_expiry - TOKEN_REFRESH_MARGIN
        )

    def _invalidate_auth(self) -> None:
        """Invalidate the current authentication context."""
        self._is_authenticated = False
        self._access_token = None
        self._token_expiry = 0.0

    async def authenticate(self) -> None:
        """Log in and establish the cookie session required by GraphQL."""
        async with self._auth_lock:
            await self._authenticate_unlocked()

    async def _ensure_authenticated(self) -> None:
        """Authenticate only when the current context is missing or expired."""
        if self._token_is_valid():
            return
        async with self._auth_lock:
            if not self._token_is_valid():
                await self._authenticate_unlocked()

    async def _authenticate_unlocked(self) -> None:
        """Perform authentication while holding the authentication lock."""
        self._invalidate_auth()
        url = f"{API_BASE_URL}{API_LOGIN_PATH}"
        try:
            async with self._session.post(
                url,
                json={"email": self._email, "password": self._password},
                headers=self._headers,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                if response.status in (401, 403):
                    raise IncogniAuthError("Invalid Incogni credentials")
                if response.status >= 400:
                    text = await response.text()
                    raise IncogniApiError(
                        f"Login failed with status {response.status}: {text[:300]}"
                    )
                payload = await self._response_json(response, "Login")
        except asyncio.TimeoutError as err:
            raise IncogniConnectionError("Incogni login timed out") from err
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(f"Cannot connect to Incogni: {err}") from err
        except aiohttp.ClientError as err:
            raise IncogniApiError(f"HTTP error during Incogni login: {err}") from err

        if api_error := self._api_error(payload):
            code, message = api_error
            if code in (401, 403):
                raise IncogniAuthError(message)
            raise IncogniApiError(message)

        auth_data = payload.get("data")
        if not isinstance(auth_data, dict):
            auth_data = payload

        next_step = auth_data.get("nextStep") or auth_data.get("next_step")
        if str(next_step).lower() == "2fa":
            raise IncogniTwoFactorRequired(
                "Two-factor authentication is enabled for this Incogni account"
            )

        token = (
            auth_data.get("access_token")
            or auth_data.get("accessToken")
            or auth_data.get("token")
        )
        if not isinstance(token, str) or not token:
            raise IncogniApiError("Incogni login response did not include a token")

        expires_in = auth_data.get("expires_in") or auth_data.get("expiresIn") or 3600
        try:
            expires_seconds = max(int(expires_in), TOKEN_REFRESH_MARGIN + 1)
        except (TypeError, ValueError):
            expires_seconds = 3600

        self._access_token = token
        self._token_expiry = time.monotonic() + expires_seconds

        # The website performs this exchange immediately after login. Besides
        # validating the user, it establishes the cookie consumed by
        # data.incogni.com.
        try:
            user_payload = await self._get_authenticated_user()
        except Exception:
            self._invalidate_auth()
            raise
        if not isinstance(user_payload.get("data"), dict):
            self._invalidate_auth()
            raise IncogniAuthError("Incogni did not return an authenticated user")

        self._is_authenticated = True
        _LOGGER.debug("Authenticated with Incogni successfully")

    async def _get_authenticated_user(self) -> dict[str, Any]:
        """Exchange the login token for an authenticated web session."""
        if not self._access_token:
            raise IncogniAuthError("No Incogni authentication token is available")

        try:
            async with self._session.post(
                f"{API_BASE_URL}/auth/api/authenticated-user",
                json={"token": self._access_token},
                headers=self._headers,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                if response.status in (401, 403):
                    raise IncogniAuthError("Incogni session exchange was rejected")
                if response.status >= 400:
                    text = await response.text()
                    raise IncogniApiError(
                        "Incogni session exchange failed with status "
                        f"{response.status}: {text[:300]}"
                    )
                payload = await self._response_json(
                    response, "Authenticated-user endpoint"
                )
        except asyncio.TimeoutError as err:
            raise IncogniConnectionError("Incogni session exchange timed out") from err
        except aiohttp.ClientConnectionError as err:
            raise IncogniConnectionError(f"Cannot connect to Incogni: {err}") from err
        except aiohttp.ClientError as err:
            raise IncogniApiError(
                f"HTTP error during Incogni session exchange: {err}"
            ) from err

        if api_error := self._api_error(payload):
            code, message = api_error
            if code in (401, 403):
                raise IncogniAuthError(message)
            raise IncogniApiError(message)
        return payload

    @staticmethod
    def _has_graphql_auth_error(payload: dict[str, Any]) -> bool:
        """Return whether a GraphQL response contains an authentication error."""
        errors = payload.get("errors")
        if not isinstance(errors, list):
            return False
        for error in errors:
            if not isinstance(error, dict):
                continue
            extensions = error.get("extensions")
            code = error.get("code")
            if code is None and isinstance(extensions, dict):
                code = extensions.get("code")
            message = str(error.get("message") or "").lower()
            if code in ("UNAUTHENTICATED", "FORBIDDEN") or any(
                word in message
                for word in ("unauthorized", "unauthenticated", "forbidden")
            ):
                return True
        return False

    async def _post_graphql(
        self,
        operation_name: str,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call GraphQL, re-authenticating once when the session expires."""
        for attempt in range(2):
            await self._ensure_authenticated()
            headers = {
                **self._auth_headers(),
                "Origin": API_BASE_URL,
                "Referer": f"{API_BASE_URL}/app",
                "apollo-require-preflight": "true",
                "x-apollo-operation-name": operation_name,
            }
            try:
                async with self._session.post(
                    GRAPHQL_BASE_URL,
                    json={
                        "operationName": operation_name,
                        "query": query,
                        "variables": variables or {},
                    },
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                ) as response:
                    if response.status in (401, 403):
                        if attempt == 0:
                            self._invalidate_auth()
                            continue
                        raise IncogniAuthError("Incogni GraphQL session was rejected")
                    if response.status >= 400:
                        text = await response.text()
                        raise IncogniApiError(
                            f"GraphQL {operation_name} failed with status "
                            f"{response.status}: {text[:300]}"
                        )
                    payload = await self._response_json(
                        response, f"GraphQL {operation_name}"
                    )
            except asyncio.TimeoutError as err:
                raise IncogniConnectionError(
                    f"GraphQL {operation_name} timed out"
                ) from err
            except aiohttp.ClientConnectionError as err:
                raise IncogniConnectionError(
                    f"Cannot connect to Incogni: {err}"
                ) from err
            except aiohttp.ClientError as err:
                raise IncogniApiError(
                    f"HTTP error during GraphQL {operation_name}: {err}"
                ) from err

            if self._has_graphql_auth_error(payload):
                if attempt == 0:
                    self._invalidate_auth()
                    continue
                raise IncogniAuthError("Incogni GraphQL authentication failed")
            if payload.get("errors"):
                raise IncogniApiError(
                    f"GraphQL {operation_name} returned errors: {payload['errors']}"
                )
            return payload

        raise IncogniAuthError("Incogni GraphQL authentication failed")

    async def _get_broker_details_graphql(self) -> dict[str, Any]:
        """Fetch dashboard overview data."""
        payload = await self._post_graphql(
            "BrokerDetails",
            self._BROKER_DETAILS_QUERY,
            {"isPolling": True},
        )
        data = payload.get("data")
        details = data.get("brokerDetails") if isinstance(data, dict) else None
        if not isinstance(details, dict):
            raise IncogniApiError("BrokerDetails response is missing brokerDetails")
        return details

    async def _get_brokers_graphql_all(
        self, page_size: int = 30, max_pages: int = 50
    ) -> list[dict[str, Any]]:
        """Fetch the complete broker list with bounded pagination."""
        records_by_id: dict[str, dict[str, Any]] = {}
        unkeyed_records: list[dict[str, Any]] = []
        expected_total: int | None = None

        for page in range(1, max_pages + 1):
            payload = await self._post_graphql(
                "Brokers",
                self._BROKERS_QUERY,
                {
                    "fetchOptions": {
                        "filters": {},
                        "page": page,
                        "pageSize": page_size,
                    }
                },
            )
            data = payload.get("data")
            brokers = data.get("brokers") if isinstance(data, dict) else None
            if not isinstance(brokers, dict):
                raise IncogniApiError("Brokers response is missing brokers")

            if expected_total is None:
                try:
                    expected_total = int(brokers.get("totalCount"))
                except (TypeError, ValueError):
                    expected_total = None

            page_records = brokers.get("records")
            if not isinstance(page_records, list):
                raise IncogniApiError("Brokers response contains invalid records")
            valid_records = [item for item in page_records if isinstance(item, dict)]
            for item in valid_records:
                broker_id = item.get("id") or item.get("externalId")
                if broker_id is None:
                    unkeyed_records.append(item)
                    continue
                records_by_id[str(broker_id)] = item

            collected_count = len(records_by_id) + len(unkeyed_records)
            if expected_total is not None and collected_count >= expected_total:
                break
            # Incogni can return short and overlapping pages before all records
            # have been delivered. Only an empty page reliably marks the end.
            if not valid_records:
                if expected_total is not None and collected_count < expected_total:
                    _LOGGER.warning(
                        "Incogni broker pagination ended with %s of %s records",
                        collected_count,
                        expected_total,
                    )
                break
        else:
            _LOGGER.warning(
                "Stopped Incogni broker pagination after %s pages", max_pages
            )

        return [*records_by_id.values(), *unkeyed_records]

    async def _request_rest_json(
        self,
        paths: tuple[str, ...],
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call the first available legacy REST endpoint."""
        for path in paths:
            for attempt in range(2):
                await self._ensure_authenticated()
                try:
                    async with self._session.get(
                        f"{API_BASE_URL}{path}",
                        headers=self._auth_headers(),
                        params=params,
                        timeout=REQUEST_TIMEOUT,
                    ) as response:
                        if response.status == 404:
                            break
                        if response.status in (401, 403):
                            if attempt == 0:
                                self._invalidate_auth()
                                continue
                            raise IncogniAuthError(
                                f"Incogni rejected the request to {path}"
                            )
                        if response.status >= 400:
                            text = await response.text()
                            raise IncogniApiError(
                                f"Request to {path} failed with status "
                                f"{response.status}: {text[:300]}"
                            )
                        payload = await self._response_json(response, path)
                except asyncio.TimeoutError as err:
                    raise IncogniConnectionError(
                        f"Request to {path} timed out"
                    ) from err
                except aiohttp.ClientConnectionError as err:
                    raise IncogniConnectionError(
                        f"Cannot connect to Incogni: {err}"
                    ) from err
                except aiohttp.ClientError as err:
                    raise IncogniApiError(
                        f"HTTP error during request to {path}: {err}"
                    ) from err

                if api_error := self._api_error(payload):
                    code, message = api_error
                    if code in (401, 403) and attempt == 0:
                        self._invalidate_auth()
                        continue
                    if code in (401, 403):
                        raise IncogniAuthError(message)
                    raise IncogniApiError(message)
                return payload

        raise IncogniApiError("No compatible Incogni REST endpoint was found")

    @staticmethod
    def _to_int(value: Any) -> int:
        """Safely coerce an API value to a non-negative integer."""
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _normalize_severity(value: Any) -> str:
        """Map the GraphQL numeric severity to a risk band."""
        if isinstance(value, str) and value.lower() in ("high", "medium", "low"):
            return value.lower()
        try:
            number = int(value)
        except (TypeError, ValueError):
            return "low"
        if number >= 7:
            return "high"
        if number >= 4:
            return "medium"
        return "low"

    @classmethod
    def _normalize_graphql_brokers(
        cls, records: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Normalize GraphQL records for Home Assistant."""
        result: list[dict[str, Any]] = []
        for item in records:
            statuses = item.get("userStatuses")
            status = "unknown"
            if isinstance(statuses, list):
                for candidate in statuses:
                    if isinstance(candidate, dict) and candidate.get("status"):
                        status = str(candidate["status"]).lower()
                        break

            risks = item.get("risks")
            risk_names = (
                [
                    str(risk["name"])
                    for risk in risks
                    if isinstance(risk, dict) and risk.get("name")
                ]
                if isinstance(risks, list)
                else []
            )
            result.append(
                {
                    "id": item.get("id") or item.get("externalId"),
                    "name": str(item.get("name") or "Unknown"),
                    "status": status,
                    "category": str(item.get("type") or "other").lower(),
                    "severity": cls._normalize_severity(item.get("severity")),
                    "compliance_score": item.get("complianceScore"),
                    "average_resolution_time": item.get("avgResolutionTime"),
                    "recurring_interval": item.get("recurringInterval"),
                    "risks": risk_names,
                    "last_updated": item.get("updatedAt") or item.get("createdAt"),
                }
            )
        return result

    @classmethod
    def _build_graphql_stats(
        cls,
        details: dict[str, Any] | None,
        brokers: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Build statistics from overview data and the fetched broker list."""
        overview = details.get("overview") if isinstance(details, dict) else None
        overview = overview if isinstance(overview, dict) else {}

        def overview_total(key: str) -> int:
            value = overview.get(key)
            return cls._to_int(value.get("total")) if isinstance(value, dict) else 0

        statuses: dict[str, int] = {}
        severities = {"high": 0, "medium": 0, "low": 0}
        for broker in brokers:
            status = str(broker.get("status") or "unknown").lower()
            statuses[status] = statuses.get(status, 0) + 1
            severity = str(broker.get("severity") or "low").lower()
            if severity in severities:
                severities[severity] += 1

        total_sent = overview_total("all")
        completed = overview_total("suppressed")
        in_progress = overview_total("in_progress")
        scheduled = overview_total("monitoring")

        # A complete broker list is also a useful fallback if an overview field
        # is absent, while preserving legitimate zero values from BrokerDetails.
        if brokers and not overview:
            total_sent = len(brokers)
            completed = statuses.get("suppressed", 0)
            in_progress = statuses.get("in_progress", 0)
            scheduled = statuses.get("monitoring", 0)

        return {
            "completed": completed,
            "in_progress": in_progress,
            "total_sent": total_sent,
            "scheduled": scheduled,
            "brokers_high": severities["high"],
            "brokers_medium": severities["medium"],
            "brokers_low": severities["low"],
            "brokers_total": len(brokers),
        }

    async def get_dashboard_data(self) -> dict[str, Any]:
        """Fetch and normalize the complete dashboard in one coordinated cycle."""
        results = await asyncio.gather(
            self._get_broker_details_graphql(),
            self._get_brokers_graphql_all(),
            return_exceptions=True,
        )
        details_result, brokers_result = results

        for result in results:
            if isinstance(result, IncogniAuthError):
                raise result

        details = details_result if isinstance(details_result, dict) else None
        broker_records = brokers_result if isinstance(brokers_result, list) else None

        if details is not None and broker_records is not None:
            brokers = self._normalize_graphql_brokers(broker_records or [])
            return {
                "stats": self._build_graphql_stats(details, brokers),
                "brokers": brokers,
            }

        _LOGGER.debug(
            "Incogni GraphQL unavailable, trying legacy REST endpoints: %s; %s",
            details_result,
            brokers_result,
        )
        rest_results = await asyncio.gather(
            self._request_rest_json(API_STATS_PATH_CANDIDATES),
            self._request_rest_json(
                API_BROKERS_PATH_CANDIDATES,
                params={"page": 1, "per_page": 500},
            ),
            return_exceptions=True,
        )
        for result in rest_results:
            if isinstance(result, IncogniAuthError):
                raise result

        if not all(isinstance(result, dict) for result in rest_results):
            errors = [
                result
                for result in (*results, *rest_results)
                if isinstance(result, Exception)
            ]
            connection_error = next(
                (err for err in errors if isinstance(err, IncogniConnectionError)),
                None,
            )
            if connection_error:
                raise connection_error
            raise IncogniApiError(f"Unable to fetch Incogni dashboard: {errors[-1]}")

        raw_stats = rest_results[0]
        raw_brokers = rest_results[1]
        brokers = self.parse_brokers(raw_brokers)
        stats = self.parse_stats(raw_stats)
        if brokers:
            stats.update(
                {
                    "brokers_high": sum(
                        broker["severity"] == "high" for broker in brokers
                    ),
                    "brokers_medium": sum(
                        broker["severity"] == "medium" for broker in brokers
                    ),
                    "brokers_low": sum(
                        broker["severity"] == "low" for broker in brokers
                    ),
                    "brokers_total": len(brokers),
                }
            )
        return {"stats": stats, "brokers": brokers}

    async def get_stats(self) -> dict[str, int]:
        """Fetch normalized dashboard statistics."""
        return (await self.get_dashboard_data())["stats"]

    async def get_brokers(self) -> dict[str, Any]:
        """Fetch normalized broker data."""
        return {"data": (await self.get_dashboard_data())["brokers"]}

    @staticmethod
    def parse_stats(raw: dict[str, Any]) -> dict[str, int]:
        """Parse a legacy stats response into known keys."""
        nested = raw.get("data") if isinstance(raw, dict) else None
        data = nested if isinstance(nested, dict) else raw

        def get_value(*keys: str) -> int:
            for key in keys:
                value = data.get(key)
                if value is not None:
                    try:
                        return max(0, int(value))
                    except (TypeError, ValueError):
                        continue
            return 0

        return {
            "completed": get_value("completed", "completed_count", "completedCount"),
            "in_progress": get_value(
                "in_progress", "in_progress_count", "inProgressCount", "inprogress"
            ),
            "total_sent": get_value(
                "total_sent", "total", "total_count", "totalCount", "totalSent"
            ),
            "scheduled": get_value("scheduled", "scheduled_count", "scheduledCount"),
            "brokers_high": get_value("brokers_high", "high_risk", "high", "resistant"),
            "brokers_medium": get_value(
                "brokers_medium", "medium_risk", "medium", "inconsistent"
            ),
            "brokers_low": get_value("brokers_low", "low_risk", "low", "compliant"),
            "brokers_total": get_value(
                "brokers_total", "total_brokers", "brokers", "all"
            ),
        }

    @classmethod
    def parse_brokers(cls, raw: dict[str, Any]) -> list[dict[str, Any]]:
        """Parse a legacy broker response."""
        data = raw.get("data") if isinstance(raw, dict) else None
        if isinstance(data, dict):
            items = (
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
            return []

        result: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_broker = item.get("broker")
            broker = raw_broker if isinstance(raw_broker, dict) else item
            category = str(
                broker.get("category") or item.get("category") or "other"
            ).lower()
            severity = item.get("severity")
            if not isinstance(severity, str) or severity.lower() not in (
                "high",
                "medium",
                "low",
            ):
                severity = SEVERITY_MAP.get(category, cls._normalize_severity(severity))
            else:
                severity = severity.lower()
            result.append(
                {
                    "id": item.get("id") or broker.get("id"),
                    "name": str(
                        broker.get("name")
                        or item.get("broker_name")
                        or item.get("name")
                        or "Unknown"
                    ),
                    "status": str(
                        item.get("status") or item.get("state") or "unknown"
                    ).lower(),
                    "category": category,
                    "severity": severity,
                    "last_updated": item.get("updated_at") or item.get("updatedAt"),
                }
            )
        return result
