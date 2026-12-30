"""What every test gets."""

from __future__ import annotations

import pytest

from yuyutsava.config import env_file


@pytest.fixture(autouse=True)
def _not_the_developers_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test finds this checkout's own ``.env``.

    It holds real keys. A test that reads it passes or fails by whose computer it
    runs on, and prints a key when it fails. One that needs a ``.env`` names its own.
    """
    monkeypatch.setattr(env_file, "find_dotenv", lambda **_: "")
