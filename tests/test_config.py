from __future__ import annotations

import pytest

from moneypenny_mcp.config import ConfigError, Settings


def test_settings_load_credentials_from_environment() -> None:
    expected = "secret"
    settings = Settings.from_env(
        {
            "MONEYPENNY_USERNAME": " account@example.test ",
            "MONEYPENNY_PASSWORD": f" {expected} ",
        }
    )

    assert settings.username == "account@example.test"
    assert settings.password == expected


def test_settings_names_every_missing_credential() -> None:
    with pytest.raises(ConfigError) as exc_info:
        Settings.from_env({})

    message = str(exc_info.value)
    assert "MONEYPENNY_USERNAME" in message
    assert "MONEYPENNY_PASSWORD" in message
