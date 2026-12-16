from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

from moneypenny_mcp.client import MoneypennyAPIError, MoneypennyClient, paginate_items
from moneypenny_mcp.config import Settings


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "username": "billing@example.test",
        "password": "test-password",
        "backoff_seconds": 0.01,
        "max_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


def token_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"access_token": "mock-token", "expires_in": 86400, "token_type": "Bearer"},
    )


@pytest.mark.asyncio
@respx.mock
async def test_happy_path_authenticates_and_fetches_call_messages() -> None:
    config = settings()
    auth_route = respx.post(config.auth_url).mock(return_value=token_response())
    messages_route = respx.get(config.call_messages_url).mock(
        return_value=httpx.Response(200, json=[{"callId": "call-1", "caller": "Example Caller 1"}])
    )

    async with MoneypennyClient(config) as client:
        result = await client.fetch_call_messages(from_date="07/01/2026", to_date="07/31/2026")

    assert result == [{"callId": "call-1", "caller": "Example Caller 1"}]
    assert auth_route.call_count == 1
    request = messages_route.calls[0].request
    assert request.headers["Authorization"] == "Bearer mock-token"
    assert dict(request.url.params) == {"from": "07/01/2026", "to": "07/31/2026"}


@pytest.mark.asyncio
@respx.mock
async def test_auth_failure_redacts_vendor_message_and_credentials() -> None:
    config = settings()
    respx.post(config.auth_url).mock(
        return_value=httpx.Response(401, json={"message": "Account credentials are invalid"})
    )

    async with MoneypennyClient(config) as client:
        with pytest.raises(MoneypennyAPIError) as exc_info:
            await client.fetch_call_messages()

    message = str(exc_info.value)
    assert "Account credentials are invalid" not in message
    assert "401" in message
    assert "test-password" not in message
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
@respx.mock
async def test_429_is_retried_using_retry_after() -> None:
    config = settings()
    delays: list[float] = []

    async def record_sleep(delay: float) -> None:
        delays.append(delay)

    respx.post(config.auth_url).mock(return_value=token_response())
    messages_route = respx.get(config.call_messages_url).mock(
        side_effect=[
            httpx.Response(429, json={"error": "Slow down"}, headers={"Retry-After": "0"}),
            httpx.Response(200, json=[{"callId": "call-after-retry"}]),
        ]
    )

    async with MoneypennyClient(config, sleep=record_sleep) as client:
        result = await client.fetch_call_messages()

    assert result == [{"callId": "call-after-retry"}]
    assert messages_route.call_count == 2
    assert delays == [0.0]


@pytest.mark.asyncio
@respx.mock
async def test_5xx_exhaustion_redacts_last_vendor_message() -> None:
    config = settings(max_attempts=2)

    async def no_sleep(_: float) -> None:
        return None

    respx.post(config.auth_url).mock(return_value=token_response())
    route = respx.get(config.live_chat_logs_url).mock(
        side_effect=[
            httpx.Response(503, json={"detail": "Temporarily unavailable"}),
            httpx.Response(503, json={"detail": "Still unavailable"}),
        ]
    )

    async with MoneypennyClient(config, sleep=no_sleep) as client:
        with pytest.raises(MoneypennyAPIError, match="HTTP 503") as error:
            await client.fetch_live_chat_logs()
        assert "Still unavailable" not in str(error.value)

    assert route.call_count == 2


def test_local_pagination_caps_a_bare_array_without_losing_count() -> None:
    records = [{"callId": str(index)} for index in range(5)]

    page = paginate_items(records, limit=2, offset=1)

    assert page.items == [{"callId": "1"}, {"callId": "2"}]
    assert page.total_count == 5
    assert page.next_offset == 3
    assert page.truncated is True


@pytest.mark.parametrize("limit", [0, 101])
def test_local_pagination_rejects_out_of_range_limit(limit: int) -> None:
    with pytest.raises(ValueError, match="limit must be between"):
        paginate_items([], limit=limit)


@pytest.mark.asyncio
@respx.mock
async def test_bearer_token_is_reused_between_verified_hosts() -> None:
    config = settings()
    auth_route = respx.post(config.auth_url).mock(return_value=token_response())
    respx.get(config.call_messages_url).mock(return_value=httpx.Response(200, json=[]))
    chat_route = respx.get(config.live_chat_logs_url).mock(
        return_value=httpx.Response(200, json=[])
    )

    async with MoneypennyClient(config) as client:
        await client.fetch_call_messages()
        await client.fetch_live_chat_logs(start_date="07/01/2026", end_date="07/31/2026")

    assert auth_route.call_count == 1
    assert chat_route.calls[0].request.headers["Authorization"] == "Bearer mock-token"


@pytest.mark.asyncio
async def test_invalid_date_is_rejected_before_any_http_request() -> None:
    config = settings()

    def reject_request(_: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called")

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(reject_request)) as http,
        MoneypennyClient(config, http_client=http) as client,
    ):
        with pytest.raises(ValueError, match="MM/DD/YYYY"):
            await client.fetch_call_messages(from_date="2026-07-01")
