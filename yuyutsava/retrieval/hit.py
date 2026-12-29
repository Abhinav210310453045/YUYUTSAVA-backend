"""One search result, whatever ranked it.

Domain stores (memory, skills, …) return ``Hit`` from the shared search. Each
store may project it onto its own result type (e.g. ``MemoryHit``), but the
retrieval machinery and the
:class:`~yuyutsava.retrieval.injector.RetrievalInjector` only ever speak ``Hit``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Hit:
    id: str
    text: str  # the renderable payload (memory text / skill description)
    score: float  # cosine similarity in [0,1]; 0.0 when found by words
    payload: dict[str, Any] = field(
        default_factory=dict
    )  # extra columns (kind, scope, agent, name…)
