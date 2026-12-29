"""Finding saved things again: memories, skills, past turns, saved results, notes.

- :mod:`~yuyutsava.retrieval.search` — ``RowSearch``, what a store uses: by meaning
  where the database and an embedder allow it, by words everywhere else
- :mod:`~yuyutsava.retrieval.table` — ``SearchTable``, a store's column names
- :mod:`~yuyutsava.retrieval.text` — word search in SQLite and in Postgres
- :mod:`~yuyutsava.retrieval.pg` — ``PgVectorSearch``, search by meaning (pgvector)
- :mod:`~yuyutsava.retrieval.words` — splitting text into the words worth matching
- :mod:`~yuyutsava.retrieval.search_words` — other words for rows saved without any,
  written by a small model
- :mod:`~yuyutsava.retrieval.hit` — ``Hit``, a search result
- :mod:`~yuyutsava.retrieval.store` — ``VectorStore``, the search contract consumers depend on
- :mod:`~yuyutsava.retrieval.injector` — ``RetrievalInjector``, a capped prompt block built
  from hits, which never raises

Embeddings come from :class:`~yuyutsava.memory.embedder.Embedder`. This package
re-exports nothing: import a name from the module that owns it.
"""
