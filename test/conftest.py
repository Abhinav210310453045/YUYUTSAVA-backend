"""What every test gets."""

from __future__ import annotations

import os

import pytest

from yuyutsava.config import env_file


@pytest.fixture(autouse=True)
def _not_the_developers_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test finds this checkout's own ``.env``.

    It holds real keys. A test that reads it passes or fails by whose computer it
    runs on, and prints a key when it fails. One that needs a ``.env`` names its own.
    """
    monkeypatch.setattr(env_file, "find_dotenv", lambda **_: "")


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """On GitHub, put each failure on the run's page: the logs need an account."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for kind in ("error", "failed", "subtests failed"):
        for report in terminalreporter.stats.get(kind, []):
            text = f"{report.nodeid}\n{report.longreprtext[-1500:]}"
            text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            terminalreporter.write_line(f"::error::{text}")
