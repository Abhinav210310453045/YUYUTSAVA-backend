"""The skill index: its contract, and catching it up with the files on disk.

The on-disk ``SKILL.md`` files (see :class:`~yuyutsava.skills.registry.SkillRegistry`)
remain the source of truth — portable, git-committable, human-editable. A store
is the *search index*: it lets the agent retrieve only the skills relevant to the
task at hand instead of having every skill dumped into the system prompt.

``upsert`` stores a skill even if embedding fails: it is still found by its words,
a backfill re-embeds it, and the disk file is authoritative regardless.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from yuyutsava.retrieval.hit import Hit
from yuyutsava.skills.registry import SkillMeta

logger = logging.getLogger("yuyutsava.skills.store")


class SkillStore(ABC):
    """Finds skills by what they are for. Disk stays the source of truth."""

    @property
    @abstractmethod
    def supports_semantic_search(self) -> bool:
        """Whether :meth:`search` ranks by meaning rather than word overlap."""

    @abstractmethod
    async def upsert(self, meta: SkillMeta, body: str) -> None:
        """Index (or re-index) one skill by name."""

    @abstractmethod
    async def search(self, query: str, k: int = 5, agent: str | None = None) -> list[Hit]:
        """Top-k skills relevant to ``query``, scoped to ``agent`` (None = all)."""

    @abstractmethod
    async def indexed(self) -> dict[str, tuple[str, str]]:
        """What is indexed: each skill's name to its description and search words."""


class SkillIndexer:
    """Indexes on-disk skills into a :class:`SkillStore` at boot.

    Disk is the source of truth; this catches the store up to it (skills written
    by a previous process, bundled skills, workspace skills committed to git, and
    any whose description or search words were edited since).
    Idempotent and best-effort — a store outage must not break startup.
    """

    @staticmethod
    async def sync(registry, store: SkillStore) -> int:
        try:
            existing = await store.indexed()
        except Exception:
            logger.warning("skills: index sync skipped — store unavailable", exc_info=True)
            return 0
        count = 0
        for meta in registry.scan():
            if existing.get(meta.name) == (meta.description, meta.search_words):
                continue
            try:
                await store.upsert(meta, registry.get_body(meta.name))
                count += 1
            except Exception:
                logger.warning("skills: failed to index %r", meta.name, exc_info=True)
        if count:
            logger.info("skills: indexed %d on-disk skill(s) into the store", count)
        return count
