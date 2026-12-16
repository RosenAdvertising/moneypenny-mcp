"""Thin asynchronous client for the two Moneypenny API endpoints."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import Any

import httpx

from moneypenny_mcp.config import Settings

MAX_WAIT = 30
DEFAULT_LIMIT = 50
MAX_LIMIT = 100

JsonObject = dict[str, Any]
# HTTPX request logs include sensitive paths and query strings.
for _logger_name in ("httpx", "httpcore"):
    _logger = logging.getLogger(_logger_name)
    _logger.setLevel(max(logging.WARNING, _logger.level))

Sleep = Callable[[float], Awaitable[None]]


class MoneypennyAPIError(RuntimeError):
    """An error returned by Moneypenny or an invalid Moneypenny response."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        timed_out: bool = False,
        retried: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.timed_out = timed_out
        self.retried = retried


@dataclass(frozen=True, slots=True)
class LocalPage:
    """A bounded slice of a vendor response that does not provide server pagination."""

    items: list[JsonObject]
    total_count: int
    offset: int
    limit: int

    @property
    def next_offset(self) -> int | None:
        next_value = self.offset + len(self.items)
        return next_value if next_value < self.total_count else None

    @property
    def truncated(self) -> bool:
        return self.next_offset is not None


def paginate_items(
    items: Sequence[JsonObject], *, limit: int = DEFAULT_LIMIT, offset: int = 0
) -> LocalPage:
    """Return a validated local page because the vendor endpoints return bare arrays."""
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    if offset < 0:
        raise ValueError("offset must be zero or greater")
    materialized = list(items)
    return LocalPage(
        items=materialized[offset : offset + limit],
        total_count=len(materialized),
        offset=offset,
        limit=limit,
    )


class MoneypennyClient:
    """Authenticate with Moneypenny and fetch call and live-chat arrays."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        sleep: Sleep = asyncio.sleep,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.settings = settings
        self._http = http_client or httpx.AsyncClient(timeout=settings.timeout_seconds)
        self._owns_http_client = http_client is None
        self._sleep = sleep
        self._clock = clock
        self._access_token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = asyncio.Lock()

    async def __aenter__(self) -> MoneypennyClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the internally owned HTTP connection pool."""
        if self._owns_http_client:
            await self._http.aclose()

    async def fetch_call_messages(
        self, *, from_date: str | None = None, to_date: str | None = None
    ) -> list[JsonObject]:
        """Fetch the vendor-provided telephone-message array."""
        _validate_date_range(from_date, to_date, "from_date", "to_date")
        params = _present_values({"from": from_date, "to": to_date})
        response = await self._authorized_request(
            "GET", self.settings.call_messages_url, params=params
        )
        return _parse_object_array(response, "telephone messages")

    async def fetch_live_chat_logs(
        self, *, start_date: str | None = None, end_date: str | None = None
    ) -> list[JsonObject]:
        """Fetch the vendor-provided live-chat log array."""
        _validate_date_range(start_date, end_date, "start_date", "end_date")
        params = _present_values({"startTime": start_date, "endTime": end_date})
        response = await self._authorized_request(
            "GET", self.settings.live_chat_logs_url, params=params
        )
        return _parse_object_array(response, "live-chat logs")

    async def _authorized_request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        token = await self._get_access_token()
        headers = dict(kwargs.pop("headers", {}))
        headers["Authorization"] = f"Bearer {token}"
        return await self._request_with_retries(method, url, headers=headers, **kwargs)

    async def _get_access_token(self) -> str:
        if self._access_token is not None and self._clock() < self._token_expires_at:
            return self._access_token

        async with self._token_lock:
            if self._access_token is not None and self._clock() < self._token_expires_at:
                return self._access_token

            response = await self._request_with_retries(
                "POST",
                self.settings.auth_url,
                json={"username": self.settings.username, "password": self.settings.password},
                headers={"Content-Type": "application/json"},
            )
            try:
                payload = response.json()
            except ValueError:
                raise MoneypennyAPIError(
                    "Moneypenny authentication returned invalid JSON",
                    status_code=response.status_code,
                ) from None

            if not isinstance(payload, dict) or not isinstance(
                token := payload.get("access_token"), str
            ):
                raise MoneypennyAPIError(
                    "Moneypenny authentication response did not contain access_token",
                    status_code=response.status_code,
                )

            expires_in = payload.get("expires_in", 86400)
            if not isinstance(expires_in, int | float) or not math.isfinite(expires_in):
                expires_in = 86400
            lifetime = max(float(expires_in), 0.0)
            refresh_buffer = min(60.0, lifetime * 0.1)
            self._access_token = token
            self._token_expires_at = self._clock() + max(0.0, lifetime - refresh_buffer)
            return token

    async def _request_with_retries(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(self.settings.max_attempts):
            try:
                response = await self._http.request(method, url, **kwargs)
            except httpx.RequestError as exc:
                raise MoneypennyAPIError(
                    "Moneypenny request failed",
                    timed_out=isinstance(exc, httpx.TimeoutException),
                    retried=attempt > 0,
                ) from None
            retryable = response.status_code == 429 or 500 <= response.status_code <= 599
            if response.is_success:
                return response
            if not retryable or attempt == self.settings.max_attempts - 1:
                raise MoneypennyAPIError(
                    f"Moneypenny returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    retried=attempt > 0,
                )
            delay = _retry_delay(
                response.headers.get("Retry-After"),
                fallback=self.settings.backoff_seconds * (2**attempt),
            )
            await self._sleep(delay)
        raise AssertionError("retry loop exited unexpectedly")  # pragma: no cover


def _present_values(values: dict[str, str | None]) -> dict[str, str]:
    return {key: value for key, value in values.items() if value is not None}


class DateError(ValueError):
    """An invalid date with a safe parameter description."""


def _validate_date_range(
    start: str | None, end: str | None, start_name: str, end_name: str
) -> None:
    parsed_start = _parse_date(start, start_name)
    parsed_end = _parse_date(end, end_name)
    if parsed_start is not None and parsed_end is not None and parsed_start > parsed_end:
        raise DateError(f"{start_name} must be on or before {end_name}")


def _parse_date(value: str | None, name: str) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.strptime(value, "%m/%d/%Y")
    except ValueError:
        raise DateError(f"{name} must use MM/DD/YYYY format") from None
    if parsed.strftime("%m/%d/%Y") != value:
        raise DateError(f"{name} must use zero-padded MM/DD/YYYY format")
    return parsed


def _parse_object_array(response: httpx.Response, label: str) -> list[JsonObject]:
    try:
        payload = response.json()
    except ValueError:
        raise MoneypennyAPIError(
            f"Moneypenny returned invalid JSON for {label}", status_code=response.status_code
        ) from None
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise MoneypennyAPIError(
            f"Moneypenny returned an unexpected response for {label}; expected an array of objects",
            status_code=response.status_code,
        )
    return payload


def _retry_delay(retry_after: str | None, *, fallback: float) -> float:
    if retry_after:
        try:
            return min(max(float(retry_after), 0.0), MAX_WAIT)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                seconds = (retry_at - datetime.now(UTC)).total_seconds()
                return min(max(seconds, 0.0), MAX_WAIT)
            except (TypeError, ValueError, OverflowError):
                pass
    return min(max(fallback, 0.0), MAX_WAIT)
