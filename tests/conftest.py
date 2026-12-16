from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from mcp import Client

from moneypenny_mcp.client import MoneypennyClient
from moneypenny_mcp.config import Settings
from moneypenny_mcp.server import mcp
from moneypenny_mcp.workflows import TOOL_METADATA


@pytest.fixture(autouse=True)
def moneypenny_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONEYPENNY_USERNAME", "billing@example.test")
    monkeypatch.setenv("MONEYPENNY_PASSWORD", "test-password")


@pytest.fixture
def gold_adapter():
    """Exercise the production server and both HTTP endpoints without external I/O."""
    from test_server import CALLS, CHATS, _token_response

    @asynccontextmanager
    async def connect(contract):
        mutations = []
        reads = []
        failure = None
        settings = Settings.from_env()

        def respond(request: httpx.Request) -> httpx.Response:
            url = str(request.url.copy_with(query=None))
            if request.method == "POST" and url == settings.auth_url:
                assert request.url.path in contract["READ_POST_ALLOWLIST"]
                return _token_response()
            if request.method != "GET":
                mutations.append((request.method, request.url.path))
                raise AssertionError("Unexpected vendor write")
            reads.append(request.url.path)
            assert url in {settings.call_messages_url, settings.live_chat_logs_url}
            if failure:
                code, marker = failure
                if code == "TIMEOUT":
                    raise httpx.ReadTimeout(marker)
                return httpx.Response(
                    STATUS[code], headers={"Retry-After": "0"}, json={"message": marker}
                )
            return httpx.Response(200, json=CALLS if url == settings.call_messages_url else CHATS)

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            vendor = MoneypennyClient(settings, http_client=http)
            with patch("moneypenny_mcp.server.MoneypennyClient", return_value=vendor):
                async with Client(mcp, cache=None) as session:

                    async def error_probe(code, marker):
                        nonlocal failure
                        before = len(reads)
                        failure = (code, marker)
                        try:
                            result = await session.call_tool("list_call_messages", {})
                        finally:
                            failure = None
                        assert result.is_error and len(reads) > before and not mutations
                        block = result.content[0]
                        assert block.type == "text"
                        return block.text

                    yield SimpleNamespace(
                        server=mcp,
                        client=session,
                        mutations=mutations,
                        reads=reads,
                        metadata=TOOL_METADATA,
                        error_probe=error_probe,
                        prompt_samples={
                            name: {"day": "2026-07-12"}
                            for name in ("triage_calls", "review_attribution", "prepare_handoff")
                        },
                        tool_samples={
                            "list_call_messages": {"limit": 1},
                            "get_call_message": {"call_id": "4471902"},
                            "search_call_messages": {"query": "contract"},
                            "list_call_messages_by_action": {"action_taken": "SMS"},
                            "list_employee_call_messages": {"employee": "Example Employee 1"},
                            "list_live_chat_logs": {
                                "start_date": "07/12/2026",
                                "end_date": "07/13/2026",
                            },
                            "search_live_chat_logs": {"query": "lease"},
                            "list_marketing_attributed_chats": {"utm_source": "Google"},
                            "list_chats_by_contact": {"email": "caller-1@example.com"},
                            "summarize_intake_activity": {},
                        },
                        stdio="moneypenny_mcp.server:main",
                        stdio_env={
                            "MONEYPENNY_USERNAME": "fixture@example.com",
                            "MONEYPENNY_PASSWORD": "fixture-password",
                        },
                    )

    return connect


STATUS = {
    "AUTH_FAILED": 401,
    "PERMISSION_DENIED": 403,
    "NOT_FOUND": 404,
    "VALIDATION_ERROR": 422,
    "RATE_LIMITED": 429,
    "UPSTREAM_ERROR": 503,
    "UNSUPPORTED": 405,
}
