"""Client-visible and source wording stays plain and matches the README."""

from __future__ import annotations

import re
from pathlib import Path

from moneypenny_mcp.server import mcp

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "moneypenny_mcp"
INTERNAL_WORDING = re.compile(r"method[- ]verified|\bverified\b", re.IGNORECASE)


def test_package_source_has_no_internal_verified_wording() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(PACKAGE_DIR.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if INTERNAL_WORDING.search(line)
    ]
    assert offenders == []


def test_server_text_sent_to_clients_is_plain_and_read_only() -> None:
    assert mcp.description == "Read-only access to Moneypenny call messages and live-chat logs."
    assert mcp.instructions is not None
    assert "never creates or changes Moneypenny records" in mcp.instructions
    for text in (mcp.description, mcp.instructions):
        assert not INTERNAL_WORDING.search(text)
