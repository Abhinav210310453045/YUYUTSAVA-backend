# ADR-006 — Every feature works on SQLite alone; Postgres and embeddings are for servers

**Status:** Accepted by the owner on 2026-12-29 and implemented on `feature/local-first`.
**Requires:** ADR-002 (one store per domain over a dialect)

---

## Context

SQLite was already the default backend, but five features needed Postgres, pgvector and an embedding
model on Ollama, and were quietly weaker or missing without them:

| Feature | On SQLite, before |
|---|---|
| Long-term memory, skills | A word-count `LIKE` match, 8 words at most, no Hindi |
| Recall of a chat's own earlier turns | None |
| `ctx_recall` over saved tool results | None |
| `todo_recall`, and TODO notes added to a turn | Always empty |

So the honest way to install YUYUTSAVA was with Docker, a database and a second model server. For one
person on one computer that is most of the effort and none of the benefit.

Two things an embedding model does were at stake: finding *"fitness centre"* when the note says *"gym"*,
and noticing that a new memory repeats an old one.

## Decision

### 1. One search per store, chosen by what is available

`RowSearch` (`retrieval/search.py`) is what every recall store uses. It searches by meaning when the
dialect stores vectors and an embedder answers, and by words otherwise: Postgres' own full-text search,
or SQLite's FTS5. No feature is switched off because a backend lacks vectors.

### 2. Synonyms are written when a row is saved

Each row has a `search_words` column holding other words a person might use for it. FTS5 ranks over the
text and those words together.

- **Where a model is already writing** (`mem_save`, `todo_add`, a skill), it writes them too. No extra call.
- **Where none is** (a note the user types, an old turn, an outcome saved by code), the Summaries model
  adds them later: 20 rows to a call, once per row. `YUYUTSAVA_SEARCH_WORDS=off` turns that off, and it
  never runs where embeddings do.
- **The agent adds synonyms to its own searches**, as it is told to in each tool's description.

### 3. A near-copy is a question for the agent, not a rule

`mem_save` answers with the memories that look alike, and the agent updates one or saves a new one.

### 4. Postgres is unchanged for those who have it

Migration v25 adds the column and its indexes. `YUYUTSAVA_EMBEDDINGS=off` runs Postgres without a model.

## Evidence

Measured on a fixed set of 180 items and 180 questions (`test/retrieval/data/recall_set.json`), half of
them deliberately asked in different words, 20 in Hindi. Items, questions and search words were written by
Gemini in separate calls that could not see each other, so real use will be somewhat worse.

| Right item in the top 5 | English (160) | Hindi (20) |
|---|---|---|
| Words, question exactly as asked | 158 | 19 |
| Words, with the agent's own synonyms | 160 | 20 |
| `nomic-embed-text` embeddings | 160 | 18 |

On 100 turns and 100 notes, automatic recall without search words falls from 98 to 67 and from 99 to 68.
That is why rows no model wrote are given some. Words written by the shipped `SearchWordsWriter` on
`gemini-3.5-flash` for the 180 items above score 175 in the top 6.

On 60 facts that had changed ("the gym opens at 6" → "at 7"), the previous rule, dropping anything 0.97
similar by embedding, silently lost 42 of the updates. The agent is now asked about all 60.

`test/retrieval/test_recall_quality.py` fails if recall drops.

## Alternatives rejected

- **Ship a small embedding model.** Hundreds of megabytes and a native runtime on three platforms, to do
  what the measurements above say words already do.
- **`sqlite-vec` with a hosted embedder.** A second API key and a network call on every message.
- **Search with `grep` only, as coding agents do.** Right for a tree of files the agent can read, and
  `tr_grep` does that. Memories and old turns are added to a prompt before the agent has decided anything.
- **Remove Postgres.** The owner wants it for deployment.

## Consequences

- An install needs Python and a model. Nothing listens on a port but YUYUTSAVA.
- `state.db` holds a second copy of the text of turns, saved results and notes, and their index.
- A question in entirely different words, about a row with no search words, is missed. An embedding model
  would sometimes find it.
- Rows saved by code cost a small model call later. It is one call per 20 rows on the cheapest model set up.
- Moving from SQLite to Postgres does not carry chats or memory across.
