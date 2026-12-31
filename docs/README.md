# YUYUTSAVA Documentation

Start with [architecture/overview.md](architecture/overview.md) — it is the
authoritative, code-grounded reference and covers both operating modes.

## Architecture

How the system is built and why.

| Document | What it answers |
|---|---|
| [architecture/overview.md](architecture/overview.md) | The whole system: both operating modes, every major subsystem, and the data/control flows between them. Start here. |
| [architecture/daemon.md](architecture/daemon.md) | Diagram-first companion covering the daemon's runtime flows — boot, event ingestion, triage, orchestration, shutdown. |
| [architecture/transport.md](architecture/transport.md) | Wire level: how input physically reaches the LLM and how output gets back. Frame catalogs, `seq`/replay semantics, the voice PCM path. |
| [architecture/task-runner.md](architecture/task-runner.md) | The tools that touch the computer, the permission gateway in front of every tool, and the sandbox. |
| [mcp_architecture.html](mcp_architecture.html) | MCP connectivity: client manager lifecycle, tool scoping, and what is *not* supported (SSE only, no sampling, no elicitation). Hand-drawn SVG diagrams — GitHub shows this as source, so open it in a browser. |

## Architecture decisions

[architecture/decisions/](architecture/decisions/) holds the ADRs behind today's
structure (agent builders from profiles, the storage dialect, the composition
root, the framework boundary, the permission gateway), each with a dated status. The structural review
that proposed them was retired at the close of Code Review v0.1.0; its
[legacy ledger](code-review/v0.1.0/10-legacy-ledger.md) records the status of
every one of its findings (`F-S07`, `F-D04`, `F-T01`…), and source docstrings
that cite those IDs link there.

## Reference

Contracts and APIs — the things you look up rather than read through.

| Document | What it covers |
|---|---|
| [reference/models-config.md](reference/models-config.md) | Every `models.toml` setting, generated from its schema. |
| [reference/api-v1.md](reference/api-v1.md) | The `/v1` daemon HTTP contract. Source of truth for clients. |
| [reference/visual-tools.md](reference/visual-tools.md) | The `yuyutsava/visuals` rendering library — charts, tables, math, code images, diagrams. |

## Guides

Task-oriented walkthroughs.

| Document | What it covers |
|---|---|
| [guides/models.md](guides/models.md) | Connecting models: the setup wizard, `models.toml`, a block for every provider and login, switching, keys. |
| [guides/permissions.md](guides/permissions.md) | What agents may do without asking, answering and taking back, and the sandbox on each system. |
| [guides/attachments.md](guides/attachments.md) | Giving a chat images, audio, video and PDFs: how, what each model takes, large files, cost. |
| [guides/deploy.md](guides/deploy.md) | Running it on a server: Postgres, embeddings or not, and who can reach it. Not needed on your own computer. |
| [guides/voice.md](guides/voice.md) | The voice interface: what was built, and an end-to-end test checklist. |
| [guides/async-subagents.md](guides/async-subagents.md) | Runbook for exercising every background-subagent code path (~20 min). |
| [guides/windows.md](guides/windows.md) | OS-invariance layering and the System Warden; what is platform-specific and where. |
| [guides/macos-branding.md](guides/macos-branding.md) | Finishing the macOS dock name and menu bar at build time. |

## Design notes

Proposals and specifications. Some describe shipped systems, others are
unimplemented designs — each states its own status at the top.

| Document | Status |
|---|---|
| [design/todo-board.md](design/todo-board.md) | Shipped. The TODO board + TinkerAgent spec; cited directly from the source. |
| [design/document-hybrid-index.md](design/document-hybrid-index.md) | Design only — not built. |
| [design/search-strategy.md](design/search-strategy.md) | Proposal — not implemented. |
| [design/tool-discovery.md](design/tool-discovery.md) | Proposal — not implemented. |

## Conventions

- Paths in these documents are relative to the repository root. `$REPO` stands
  for wherever you cloned it.
- Line-number references into source (`engine.py:1148`) drift as the code moves.
  Treat the symbol name as authoritative and the line number as a hint.
