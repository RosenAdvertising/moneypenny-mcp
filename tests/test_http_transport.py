"""Offline integration checks for the optional Streamable HTTP entry point."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import import_module, metadata
from ipaddress import IPv4Address
from pathlib import Path
from socket import INADDR_ANY
from typing import Any

import httpx
import pytest
import respx
from mcp import Client, StdioServerParameters
from test_server import CALLS, _token_response
from test_spec_2026_07_28 import (
    PROTOCOL_VERSION,
    SERVER_INFO_META_KEY,
    _modern_request,
    _post_modern,
    _result,
)
from test_spec_2026_07_28 import http_defaults as http_defaults

from moneypenny_mcp import server
from moneypenny_mcp.config import Settings


@asynccontextmanager
async def _http_client() -> AsyncIterator[httpx.AsyncClient]:
    app = server.create_serve_app()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8080"
        ) as client:
            yield client


async def test_http_tool_names_and_schemas_equal_stdio() -> None:
    headers, body = _modern_request("tools/list")
    async with _http_client() as client:
        result = _result(await client.post("/mcp", headers=headers, json=body))
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "moneypenny_mcp"],
        cwd=Path(__file__).resolve().parents[1],
        env={
            "MONEYPENNY_MCP_TRANSPORT": "stdio",
            "MONEYPENNY_USERNAME": "billing@example.test",
            "MONEYPENNY_PASSWORD": "test-password",
        },
    )
    async with Client(params, mode=PROTOCOL_VERSION, cache=None) as stdio:
        listing = await stdio.list_tools()
    assert {tool["name"]: tool["inputSchema"] for tool in result["tools"]} == {
        tool.name: tool.input_schema for tool in listing.tools
    }


async def test_http_discovery_reports_modern_version_and_package_version() -> None:
    result = _result(await _post_modern("server/discover"))
    assert PROTOCOL_VERSION in result["supportedVersions"]
    assert result["_meta"][SERVER_INFO_META_KEY]["version"]


@respx.mock
async def test_http_read_tool_matches_normal_result_and_uses_env_credentials() -> None:
    config = Settings.from_env()
    auth = respx.post(config.auth_url).mock(return_value=_token_response())
    calls = respx.get(config.call_messages_url).mock(return_value=httpx.Response(200, json=CALLS))
    headers, body = _modern_request("tools/call", {"name": "list_call_messages", "arguments": {}})
    headers["Authorization"] = "Bearer fixture-request-value"
    async with _http_client() as client:
        response = await client.post("/mcp", headers=headers, json=body)
    result = _result(response)
    assert result["isError"] is False
    async with Client(server.mcp, cache=None) as stdio_server:
        normal_result = await stdio_server.call_tool("list_call_messages", {})
    assert result["structuredContent"] == normal_result.structured_content
    assert json.loads(auth.calls[0].request.content) == {
        "username": config.username,
        "password": config.password,
    }
    assert calls.calls[0].request.headers["Authorization"] == "Bearer fixture-tool-token"
    assert "mcp-session-id" not in response.headers


@respx.mock
async def test_concurrent_requests_have_separate_contexts_and_one_lifespan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients: list[server.MoneypennyClient] = []
    sessions: list[Any] = []
    closed: list[server.MoneypennyClient] = []
    real_client = server.MoneypennyClient
    real_context_client = server._client

    class TrackedClient(real_client):
        def __init__(self, settings: Settings) -> None:
            super().__init__(settings)
            clients.append(self)

        async def aclose(self) -> None:
            await super().aclose()
            closed.append(self)

    def record_context(ctx):
        sessions.append(ctx.request_context.session)
        return real_context_client(ctx)

    monkeypatch.setattr(server, "MoneypennyClient", TrackedClient)
    monkeypatch.setattr(server, "_client", record_context)
    config = Settings.from_env()

    async def delayed_token(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)
        return _token_response()

    auth = respx.post(config.auth_url).mock(side_effect=delayed_token)
    calls = respx.get(config.call_messages_url).mock(return_value=httpx.Response(200, json=CALLS))
    app = server.create_serve_app()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8080"
        ) as client:
            requests = [
                _modern_request(
                    "tools/call",
                    {"name": "get_call_message", "arguments": {"call_id": call_id}},
                    request_id=index,
                    client_name=f"independent-client-{index}",
                )
                for index, call_id in enumerate(("4471902", "4471957"), start=1)
            ]
            responses = await asyncio.gather(
                *(client.post("/mcp", headers=headers, json=body) for headers, body in requests)
            )
        assert len(clients) == 1
        assert closed == []
        assert len(sessions) == 2
        assert sessions[0] is not sessions[1]
        assert [response.json()["id"] for response in responses] == [1, 2]
        assert all("mcp-session-id" not in response.headers for response in responses)
        assert [
            _result(response)["structuredContent"]["message"]["callId"] for response in responses
        ] == ["4471902", "4471957"]
        assert auth.call_count == 1
        assert calls.call_count == 2
    assert closed == clients
    assert clients[0]._http.is_closed


def test_default_transport_still_runs_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    assert server._requested_transport() == "stdio"
    server.main()
    assert calls == [{"transport": "stdio"}]


def test_transport_selection_trims_and_lowercases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_TRANSPORT", " STREAMABLE-HTTP ")
    started: list[bool] = []

    async def serve() -> None:
        started.append(True)

    monkeypatch.setattr(server, "_serve_streamable_http", serve)
    server.main()
    assert started == [True]
    monkeypatch.setenv("MONEYPENNY_MCP_TRANSPORT", " ")
    assert server._requested_transport() == "stdio"


def test_empty_transport_selects_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setenv("MONEYPENNY_MCP_TRANSPORT", "")
    assert server._requested_transport() == "stdio"
    server.main()
    assert calls == [{"transport": "stdio"}]
    monkeypatch.setenv("MONEYPENNY_MCP_TRANSPORT", " \t ")
    assert server._requested_transport() == "stdio"


def test_unknown_transport_exits_with_supported_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_TRANSPORT", "bogus")
    with pytest.raises(
        SystemExit, match=r"MONEYPENNY_MCP_TRANSPORT.*stdio.*streamable-http"
    ) as error:
        server.main()
    assert "bogus" not in str(error.value)


def test_host_and_port_defaults_and_invalid_port(monkeypatch: pytest.MonkeyPatch) -> None:
    assert server._host() == "127.0.0.1"
    assert server._port() == 8080
    monkeypatch.setenv("MONEYPENNY_MCP_HOST", " localhost ")
    monkeypatch.setenv("PORT", " 9090 ")
    assert server._host() == "localhost"
    assert server._port() == 9090
    monkeypatch.setenv("PORT", "invalid")
    with pytest.raises(SystemExit, match="PORT must be an integer"):
        server._port()


@pytest.mark.parametrize("host", ["", "   ", "\t"])
def test_empty_host_defaults_to_loopback(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_HOST", host)
    assert server._host() == "127.0.0.1"


def test_localhost_spelling_is_non_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_HOST", "LOCALHOST")
    assert server._host() == "LOCALHOST"
    with pytest.raises(SystemExit, match="MONEYPENNY_MCP_ALLOWED_HOSTS"):
        server.create_serve_app()


def test_server_import_survives_missing_distribution_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Import the package and server afresh without installed distribution metadata."""

    def missing_version(name: str) -> str:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "version", missing_version)
    monkeypatch.delitem(sys.modules, "moneypenny_mcp.server")
    monkeypatch.delitem(sys.modules, "moneypenny_mcp")
    imported = import_module("moneypenny_mcp.server")
    assert imported.mcp.version == server.mcp.version


@pytest.mark.parametrize(
    "host", [str(IPv4Address(INADDR_ANY)), "::", "192.0.2.1", "http.example.test"]
)
@pytest.mark.parametrize("allowed_hosts", [None, " , , "])
def test_non_loopback_requires_allowed_hosts(monkeypatch, host, allowed_hosts) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_HOST", host)
    if allowed_hosts is not None:
        monkeypatch.setenv("MONEYPENNY_MCP_ALLOWED_HOSTS", allowed_hosts)
    with pytest.raises(SystemExit, match="MONEYPENNY_MCP_ALLOWED_HOSTS"):
        server.create_serve_app()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
async def test_loopback_uses_sdk_host_and_origin_protection(monkeypatch, host) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_HOST", host)
    assert server._transport_security() is None
    bad_host = await _post_modern("tools/list", header_overrides={"host": "evil.example"})
    assert bad_host.status_code == 421
    bad_origin = await _post_modern(
        "tools/list", header_overrides={"origin": "https://evil.example"}
    )
    assert bad_origin.status_code == 403


async def test_explicit_host_and_origin_allowlists_are_enforced(monkeypatch) -> None:
    monkeypatch.setenv("MONEYPENNY_MCP_HOST", "192.0.2.1")
    monkeypatch.setenv("MONEYPENNY_MCP_ALLOWED_HOSTS", " example.test:8080, , other.test:*, ")
    monkeypatch.setenv("MONEYPENNY_MCP_ALLOWED_ORIGINS", " https://client.example, , ")
    settings = server._transport_security()
    assert settings is not None
    assert settings.enable_dns_rebinding_protection is True
    assert settings.allowed_hosts == ["example.test:8080", "other.test:*"]
    assert settings.allowed_origins == ["https://client.example"]
    good = {"host": "example.test:8080", "origin": "https://client.example"}
    _result(await _post_modern("tools/list", header_overrides=good))
    bad_host = await _post_modern("tools/list", header_overrides={**good, "host": "evil.example"})
    assert bad_host.status_code == 421
    bad_origin = await _post_modern(
        "tools/list", header_overrides={**good, "origin": "https://evil.example"}
    )
    assert bad_origin.status_code == 403
    monkeypatch.delenv("MONEYPENNY_MCP_ALLOWED_ORIGINS")
    _result(await _post_modern("tools/list", header_overrides={"host": good["host"]}))
    assert (await _post_modern("tools/list", header_overrides=good)).status_code == 403


@pytest.mark.parametrize("method", ["GET", "DELETE"])
async def test_get_and_delete_are_not_allowed(method) -> None:
    headers = {"mcp-protocol-version": PROTOCOL_VERSION}
    async with _http_client() as client:
        response = await client.request(method, "/mcp", headers=headers)
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"


async def test_client_disconnect_cancels_running_read_tool(monkeypatch) -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocking_read(self, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(server.MoneypennyClient, "fetch_call_messages", blocking_read)
    headers, body = _modern_request("tools/call", {"name": "list_call_messages", "arguments": {}})
    wire = json.dumps(body).encode()
    messages: list[dict[str, Any]] = []
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": wire, "more_body": False}
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    app = server.create_serve_app()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/mcp",
        "raw_path": b"/mcp",
        "query_string": b"",
        "root_path": "",
        "server": ("127.0.0.1", 8080),
        "client": ("127.0.0.1", 12345),
        "headers": [
            (key.encode(), value.encode())
            for key, value in {**headers, "host": "127.0.0.1:8080"}.items()
        ],
    }
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(app(scope, receive, send), timeout=5)
    assert started.is_set()
    assert cancelled.is_set()
    assert not any(message.get("type") == "http.response.body" for message in messages)
