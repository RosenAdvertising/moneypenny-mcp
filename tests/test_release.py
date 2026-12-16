"""Cross-check public setup, examples and fixture answers against discovery."""

import ast
import json
import re
import tomllib
from pathlib import Path
from xml.etree import ElementTree

from moneypenny_mcp import __version__

CONTRACT = {"READ_POST_ALLOWLIST": {"/auth/token"}}
ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()
VENDOR = "moneypenny"


def test_setup_and_versions():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    registry = json.loads((ROOT / "server.json").read_text())
    (package,) = registry["packages"]
    assert registry["name"] == "io.github.rosenadvertising/" + project["name"]
    assert package["identifier"] == project["name"]
    assert package["transport"] == {"type": "stdio"}
    assert registry["version"] == package["version"] == project["version"] == __version__
    assert __version__ in (ROOT / "CHANGELOG.md").read_text()
    variables = {item["name"] for item in package["environmentVariables"]}
    example = (ROOT / ".env.example").read_text()
    assert variables == set(re.findall(r"^([A-Z_]+)=", example, re.M))
    assert variables == set(re.findall(r"^\| `([A-Z_]+)` \|", README, re.M))
    required = {item["name"] for item in package["environmentVariables"] if item["isRequired"]}
    assert required and all(
        item["isSecret"] for item in package["environmentVariables"] if item["isRequired"]
    )
    config = README.split("## Connect a client")[1].split("## Verify")[0]
    desktop, cursor = [
        json.loads(text)["mcpServers"][VENDOR]
        for text in re.findall(r"```json\n(.*?)```", config, re.S)
    ]
    codex = tomllib.loads(config.split("```toml")[1].split("```")[0])["mcp_servers"][VENDOR]
    assert desktop == cursor
    assert desktop["command"] == codex["command"] == "uv"
    assert desktop["args"] == codex["args"]
    assert desktop["args"][-1] in project["scripts"]
    assert required <= desktop["env"].keys() == set(codex["env_vars"])


async def test_public_catalog_and_worked_read(gold_adapter):
    async with gold_adapter(CONTRACT) as app:
        tools = (await app.client.list_tools()).tools
        prompts = (await app.client.list_prompts()).prompts
        resources = (await app.client.list_resources()).resources
        assert app.server.version == __version__
        names = {tool.name for tool in tools}
        assert names == app.metadata.keys()
        assert app.tool_samples.keys() == {t.name for t in tools if t.annotations.read_only_hint}
        assert app.prompt_samples.keys() == {p.name for p in prompts}
        for tool in tools:
            assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tool.name)
            assert tool.title and "_" not in tool.title
            assert "confirm" not in tool.input_schema["properties"]
            assert tool.annotations.read_only_hint is True
            assert tool.annotations.destructive_hint is False
            assert tool.annotations.idempotent_hint is True
            assert tool.annotations.open_world_hint is True
        for section, actual in [
            ("tools", names),
            ("prompts", {p.name for p in prompts}),
            ("resources", {str(r.uri) for r in resources}),
        ]:
            block = README.split(f"<!-- {section} -->")[1].split(f"<!-- /{section} -->")[0]
            assert sorted(re.findall(r"^\| `([^`]+)` \|", block, re.M)) == sorted(actual)
        assert all(r.name and r.title and r.description for r in resources)
        guide = await app.client.read_resource(VENDOR + "://guide/workflows")
        alias = await app.client.read_resource(VENDOR + "://reference/workflows")
        assert alias.contents[0].text == guide.contents[0].text
        assert not app.mutations and not app.reads

        call = ast.parse(README.split("```python\n")[1].split("```")[0], mode="eval").body
        assert isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        assert call.func.id in app.tool_samples
        args = {arg.arg: ast.literal_eval(arg.value) for arg in call.keywords}
        expected = json.loads(README.split("```json")[1].split("```")[0])
        result = await app.client.call_tool(call.func.id, args)
        assert not result.is_error and app.reads and not app.mutations
        output = result.structured_content
        output["items"] = [{"callId": row["callId"]} for row in output["items"]]
        assert output == expected


async def test_offline_scenarios(gold_adapter):
    xml = (ROOT / "evals/scenarios.xml").read_text(encoding="utf-8")
    if "<!DOCTYPE" in xml:
        raise ValueError("Scenario fixtures must not declare a DTD")
    cases = ElementTree.XML(xml)
    assert len({case.findtext("question") for case in cases}) == len(cases) == 10
    observed = {}
    async with gold_adapter(CONTRACT) as app:
        for name, args in app.tool_samples.items():
            result = await app.client.call_tool(name, args)
            assert not result.is_error
            observed[name] = result.structured_content
        assert not app.mutations
    answers = [
        observed["list_call_messages"]["matched_count"],
        observed["get_call_message"]["message"]["employee"],
        observed["search_call_messages"]["items"][0]["callId"],
        observed["list_employee_call_messages"]["items"][0]["actionTaken"],
        observed["list_call_messages_by_action"]["items"][0]["callId"],
        observed["list_live_chat_logs"]["returned_count"],
        observed["search_live_chat_logs"]["items"][0]["tags"][0],
        observed["list_marketing_attributed_chats"]["items"][0]["utM_Medium"],
        observed["list_chats_by_contact"]["items"][0]["entryUrl"],
        observed["summarize_intake_activity"]["totals"]["all_intake_records"],
    ]
    assert [str(answer) for answer in answers] == [case.findtext("answer") for case in cases]


async def test_input_errors_never_echo_sensitive_values(gold_adapter, caplog):
    marker = "synthetic-private-value"
    async with gold_adapter(CONTRACT) as app:
        for name, args in [
            ("list_call_messages", {"limit": marker}),
            ("list_call_messages", {"from_date": marker}),
            ("list_chats_by_contact", {}),
        ]:
            result = await app.client.call_tool(name, args)
            block = result.content[0]
            assert block.type == "text"
            assert result.is_error and block.text.startswith("VALIDATION_ERROR:")
            assert marker not in result.model_dump_json()
        assert not app.reads and not app.mutations
    assert marker not in caplog.text
