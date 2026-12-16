<p align="center"><a href="https://rosenadvertising.com/datalink/?utm_source=github&utm_medium=readme-banner&utm_campaign=moneypenny-mcp"><img src="https://image.rosenadvertising.com/datalink/readme-banner-v2.png" alt="DataLink by Rosen Advertising. Ask about hosting." width="100%"></a></p>

# Moneypenny MCP server

This Model Context Protocol (MCP) server helps intake teams review UK Moneypenny activity.

List one call message from July 2026. Dates use the US `MM/DD/YYYY` format even for this UK service, so `07/01/2026` is 1 July 2026 and `07/31/2026` is 31 July 2026.

MCP tool call (your MCP client sends this; it isn't a standalone Python script)

```python
list_call_messages(from_date="07/01/2026", to_date="07/31/2026", limit=1)
```

Example response excerpt

```json
{
  "items": [
    {
      "callId": "4471902"
    }
  ],
  "returned_count": 1,
  "matched_count": 2,
  "fetched_count": 2,
  "limit": 1,
  "truncated": true
}
```

The server keeps the order in which Moneypenny returns rows, so `limit=1` gives the first row in that order, not necessarily the earliest call in July. The excerpt trims that message to its `callId`. `truncated: true` means more messages matched than `limit` allowed. Raise `limit` or narrow the dates to see the rest.

## What it does

- Find a call by ID or review messages by employee and recorded action.
- Search live chats for a phrase or match contact information locally.
- Compare call and chat volume with campaign attribution.

## Scope and limits

**10 read-only tools** · **3 prompts** · **4 resources**

The server is read-only. It cannot reply, change records or receive webhooks. A UK billing account with access to the relevant services is required. US portal keys are unsupported. The [telephone guide](https://www.moneypenny.com/uk/resources/guides/integrating-moneypenny-with-an-api/) and [chat guide](https://www.moneypenny.com/uk/resources/guides/integrating-your-moneypenny-live-chat-with-an-api/) describe different data hosts. Despite its name, `test-api.moneypenny.com` can return private chat data.

Tools take `MM/DD/YYYY` dates. Calls accept `from_date` and `to_date`. Chats and summaries accept `start_date` and `end_date`. Without explicit dates, the chat window depends on the last request to Moneypenny. Prompts take a single `YYYY-MM-DD` day and convert it to `MM/DD/YYYY` for both date bounds.

Each endpoint returns an array with no next page. The server fetches the array before applying other filters and `limit` (default 50, maximum 100), so a smaller limit won't reduce the download from Moneypenny. A truncated result omits matches. Summaries count records in the returned arrays, and the same contact can appear more than once.

The quota is unknown. Authentication and data requests make up to three attempts on HTTP 429 and 5xx, with waits capped at 30 seconds. Transport failures stop the request.

The server targets MCP 2026-07-28, supports legacy 2025-11-25 clients and uses the Python MCP SDK `mcp>=2.3,<3`. It hasn't been tested with a live account.

## Install

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/). Clone the repository and install the locked dependencies.

```bash
git clone https://github.com/RosenAdvertising/moneypenny-mcp.git
cd moneypenny-mcp
uv sync --locked
cp -n .env.example .env && chmod 600 .env
```

Set the values from [.env.example](.env.example) in your private `.env` file or supply them through a secret manager. The server reads the process environment. Use `uv run --env-file` to load `.env`.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `MONEYPENNY_USERNAME` | Yes | — | UK billing account username from Moneypenny. |
| `MONEYPENNY_PASSWORD` | Yes | — | Password for that UK account. |
| `MONEYPENNY_MCP_TRANSPORT` | No | `stdio` | Choose stdio or streamable-http. |
| `MONEYPENNY_MCP_HOST` | No | `127.0.0.1` | HTTP bind address. |
| `PORT` | No | `8080` | HTTP port. |
| `MONEYPENNY_MCP_ALLOWED_HOSTS` | Off loopback | — | Comma-separated allowed Host values. The server won't start on a non-loopback `MONEYPENNY_MCP_HOST` without it. |
| `MONEYPENNY_MCP_ALLOWED_ORIGINS` | No | — | Comma-separated browser origins for non-loopback HTTP. |

## Connect a client

Replace `/absolute/path/to/moneypenny-mcp` with the absolute path to your checkout. Keep credentials out of client configuration files. For the private `.env` setup, use these settings in place of the `command`, `args`, `env` and `env_vars` fields in the templates below.

| Setting | Value |
| --- | --- |
| `command` | `"uv"` |
| `args` | `["run", "--locked", "--directory", "/absolute/path/to/moneypenny-mcp", "--env-file", "/absolute/path/to/moneypenny-mcp/.env", "moneypenny-mcp"]` |

The `env` and `env_vars` blocks show the variable names for a managed launcher. Omit them when using `.env` so placeholders cannot override your settings. Restart the client after saving changes.

### Claude Desktop

Merge this entry into `claude_desktop_config.json`.

```json
{
  "mcpServers": {
    "moneypenny": {
      "command": "uv",
      "args": [
        "run",
        "--locked",
        "--directory",
        "/absolute/path/to/moneypenny-mcp",
        "moneypenny-mcp"
      ],
      "env": {
        "MONEYPENNY_USERNAME": "<supplied at launch>",
        "MONEYPENNY_PASSWORD": "<supplied at launch>"
      }
    }
  }
}
```

### Claude Code

This command uses the private `.env` file.

```bash
claude mcp add --transport stdio moneypenny -- uv run --locked --directory "/absolute/path/to/moneypenny-mcp" --env-file "/absolute/path/to/moneypenny-mcp/.env" moneypenny-mcp
```

### Cursor

Add this to `~/.cursor/mcp.json` for your user account. Keep credentials out of the repository.

```json
{
  "mcpServers": {
    "moneypenny": {
      "command": "uv",
      "args": [
        "run",
        "--locked",
        "--directory",
        "/absolute/path/to/moneypenny-mcp",
        "moneypenny-mcp"
      ],
      "env": {
        "MONEYPENNY_USERNAME": "<supplied at launch>",
        "MONEYPENNY_PASSWORD": "<supplied at launch>"
      }
    }
  }
}
```

### Codex

Add this entry to `~/.codex/config.toml`. It forwards the listed variables from the parent process.

```toml
[mcp_servers.moneypenny]
command = "uv"
args = ["run", "--locked", "--directory", "/absolute/path/to/moneypenny-mcp", "moneypenny-mcp"]
env_vars = ["MONEYPENNY_USERNAME", "MONEYPENNY_PASSWORD"]
```

## Verify

Run these tests from the repository root to check stdio startup, discovery, prompts, resources, reads and error handling without connecting to Moneypenny.

```bash
uv run --locked pytest -q
```

## Tools

<!-- tools -->
| Tool | Effect | Result |
| --- | --- | --- |
| `list_call_messages` | Read | Telephone messages for the date window |
| `get_call_message` | Read | First local match for a call ID, plus a found flag |
| `search_call_messages` | Read | Matches across caller, company, number, employee or message |
| `list_employee_call_messages` | Read | Exact employee matches, ignoring case |
| `list_call_messages_by_action` | Read | Exact matches for actions such as SMS or Email |
| `list_live_chat_logs` | Read | Chat records with contact details and transcripts |
| `search_live_chat_logs` | Read | Matches across contact, transcript, page, variables or tags |
| `list_marketing_attributed_chats` | Read | Chats with attribution, optionally filtered by source, medium or term |
| `list_chats_by_contact` | Read | Chats matching supplied email, phone or name. Supply at least one |
| `summarize_intake_activity` | Read | Observed volumes by employee, action, tag and attribution |
<!-- /tools -->

## Prompts

<!-- prompts -->
| Prompt | Input | Outcome |
| --- | --- | --- |
| `triage_calls` | day (YYYY-MM-DD) | Callback queue by employee |
| `review_attribution` | day (YYYY-MM-DD) | Observed chat sources and gaps |
| `prepare_handoff` | day (YYYY-MM-DD) | Shift summary and urgent keyword matches |
<!-- /prompts -->

## Resources

<!-- resources -->
| Resource URI | Contents |
| --- | --- |
| `moneypenny://capabilities` | Available tools, prompts and resources in JSON |
| `moneypenny://guide/workflows` | Tool sequences and coverage limits |
| `moneypenny://reference/workflows` | Same workflow guide under the reference path |
| `moneypenny://reference/safety` | Credentials, privacy, retries and recovery steps |
<!-- /resources -->

## Safety

Set explicit dates to repeat a chat search over the same period. Messages can contain untrusted text and personal details. Share only the details your intake team needs.

**Read-only HTTP access exposes sensitive intake records.** Anyone who reaches the endpoint can read with the configured account. Stdio is the default. Optional stateless Streamable HTTP has no built-in authentication or TLS. Keep `127.0.0.1` or use a private network and an authenticating TLS proxy with timeouts. Host and Origin checks do not authenticate callers.

```bash
MONEYPENNY_MCP_TRANSPORT=streamable-http uv run --locked --env-file .env moneypenny-mcp
```

Connect locally at `http://127.0.0.1:8080/mcp`.

## Security and privacy

The server exchanges UK credentials at the Moneypenny token endpoint and keeps the token in memory. Call data comes from `api.moneypenny.com` and chats come from `test-api.moneypenny.com`. Both transports use the same process credentials. Caller identities, messages and chat transcripts are confidential. Tool errors omit URLs, credentials and raw API responses. Successful results may contain sensitive data. Limit what the client logs, how long it keeps records and which models can access them. See [SECURITY.md](SECURITY.md) for private reporting.

## Troubleshooting

- **Authentication failed** — Check the account credentials and permissions in the server environment. Restart after rotation.
- **Missing server** — Verify the absolute checkout path and that the client can launch `uv`.
- **Rate limited** — Wait at least 30 seconds before another read, or longer if Moneypenny requests it.
- **Unexpected token or invalid JSON** — Keep startup messages off stdout and validate the client configuration.
- **HTTP rejected** — Check the transport setting, port and exact allowed Host and Origin values. Use the `/mcp` path.

## Development

```bash
uv lock --check
uv run --locked pytest -q
uv run --locked ruff check .
```

Use fictional caller data in contributions. Review the [changelog](CHANGELOG.md) before upgrading.

## License

[MIT](LICENSE)

Built and maintained by [Rosen Advertising](https://rosenadvertising.com/).<br>
Ask about hosting with [DataLink](https://rosenadvertising.com/datalink/?utm_source=github&utm_medium=readme-footer&utm_campaign=moneypenny-mcp).
