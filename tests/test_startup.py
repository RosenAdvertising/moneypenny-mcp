from __future__ import annotations

import pytest

from moneypenny_mcp import server


def test_missing_credentials_exit_cleanly_without_starting_server(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("MONEYPENNY_USERNAME")
    monkeypatch.delenv("MONEYPENNY_PASSWORD")
    started = False

    def fake_run(*_: object, **__: object) -> None:
        nonlocal started
        started = True

    monkeypatch.setattr(server.mcp, "run", fake_run)

    with pytest.raises(SystemExit) as exc_info:
        server.main()

    captured = capsys.readouterr()
    assert exc_info.value.code == 2
    assert started is False
    assert "MONEYPENNY_USERNAME" in captured.err
    assert "MONEYPENNY_PASSWORD" in captured.err
    assert "Traceback" not in captured.err
