"""Environment-only configuration for the Moneypenny MCP server."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_ATTEMPTS = 3
USERNAME_ENV, PASSWORD_ENV = "MONEYPENNY_USERNAME", "MONEYPENNY_PASSWORD"


class ConfigError(ValueError):
    """Raised when required server configuration is missing or invalid."""


@dataclass(frozen=True, slots=True)
class Settings:
    """Credentials and fixed vendor endpoints used by the HTTP client."""

    username: str = field(repr=False)
    password: str = field(repr=False)
    auth_url: str = "https://api.moneypenny.com/auth/token"
    call_messages_url: str = "https://api.moneypenny.com/clienttas/V2/Messages"
    live_chat_logs_url: str = "https://test-api.moneypenny.com/clientlivechat/V3/Log"
    timeout_seconds: float = 30.0
    max_attempts: int = DEFAULT_ATTEMPTS
    backoff_seconds: float = 0.5

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        """Load required UK account credentials from environment variables."""
        values = os.environ if environ is None else environ
        username = values.get(USERNAME_ENV, "").strip()
        password = values.get(PASSWORD_ENV, "").strip()
        missing = [
            name
            for name, value in ((USERNAME_ENV, username), (PASSWORD_ENV, password))
            if not value
        ]
        if missing:
            names = ", ".join(missing)
            raise ConfigError(
                f"Missing required environment variable(s): {names}. "
                "Set the UK Moneypenny account credentials before starting the server."
            )
        return cls(username=username, password=password)
