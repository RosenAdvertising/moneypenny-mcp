"""Map SDK and HTTP failures to public errors without disclosing inputs or responses."""

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from moneypenny_mcp.client import DateError, MoneypennyAPIError

MESSAGES = {
    "AUTH_FAILED": "Authentication failed. Check the UK account credentials.",
    "PERMISSION_DENIED": "Access was denied. Ask the account administrator to check permissions.",
    "NOT_FOUND": "The requested data was not found. Check the date range with list_call_messages.",
    "VALIDATION_ERROR": "The input was rejected. Check the date range and limit.",
    "RATE_LIMITED": "The request limit was reached. Wait at least 30 seconds before another read.",
    "UPSTREAM_ERROR": "Moneypenny did not return a usable response. Retry the read later.",
    "TIMEOUT": "Moneypenny did not respond in time. Retry a narrower date range.",
    "UNSUPPORTED": "This operation is unavailable. Check the supported tools in capabilities.",
}
STATUS_CODES = {
    400: "VALIDATION_ERROR",
    401: "AUTH_FAILED",
    403: "PERMISSION_DENIED",
    404: "NOT_FOUND",
    405: "UNSUPPORTED",
    408: "TIMEOUT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    501: "UNSUPPORTED",
    504: "TIMEOUT",
}


class InvalidInput(ToolError):
    """Only static, caller-safe guidance may be passed to this exception."""


def public_error(error: ToolError) -> str:
    # The SDK chains argument validation and tool exceptions to ToolError.
    cause = error.__cause__
    if isinstance(cause, InvalidInput):
        return f"VALIDATION_ERROR: {cause}"
    if isinstance(cause, DateError):
        return f"VALIDATION_ERROR: {cause}. Check the calendar dates and try again."
    code = "UPSTREAM_ERROR"
    if isinstance(cause, MoneypennyAPIError):
        if cause.timed_out:
            code = "TIMEOUT"
        elif cause.status_code is not None:
            code = STATUS_CODES.get(cause.status_code, code)
        if code == "RATE_LIMITED":
            retry = "after automatic retries" if cause.retried else "without an automatic retry"
            return f"RATE_LIMITED: Request limited {retry}. Wait at least 30 seconds."
    elif cause is None and str(error).startswith("Unknown tool:"):
        code = "UNSUPPORTED"
    return f"{code}: {MESSAGES[code]}"


class RedactingServer(MCPServer):
    """Sanitize errors before the SDK can log them or include them in a tool result."""

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc.__cause__, ValidationError):
                # Never echo a rejected argument, unknown key or nested identifier.
                field = exc.__cause__.errors(include_input=False)[0]["loc"][:1]
                tools = await self.list_tools()
                schema = next(t.input_schema for t in tools if t.name == name)
                parameter = field[0] if field and field[0] in schema["properties"] else "arguments"
                raise ToolError(
                    f"VALIDATION_ERROR: Invalid {parameter}. Check the tool input schema."
                ) from None
            raise ToolError(public_error(exc)) from None
