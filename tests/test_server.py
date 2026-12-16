from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from mcp import Client
from mcp_types.version import LATEST_PROTOCOL_VERSION, MODERN_PROTOCOL_VERSIONS

from moneypenny_mcp.config import Settings
from moneypenny_mcp.server import mcp

PROTOCOL_REVISION = "2026-07-28"

CALLS = [
    {
        "date": "2026-07-12T09:00:00+00:00",
        "caller": "Example Caller 1",
        "callerCompany": "Example Company",
        "callerNumber": "202-555-0100",
        "actionTaken": "Email",
        "employee": "Example Employee 1",
        "message": "Needs help with a contract",
        "callId": "4471902",
    },
    {
        "date": "2026-07-13T10:00:00+00:00",
        "caller": "Example Caller 2",
        "callerCompany": "",
        "callerNumber": "202-555-0101",
        "actionTaken": "SMS",
        "employee": "Example Employee 2",
        "message": "Asking about an injury claim",
        "callId": "4471957",
    },
]

CHATS = [
    {
        "chatTime": "07/12/2026 09:15:00",
        "name": "Example Caller 1",
        "company": "Example Company",
        "email": "caller-1@example.com",
        "phone": "202-555-0100",
        "pageUrl": "https://law.example/divorce",
        "entryUrl": "https://law.example/",
        "transcript": [{"agent": "How can we help?"}, {"visitor": "Divorce advice"}],
        "variables": {"matter": "family"},
        "tags": ["family-law", "new-lead"],
        "utM_Source": "Google",
        "utM_Medium": "CPC",
        "utM_Term": "divorce lawyer",
    },
    {
        "chatTime": "07/13/2026 11:00:00",
        "name": "Example Caller 2",
        "email": "caller-2@example.com",
        "phone": "202-555-0101",
        "transcript": [{"visitor": "Question about a lease"}],
        "tags": ["property"],
        "utM_Source": "",
        "utM_Medium": "",
        "utM_Term": "",
    },
]


def _token_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"access_token": "fixture-tool-token", "expires_in": 86400, "token_type": "Bearer"},
    )


async def _call_tool(
    name: str,
    arguments: dict[str, Any],
    *,
    calls: list[dict[str, Any]] | None = None,
    chats: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], respx.Route, respx.Route, respx.Route]:
    config = Settings.from_env()
    with respx.mock(assert_all_called=False) as router:
        auth_route = router.post(config.auth_url).mock(return_value=_token_response())
        call_route = router.get(config.call_messages_url).mock(
            return_value=httpx.Response(200, json=CALLS if calls is None else calls)
        )
        chat_route = router.get(config.live_chat_logs_url).mock(
            return_value=httpx.Response(200, json=CHATS if chats is None else chats)
        )

        async with Client(mcp, mode=PROTOCOL_REVISION, cache=None) as client:
            result = await client.call_tool(name, arguments)

    assert result.is_error is False
    assert isinstance(result.structured_content, dict)
    return result.structured_content, auth_route, call_route, chat_route


@pytest.mark.asyncio
async def test_list_call_messages_makes_a_mocked_round_trip() -> None:
    result, auth, calls, _ = await _call_tool(
        "list_call_messages",
        {"from_date": "07/01/2026", "to_date": "07/31/2026", "limit": 1},
    )

    assert result["returned_count"] == 1
    assert result["truncated"] is True
    assert auth.call_count == calls.call_count == 1
    assert dict(calls.calls[0].request.url.params) == {
        "from": "07/01/2026",
        "to": "07/31/2026",
    }


@pytest.mark.asyncio
async def test_get_call_message_makes_a_mocked_round_trip() -> None:
    result, _, calls, _ = await _call_tool("get_call_message", {"call_id": "4471957"})

    assert result["found"] is True
    assert result["message"]["caller"] == "Example Caller 2"
    assert calls.call_count == 1


@pytest.mark.asyncio
async def test_search_call_messages_makes_a_mocked_round_trip() -> None:
    result, _, calls, _ = await _call_tool("search_call_messages", {"query": "example comp"})

    assert [item["callId"] for item in result["items"]] == ["4471902"]
    assert calls.call_count == 1


@pytest.mark.asyncio
async def test_list_employee_call_messages_makes_a_mocked_round_trip() -> None:
    result, _, calls, _ = await _call_tool(
        "list_employee_call_messages", {"employee": "example employee 1"}
    )

    assert [item["callId"] for item in result["items"]] == ["4471902"]
    assert calls.call_count == 1


@pytest.mark.asyncio
async def test_list_call_messages_by_action_makes_a_mocked_round_trip() -> None:
    result, _, calls, _ = await _call_tool("list_call_messages_by_action", {"action_taken": "sms"})

    assert [item["callId"] for item in result["items"]] == ["4471957"]
    assert calls.call_count == 1


@pytest.mark.asyncio
async def test_list_live_chat_logs_makes_a_mocked_round_trip() -> None:
    result, _, _, chats = await _call_tool(
        "list_live_chat_logs",
        {"start_date": "07/01/2026", "end_date": "07/31/2026"},
    )

    assert result["returned_count"] == 2
    assert "warning" not in result
    assert chats.call_count == 1
    assert dict(chats.calls[0].request.url.params) == {
        "startTime": "07/01/2026",
        "endTime": "07/31/2026",
    }


@pytest.mark.asyncio
async def test_search_live_chat_logs_makes_a_mocked_round_trip() -> None:
    result, _, _, chats = await _call_tool("search_live_chat_logs", {"query": "divorce"})

    assert [item["email"] for item in result["items"]] == ["caller-1@example.com"]
    assert chats.call_count == 1


@pytest.mark.asyncio
async def test_list_marketing_attributed_chats_makes_a_mocked_round_trip() -> None:
    result, _, _, chats = await _call_tool(
        "list_marketing_attributed_chats", {"utm_source": "google", "utm_medium": "cpc"}
    )

    assert [item["email"] for item in result["items"]] == ["caller-1@example.com"]
    assert chats.call_count == 1


@pytest.mark.asyncio
async def test_list_chats_by_contact_makes_a_mocked_round_trip() -> None:
    result, _, _, chats = await _call_tool(
        "list_chats_by_contact", {"email": "caller-2@example.com"}
    )

    assert [item["name"] for item in result["items"]] == ["Example Caller 2"]
    assert chats.call_count == 1


@pytest.mark.asyncio
async def test_summarize_intake_activity_makes_two_mocked_round_trips() -> None:
    result, auth, calls, chats = await _call_tool(
        "summarize_intake_activity",
        {"start_date": "07/01/2026", "end_date": "07/31/2026"},
    )

    assert result["totals"] == {
        "call_messages": 2,
        "live_chats": 2,
        "all_intake_records": 4,
    }
    assert result["calls_by_employee"] == {"Example Employee 1": 1, "Example Employee 2": 1}
    assert result["chats_by_tag"]["family-law"] == 1
    assert result["utm_attribution"]["by_source"] == {"Google": 1}
    assert auth.call_count == calls.call_count == chats.call_count == 1


@pytest.mark.asyncio
async def test_server_discovers_protocol_revision_2026_07_28() -> None:
    assert LATEST_PROTOCOL_VERSION == PROTOCOL_REVISION
    assert PROTOCOL_REVISION in MODERN_PROTOCOL_VERSIONS

    async with Client(mcp, mode="auto", cache=None) as client:
        assert client.session.protocol_version == PROTOCOL_REVISION
        assert client.session.discover_result is not None
        assert client.session.discover_result.supported_versions == [PROTOCOL_REVISION]
        tools = await client.list_tools()

    assert len(tools.tools) == 10


@pytest.mark.asyncio
async def test_tool_catalog_is_read_only_described_and_structured() -> None:
    async with Client(mcp, mode=PROTOCOL_REVISION, cache=None) as client:
        listing = await client.list_tools()

    assert {tool.name for tool in listing.tools} == {
        "get_call_message",
        "list_call_messages",
        "list_call_messages_by_action",
        "list_chats_by_contact",
        "list_employee_call_messages",
        "list_live_chat_logs",
        "list_marketing_attributed_chats",
        "search_call_messages",
        "search_live_chat_logs",
        "summarize_intake_activity",
    }
    for tool in listing.tools:
        assert tool.description
        assert "\n" not in tool.description
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.output_schema is not None
        for parameter in tool.input_schema.get("properties", {}).values():
            assert parameter.get("description")
