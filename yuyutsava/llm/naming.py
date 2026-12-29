"""What people call a model, and where it runs.

``vertex/gemini-3.5-flash`` is how ``models.toml`` names one; "Gemini 3.5 Flash" is
what a person reads. The app has the same rule (``modelLabel`` in
``electron-app/src/renderer/api/models.js``), and the two are tested on the same names.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from yuyutsava.llm.target import ProviderAccess

_CAPITALS = frozenset({"gpt", "oss", "ai", "llm"})
_HERE = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})


def model_label(reference: str) -> str:
    """*reference*, or a bare model id, as people say it."""
    name = reference.rsplit("/", 1)[-1].split("@", 1)[0]
    words = (word for word in re.split(r"[-_]+", name) if word)
    return " ".join(
        word.upper()
        if word.lower() in _CAPITALS or word[0].isdigit()
        else word[0].upper() + word[1:]
        for word in words
    )


def runs_here(access: ProviderAccess) -> bool:
    """Whether *access*'s models are served by this computer, internet or not."""
    address = getattr(access.connection, "base_url", None)
    return bool(address) and urlsplit(str(address)).hostname in _HERE


__all__ = ["model_label", "runs_here"]
