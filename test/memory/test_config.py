"""Which embedder settings a deployment gets from its environment."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from yuyutsava.memory.config import MemorySettings


class Embeddings(unittest.TestCase):
    def _settings(self, **environ: str) -> MemorySettings:
        with mock.patch.dict(os.environ, environ, clear=True):
            return MemorySettings.from_env()

    def test_on_unless_switched_off(self) -> None:
        """An existing Postgres deployment keeps its embedder without a new setting."""
        self.assertTrue(self._settings().embeddings)
        for value in ("off", "0", "false", "No"):
            with self.subTest(value=value):
                self.assertFalse(self._settings(YUYUTSAVA_EMBEDDINGS=value).embeddings)


if __name__ == "__main__":
    unittest.main()
