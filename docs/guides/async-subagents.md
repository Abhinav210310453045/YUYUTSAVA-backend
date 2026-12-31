# Async (Background) Subagents — Runbook

Walks through running every code path added by the async-subagents work so you
can validate the system end-to-end on your machine.

Time budget: **~20 minutes** for the full sweep. `$REPO` below stands for
wherever you cloned the repository.

---

## 0. Prerequisites

```bash
cd $REPO
uv sync                      # installs deepagents>=0.6.3 + langgraph-cli[inmem]
```

Confirm the right versions are installed:

```bash
uv run python -c "import deepagents, langgraph_api, langgraph_sdk; \
  print('deepagents', deepagents.__version__); \
  print('langgraph_api', langgraph_api.__version__); \
  print('langgraph_sdk', langgraph_sdk.__version__)"
```

Expected: `deepagents 0.6.3`, `langgraph_api 0.8.7`, `langgraph_sdk 0.3.x`.

Background tasks are **on by default** in the daemon and the desktop app. Turn
them off in Settings, or with:

```bash
export YUYUTSAVA_ASYNC_SUBAGENTS=0
```

A terminal chat with the setting unset uses the host a running daemon provides,
and otherwise runs without one. Set it to `1` to have the chat start its own: a
chat that started the host would own the one the app attaches to, and take it away
on exit, so it only does that when asked to outright.

---

## 1. Run the test suites (offline, no LLM keys needed)

These exercise everything we built without touching the LLM. Run them first —
if these fail, the more interactive flows below will too.

### 1a. Unit tests (20 tests, ~0.01s)

```bash
uv run python test/async_subagents/test_unit.py
```

Expected tail:

```
Ran 20 tests in 0.010s
OK
```

Covers: `AsyncTaskMirror` lifecycle, `ChannelRouter` origin-aware routing,
`RemoteAsyncSubagentSpec`, `render_capabilities_block` for sync/local/remote.

### 1b. End-to-end stack (15 checks, ~5–10s)

```bash
uv run python scripts/async_subagents_e2e.py
```

Spins up the **whole vertical slice** in one process — an in-process
`AsyncSubagentHost`, the daemon's FastAPI on a free loopback port, the
`AsyncTaskHealthWatcher`, a mock graph that calls `interrupt()`, plus an
HTTP client acting as the Electron renderer. Expected tail:

```
== Summary ==
  passed: 15
  failed: 0
```

If you see failures here, capture the full output before continuing — every
later scenario builds on this.

---

## 2. A terminal chat

Nothing has to be switched on. In a folder of your choice:

```bash
yuyutsava
```

Ask for work that splits, like *"look into these three libraries in parallel: …"*.

| What to look for | |
|---|---|
| The agent says what it started and is free again | Type anything: it answers while they work |
| The side panel lists the tasks | Number, what it is, how long, and its last step. In a narrow window or with `--classic` there is one line above the prompt |
| Each finished task's reply appears, whole | |
| When the last one is in, the agent goes on by itself | Once for the group. What you write earlier takes along what is there |

| Command | |
|---|---|
| `/tasks` | Every task of this chat |
| `/tasks 2` | What task 2 did, and its result |
| `/tasks stop 2` | Stops that one |

**Commands** work the same way. Ask for something long (*"run the tests and the build side by
side"*) or something that stays (*"start the dev server"*). They are in the same list, with
a `$` in front, and `/tasks <number>` shows their latest output. The agent can read them
while they run, answer what they ask, and stop them. Typing into a command outside the
sandbox asks you every time. On Linux and with Docker your browser cannot reach a server in
the sandbox, so the agent asks to start it outside.

A message typed while the agent itself works reaches it at its next step. Ctrl+S stops
that step and has you answered at once; background tasks go on. Leaving the chat stops
them, and asks first.

A one-off command (`yuyutsava "do this"`) has no background: its subagents work inside
the turn, because it ends with the answer. `YUYUTSAVA_ASYNC_SUBAGENTS=0` does the same
for chats.

---

## 3. Daemon — full stack with Electron renderer

### 3a. Boot the daemon

```bash
uv run yuyutsava daemon
```

Watch for these lines in the boot log:

```
async subs: enabled
async host: http://127.0.0.1:<port> (graphs=['file-organizer', 'face-watcher', 'general-purpose'])
async watcher: running
```

If you see `async subs: disabled`, `YUYUTSAVA_ASYNC_SUBAGENTS` is set to off. If
you see `async host: failed to start`, the daemon carries on without background
tasks: the traceback above that line says why.

### 3b. Launch the Electron renderer

In a separate shell:

```bash
cd electron-app
npm install     # first run only
npm run dev
```

The window opens and connects to the daemon's SSE stream. The **Tasks** button in
the top bar opens the Tasks popup, which lists every background task across your
chats.

### 3c. Trigger a background task

Use the daemon's normal entry points (web UI chat, voice command, or whatever
your daemon is wired to). Ask for something long-running with a phrase like
*"in the background"* or *"keep chatting while it runs"*.

In the Electron window you should see:

1. The **Tasks** button shows a count, and a chip such as `1 task running` appears
   in that chat's box. Either one opens the popup: the chip on that chat, the
   top bar on all chats.
2. In the popup, the task shows what it was asked, how long it has been running,
   what it says as it works and each tool it uses, live, with the detail one click
   away. Its block in the chat opens into the same view. **Cancel** stops it.
3. If the task hits an `interrupt()` (for example permission for `tr_write_file`),
   it moves to **Needs you** and the question shows there, in the Inbox and in the
   overlay. Answer it in any of them and the run resumes.
4. When the task finishes it moves to **Finished** with its full answer, you get a
   focus-aware OS banner, and the reply arrives in the chat that started it.

To check the steps really arrive while a task runs, rather than all at the end, run
`.venv/bin/python scripts/verify_background_steps.py --port <daemon port>`, then start
a task with a few steps. It prints each step as it appears, then PASS or FAIL.

### 3d. The master sees the result on its next turn

When you next chat with the orchestrator, the **first thing it gets in
context** is the "in-flight tasks" status block injected by
`_run_task` from the daemon-scoped `AsyncTaskMirror`. For tasks that
recently completed, the master will briefly acknowledge them before
answering your new question. You should see this in the chat history.

---

## 4. CLI Mode 2 — attach a terminal to the running daemon

The Electron renderer is your "TV"; `yuyutsava attach` is your "remote".
Run it in a separate terminal **while the daemon is running** (§3a).

### 4a. Attach

```bash
uv run yuyutsava attach --label my-laptop --session-id my-session-1
```

Expected on stderr:

```
attached to http://127.0.0.1:8765  channel=cli-remote  newly_attached=True
(Ctrl-C to detach)
```

The terminal now tails the daemon's event stream. You'll see timeline
lines, tool calls, log messages, etc. — same data the Electron renderer is
showing.

### 4b. HITL routing

If a Tier-2 ask (permission prompt or a `#bg` background subagent question)
comes in **for a session whose origin was tagged `my-session-1`**, the daemon
routes it to the attached CLI *first* — you'll see:

```
▣ Permission: WRITE [background]  (ask=552f403d)
  from: orchestrator/file-organizer-bg#bg
  WRITE /Users/.../Downloads/file.tmp
  zone: WORKSPACE  risk: medium

  Are you sure? This file looks important.
  options: approve / reject
> 
```

Type the answer and press Enter; the CLI POSTs it back to the daemon
(`/ask/{ask_id}/respond`), the watcher resumes the run, and the Electron
renderer also reflects the resolution.

Asks for *other* sessions (web UI's own session, for example) still go to
the Electron renderer — only your session's HITL is preferred to the CLI.

### 4c. Detach

`Ctrl-C` in the attached terminal. You'll see:

```
detached
```

The daemon removes the `CliRemoteChannel` from its router and clears your
session's entry in `SessionOriginMap`. Subsequent asks for that session
fall back to the default (web first, then terminal).

---

## 5. Test the polling tools manually

While at least one bg task is running, the master orchestrator (or you,
in a Python shell) can use the supervisor tools deepagents wires onto the
master:

```
start_async_task(subagent_type, description)   # returns task_id immediately
check_async_task(task_id)                       # one task's status + result
update_async_task(task_id, new_instruction)     # interrupt + restart
cancel_async_task(task_id)                      # stop a task
list_async_tasks(status_filter=None)            # snapshot of all tasks
```

In a chat the agent is told how to use them by
[`BACKGROUND_WORK`](../../yuyutsava/async_subagents/prompt_policy.py), which takes the place
of deepagents' own text: here results come back by themselves.

---

## 6. Quick troubleshooting

| Symptom | Likely cause | Where to look |
|---|---|---|
| `async subs: disabled` in daemon log | switched off in Settings or the environment | `echo $YUYUTSAVA_ASYNC_SUBAGENTS` |
| `AsyncSubagentHost: /ok healthcheck failed` | port collision or `langgraph-cli[inmem]` not installed | `uv pip show langgraph-cli`; the optional `[inmem]` extra brings in `langgraph-runtime-inmem` and `langgraph-api` |
| Background task stays `running` forever and never completes | watcher not started, or no `AsyncTaskMirror` wired through | check daemon log for `async watcher: running`; in CLI Mode 1 confirm `agent_stack.py` built the `cli_watcher` |
| The Tasks popup is empty even when daemon shows the task running | SSE wire missing the `async_task_*` kinds | open Electron DevTools → Network → `/stream` and watch for `event: event` frames with `kind: async_task_started` |
| `yuyutsava attach` returns 503 | daemon not running or wrong URL | confirm `curl http://127.0.0.1:8765/health` returns 200 |
| Ask shows in both Electron renderer **and** CLI | by design — `WebHub.broadcast` fans out to every subscriber. First responder wins; the loser sees "ask expired or already answered" if it tries to respond | nothing to fix |
| CLI gets the ask but Electron doesn't | check `agent_path` ends with `#bg` and the `[background]` badge logic in `AskCard.jsx` |
| Bg task status block missing at the start of master turns | `OrchestratorDeps.async_task_mirror` is `None` | re-check the env var + daemon boot log |

---

## 7. Where the code lives

* Backend Python: `yuyutsava/async_subagents/` (host, mirror, watcher, cap, remote, session_origin)
* CLI side: `yuyutsava/cli/async_hitl.py`, `yuyutsava/cli/remote_attach.py`, `yuyutsava/cli/commands/attach.py`
* Daemon side: `yuyutsava/daemon/cli_remote_channel.py`, `yuyutsava/daemon/web/routers/cli_attach.py`
* Electron: `electron-app/src/renderer/components/tasks/`, `components/asks/AskCard.jsx`, `hooks/useSSE.jsx`
* Tests: `test/async_subagents/test_unit.py`; manual end-to-end run: `scripts/async_subagents_e2e.py`
