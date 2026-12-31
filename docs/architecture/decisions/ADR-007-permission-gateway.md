# ADR-007 — One gateway decides about every tool call, and commands run in a real sandbox

**Status:** Accepted by the owner on 2026-12-31 and implemented on `fix/1.0.0-permissions`.
**Requires:** ADR-001 (every agent is built from a profile), ADR-004 (policies, not framework middleware)
**Replaces:** the allowlist of `yuyutsava/consent/`, the zone and rule tables of the TaskRunner, the
dangerous-command patterns, and the long-running container of `--execution docker`

---

## Context

A security check before 1.0.0 found several ways around the permission questions. They had three causes:

| Cause | What it led to |
|---|---|
| Each tool told the gate its own story about what it would touch | A tool could say one thing and do another |
| The "sandbox" was a folder. Commands in it were ordinary programs with the user's rights | An unasked command could do anything |
| An answer was remembered by operation type, not by what was asked | One yes covered every command |

deepagents also brings its own shell and file tools, and hiding them from the model did not stop a call by
name.

What others do was compared first. Claude Code and Codex both keep two layers apart: a permission decides
*whether* a command runs, the sandbox limits *what it can touch*. deepagents' permission rules do not cover
custom tools or MCP tools, and its local shell says it has no sandboxing.

## Decision

### 1. Facts, then a decision, then a permit

```mermaid
flowchart LR
  T["Any tool call: ours, MCP, a helper's"] --> D["Describer: what will it touch?"]
  D --> G["Gateway: never, rules, zones"]
  G -->|no| X["Refusal"]
  G -->|ask| Q["One question with everything in it"] --> P
  G -->|yes| P["Permit for exactly these facts"]
  P --> R["The tool, which does nothing without it"]
```

- `permissions/describe.py` turns a tool's name and arguments into facts (`Touch`, `Run`, `Connect`,
  `McpCall`, `ProjectSkill`). A tool without a describer always asks, and a test fails for one of ours.
- `permissions/gateway.py` decides. Order: what is never allowed, then deny, ask and allow rules, then the
  zone table (`zones.json`).
- `GatewayPolicy` puts it in front of every tool of every agent. deepagents' own tools are refused
  everywhere.
- The `tr_*` tools need the permit, and follow each path again just before using it.
- A paused call starts again from the top, so all questions come before anything is done, and an answer
  counts only if the facts are still the same.

### 2. What a yes covers is what the question said

Each choice carries the rule it would save, with its words. When no words could be fair (`sudo`, a private
file), only "once" is offered. A pattern such as `npm install *` is made only for one plain command in the
sandbox; joined commands are remembered word for word. A "no" holds for the same target until the user
writes again, whichever tool is tried.

### 3. Permissions are JSON files the agent cannot change

`~/.yuyutsava/access/`: rules for everything, one file per project and per chat, zones, bundles and a log.
No tool and no sandboxed command reaches the folder. Each file is sealed when written. One that something
else changed is put back while YUYUTSAVA runs, and at the start is not used until the user confirms it. A
file that cannot be used never means "allowed".

### 4. One description of a command's world, enforced by the system

`sandbox/spec.py` says what one command may touch. One part per system enforces it:

| | Mac | Linux, WSL2 | Docker |
|---|---|---|---|
| Enforced by | `sandbox-exec` | bubblewrap | A container per command, no root, no network |
| "Write but don't delete" | Yes | With Landlock | With Landlock |
| Websites | A proxy per command, with a password and its own list | The same, over a relay | The same |

Where write and delete cannot be told apart, the project is read-only until a folder is allowed. Keys are
not passed on. YUYUTSAVA's own ports are closed even to a command allowed to use `localhost`: the daemon
asks no password from this computer, so a command could have answered the question about itself.

Without a sandbox a command counts as an ordinary one with the user's rights. It asks, and a saved yes "in
the sandbox" does not cover it.

### 5. MCP servers

The first use asks, and can allow the server's reading tools, all that don't delete, or named ones. What a
tool does is the server's claim and shown as that. Rules name tools, so a new one asks.

## Alternatives rejected

| Alternative | Why not |
|---|---|
| deepagents' permission rules | They don't cover our tools or MCP tools |
| Longer lists of dangerous commands | There is always another spelling. Of 12 risky Windows commands tried on the old list, 11 got past |
| An "allow everything" level | One click would undo the rest. `--no-permission-check` stays, for runs nobody watches, and still refuses system folders and administrator commands |
| Asking for every command, and no sandbox | People stop reading questions they see all day |
| Docker's open network as an option | It reaches this computer's own servers too |

## Consequences

**Good:** one place to read and to test. The same rules in the terminal, the app, voice, Tinker, helpers and
the daemon. In a sample project, 19 ordinary steps asked 5 times at first and not at all when repeated.

**Not so good:**

- The first installer, formatter or commit in a project asks, because replacing a file counts as deleting.
- What was allowed before is not carried over: those answers covered too much.
- Windows has no sandbox of its own here. It needs Docker or WSL2.
- An MCP server's own program still runs with the user's rights.
- Apple calls `sandbox-exec` outdated and offers nothing in its place for command-line tools.
- A command the user allows outside the sandbox can do what the user can. The seals would notice a changed
  permission file, not prevent it.

## How it is kept

| Test | Holds |
|---|---|
| `test/permissions/test_attacks.py` | Every way around that was found stays closed |
| `test/permissions/test_every_agent_asks.py` | Every kind of agent goes through the gateway |
| `test/permissions/test_every_tool_is_described.py` | No tool of ours is unknown to it |
| `test/sandbox/test_breaking_out.py` | Real commands trying to get out, each beside one that must work |
