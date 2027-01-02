# Architecture decisions

The structural decisions that shaped today's code. Each record states the
context, the decision, the alternatives that were rejected and why, and the
consequences, including the negative ones.

They were written as proposals by the structural review of 2026-08-08, which
was retired at the close of [Code Review v0.1.0](../../code-review/v0.1.0/README.md).
Their bodies are kept as written; each gained a dated status line. What became
of every finding they address is in the
[legacy ledger](../../code-review/v0.1.0/10-legacy-ledger.md).

| ADR | Decision | Status |
|---|---|---|
| [001](ADR-001-agent-build-pipeline.md) | Agent builders driven by capability profiles as data | Accepted; implemented incrementally rather than as a parallel pipeline |
| [002](ADR-002-storage-mapper-layer.md) | Store twins collapsed behind a dialect adapter | Accepted; 18 of 19 domains; schema centralization and `usage` carried |
| [003](ADR-003-composition-root-modules.md) | `ports/` and a composition root split into subsystem builders | Accepted and implemented |
| [004](ADR-004-framework-boundary.md) | A boundary between YUYUTSAVA policy and the agent framework | Accepted 2026-08-10 and executed; the constructing half of `F-T03` remains by design |
| [005](ADR-005-models-config.md) | One models config file; a model chosen per task and per conversation | Accepted 2026-10-02; executing in waves M0–M9 |
| [006](ADR-006-local-first-storage.md) | Every feature works on SQLite alone; Postgres and embeddings are for servers | Accepted and implemented 2026-12-29 |
| [007](ADR-007-permission-gateway.md) | One gateway decides about every tool call, and commands run in a real sandbox | Accepted and implemented 2026-12-31 |
| [008](ADR-008-the-agent-stays-free-to-talk.md) | In a chat, subagents work in the background and the agent stays free to talk | Accepted and implemented 2026-12-31 |

ADR-001 and ADR-002 were independent; ADR-003 built on both, and ADR-004 on
ADR-001 and ADR-003. ADR-005 builds on ADR-003 and ADR-004,
ADR-006 on ADR-002, and ADR-007 and ADR-008 on ADR-001 and ADR-004.

A new decision gets the next number, the same sections, and a status line that
is kept current.
