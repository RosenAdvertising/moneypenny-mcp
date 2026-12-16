"""Offline MCP transport and discovery regressions."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from mcp import Client
from mcp_types.version import LATEST_PROTOCOL_VERSION, MODERN_PROTOCOL_VERSIONS
from test_server import CALLS, _token_response

from moneypenny_mcp import __version__, server
from moneypenny_mcp.config import Settings

PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSION = "2025-11-25"
PROTOCOL_VERSION_META_KEY = "io.modelcontextprotocol/protocolVersion"
CLIENT_CAPABILITIES_META_KEY = "io.modelcontextprotocol/clientCapabilities"
CLIENT_INFO_META_KEY = "io.modelcontextprotocol/clientInfo"
SERVER_INFO_META_KEY = "io.modelcontextprotocol/serverInfo"


@pytest.fixture(autouse=True)
def http_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for suffix in ("TRANSPORT", "HOST", "ALLOWED_HOSTS", "ALLOWED_ORIGINS"):
        monkeypatch.delenv(f"MONEYPENNY_MCP_{suffix}", raising=False)
    monkeypatch.delenv("PORT", raising=False)


def _modern_request(
    method: str,
    params: dict[str, Any] | None = None,
    *,
    protocol_version: str = PROTOCOL_VERSION,
    request_id: int = 1,
    client_name: str = "moneypenny-spec-test",
) -> tuple[dict[str, str], dict[str, Any]]:
    request_params = dict(params or {})
    request_params["_meta"] = {
        PROTOCOL_VERSION_META_KEY: protocol_version,
        CLIENT_CAPABILITIES_META_KEY: {},
        CLIENT_INFO_META_KEY: {"name": client_name, "version": "0"},
    }
    headers = {
        "accept": "application/json, text/event-stream",
        "content-type": "application/json",
        "mcp-protocol-version": protocol_version,
        "mcp-method": method,
    }
    if method in ("tools/call", "prompts/get"):
        headers["mcp-name"] = str(request_params["name"])
    elif method == "resources/read":
        headers["mcp-name"] = str(request_params["uri"])
    return headers, {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": request_params,
    }


async def _post_modern(
    method: str,
    params: dict[str, Any] | None = None,
    *,
    protocol_version: str = PROTOCOL_VERSION,
    header_overrides: dict[str, str] | None = None,
) -> httpx.Response:
    app = server.create_serve_app()
    headers, body = _modern_request(method, params, protocol_version=protocol_version)
    headers.update(header_overrides or {})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8080"
        ) as client:
            return await client.post("/mcp", headers=headers, json=body)


def _result(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    if response.headers["content-type"].startswith("text/event-stream"):
        payload = json.loads(
            next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
        )
    else:
        payload = response.json()
    assert payload["jsonrpc"] == "2.0"
    return payload["result"]


def test_sdk_pins_the_2026_revision() -> None:
    assert LATEST_PROTOCOL_VERSION == PROTOCOL_VERSION
    assert MODERN_PROTOCOL_VERSIONS == (PROTOCOL_VERSION,)


async def test_modern_discovery_is_sessionless_and_identifies_server() -> None:
    response = await _post_modern("server/discover")
    result = _result(response)
    assert "mcp-session-id" not in response.headers
    assert result["supportedVersions"] == [PROTOCOL_VERSION]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 0
    assert result["cacheScope"] == "private"
    assert result["capabilities"] == server.mcp._lowlevel_server.get_capabilities(
        protocol_version=PROTOCOL_VERSION
    ).model_dump(by_alias=True, exclude_none=True)
    identity = result["_meta"][SERVER_INFO_META_KEY]
    assert identity["name"] == "moneypenny-mcp"
    assert identity["title"] == "Moneypenny"
    assert identity["version"] == __version__


async def test_client_negotiates_modern_and_keeps_legacy_compatibility() -> None:
    async with Client(server.mcp, cache=None) as modern:
        assert modern.protocol_version == PROTOCOL_VERSION
    async with Client(server.mcp, mode="legacy", cache=None) as legacy:
        assert legacy.protocol_version == LEGACY_PROTOCOL_VERSION


async def test_legacy_http_initialize_and_listing_remain_sessionless() -> None:
    app = server.create_serve_app()
    headers = {
        "accept": "application/json, text/event-stream",
        "mcp-protocol-version": LEGACY_PROTOCOL_VERSION,
    }
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8080"
        ) as client:
            initialized = await client.post(
                "/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": LEGACY_PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "legacy-http-test", "version": "0"},
                    },
                },
            )
            assert _result(initialized)["protocolVersion"] == LEGACY_PROTOCOL_VERSION
            listing = await client.post(
                "/mcp",
                headers=headers,
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            assert len(_result(listing)["tools"]) == 10
    assert "mcp-session-id" not in initialized.headers
    assert "mcp-session-id" not in listing.headers


async def test_cacheable_results_are_complete_private_and_deterministic() -> None:
    methods = (
        "tools/list",
        "tools/list",
        "prompts/list",
        "resources/list",
        "resources/templates/list",
    )
    results = [_result(await _post_modern(method)) for method in methods]
    for result in results:
        assert result["resultType"] == "complete"
        assert result["ttlMs"] == 0
        assert result["cacheScope"] == "private"
    first_tools, second_tools, prompts, resources, templates = results
    assert first_tools["tools"] == second_tools["tools"]
    assert len(first_tools["tools"]) == 10
    for tool in first_tools["tools"]:
        assert tool["inputSchema"]["type"] == "object"
        assert tool["annotations"] == {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        }
    assert len(prompts["prompts"]) == 3
    assert len(resources["resources"]) == 4
    assert templates["resourceTemplates"] == []


@respx.mock
async def test_modern_tool_results_are_structured_and_complete() -> None:
    config = Settings.from_env()
    respx.post(config.auth_url).mock(return_value=_token_response())
    respx.get(config.call_messages_url).mock(return_value=httpx.Response(200, json=CALLS))
    result = _result(
        await _post_modern("tools/call", {"name": "list_call_messages", "arguments": {}})
    )
    assert result["isError"] is False
    assert result["resultType"] == "complete"
    assert result["structuredContent"]["items"] == CALLS
    assert "4471902" in result["content"][0]["text"]


@pytest.mark.parametrize(
    ("method", "params", "headers"),
    [
        ("tools/list", None, {"mcp-method": "resources/list"}),
        (
            "tools/call",
            {"name": "list_call_messages", "arguments": {}},
            {"mcp-name": "get_call_message"},
        ),
    ],
)
async def test_modern_http_rejects_routing_header_mismatches(method, params, headers) -> None:
    response = await _post_modern(method, params, header_overrides=headers)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020


async def test_modern_http_rejects_unsupported_versions_and_unknown_methods() -> None:
    unsupported = await _post_modern("tools/list", protocol_version="2099-01-01")
    assert unsupported.status_code == 400
    assert unsupported.json()["error"] == {
        "code": -32022,
        "message": "Unsupported protocol version",
        "data": {"supported": [PROTOCOL_VERSION], "requested": "2099-01-01"},
    }
    unknown = await _post_modern("example/unknown")
    assert unknown.status_code == 404
    assert unknown.json()["error"] == {
        "code": -32601,
        "message": "Method not found",
        "data": "example/unknown",
    }


async def test_unknown_tool_stays_an_is_error_result() -> None:
    result = _result(await _post_modern("tools/call", {"name": "does_not_exist", "arguments": {}}))
    assert result["isError"] is True
