"""Column map for one searchable table, shared by every search engine."""

from __future__ import annotations

from dataclasses import dataclass

#: Other words a row can be found by. Written when the row is saved, never shown.
WORDS_COL = "search_words"


@dataclass(frozen=True)
class SearchTable:
    """Which columns of one table hold its id, its text and what rides along.

    Every table named here also has a :data:`WORDS_COL` column, on both backends.
    """

    table: str
    id_col: str
    text_col: str
    embedding_col: str = "embedding"
    # Extra columns projected into Hit.payload (e.g. ("kind",) for memory,
    # ("scope","agent","name") for skills). Order is preserved.
    extra_cols: tuple[str, ...] = ()
    created_col: str = "created_ts"
    #: Columns a word search reads besides ``text_col`` and :data:`WORDS_COL`.
    also_searched: tuple[str, ...] = ()
    #: The SQLite table's ``INTEGER PRIMARY KEY``, when it has one. Rows are then
    #: indexed by it instead of by ``id_col``, so removing them needs no scan and
    #: the index needs no copy of the text.
    row_key: str | None = None

    def __post_init__(self) -> None:
        if self.row_key and self.also_searched:
            raise ValueError("a table indexed by row_key is searched by its own columns only")

    def select_cols(self, prefix: str = "") -> str:
        return ", ".join(prefix + c for c in (self.id_col, self.text_col, *self.extra_cols))

    def document(self, prefix: str = "") -> str:
        """SQL for the text a word search reads, without the search words."""
        return " || ' ' || ".join(prefix + c for c in (*self.also_searched, self.text_col))


__all__ = ["WORDS_COL", "SearchTable"]
