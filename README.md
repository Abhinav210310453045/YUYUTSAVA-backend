# YUYUTSAVA

A local-first AI agent runtime. It runs on your machine, works on your files
with your tools, and keeps everything it knows in files on your computer. Install
it, connect a model, and it works: no Docker, no database, no second server.

It has two operating modes that share the same agent stack:

- **CLI** — a one-shot or interactive agent in your terminal. `yuyutsava "…"`,
  and it reads, writes, and runs things in a workspace you nominate.
- **Daemon** — an always-on background process with a desktop app. It watches
  events (files, clipboard, hotkeys, app focus), routes work to specialist
  subagents, talks over voice, and persists everything it does.

Built on [LangGraph](https://github.com/langchain-ai/langgraph) and
[deepagents](https://github.com/langchain-ai/deepagents), with a permission
layer between the model and your filesystem.

> **Status: beta.** Used daily by its author, and new to everyone else. Through every
> 1.x release the commands, the settings files, the `/v1` API and your saved chats keep
> working. What is inside still moves: see [docs/code-review/](docs/code-review/).

![The YUYUTSAVA desktop app, opening on a new chat](docs/assets/app-home.png)

---

## Install

**macOS and Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/Abhinav210310453045/YUYUTSAVA-backend/main/install.sh | sh
```

**Windows**

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Abhinav210310453045/YUYUTSAVA-backend/main/install.ps1 | iex"
```

**Any of them, if you already have [uv](https://docs.astral.sh/uv/)**

```bash
uv tool install yuyutsava
```

**Any Python will do**, too old or too new included. YUYUTSAVA runs on 3.11 to 3.14; if
yours is another one, it gets its own at the first start and leaves yours as it is. That
happens once for your account, and every folder uses it. With `pip` you need at least
Python 3.9; the commands above don't need one at all.

Macs with an Intel chip and Windows computers with an ARM chip aren't supported: some
libraries have no builds for them.

You don't need Docker or a database
either. Docker is only for running agents' commands [in a sandbox](#sandboxed-execution),
and Postgres only for [running YUYUTSAVA on a server](docs/guides/deploy.md).

Then start it, in the folder you want it to work in:

```bash
yuyutsava
```

The first run asks which AI model to use, and that is all it needs. Or give it one task:

```bash
yuyutsava "list every Python file here and count the lines"
```

| | |
|---|---|
| Update | `uv tool upgrade yuyutsava` |
| Remove | `uv tool uninstall yuyutsava` (your chats and settings stay in `~/.yuyutsava`) |
| Add a feature | `uv tool install --force "yuyutsava[visuals]"` |
| Add voice | `uv tool install --force "yuyutsava[voice]"` |

If YUYUTSAVA got a Python of its own, that is one more folder to remove:

| | |
|---|---|
| Windows (PowerShell) | `Remove-Item -Recurse -Force "$HOME\.local\share\yuyutsava"` |
| macOS and Linux | `rm -rf ~/.local/share/yuyutsava` |

The features to add: `voice`, `visuals` (charts and tables), `vision` (the webcam),
`hotkeys` (Linux only), and the providers `vertex`, `bedrock`, `mistral` and `cohere`. For several,
separate them with commas. YUYUTSAVA gives you the command when you reach for one.

This installs the terminal command and the daemon. The desktop app is not a download
yet: it runs [from the source code](#working-on-yuyutsava).

### Setting up

The first start asks three things. Later, `yuyutsava setup` asks them again:

| | |
|---|---|
| **Which AI provider?** | What is already on your computer comes first |
| **Your key, and a model** | The key is checked for free, and stays on your computer |
| **Web search?** | Optional: a Tavily or Exa key. Enter skips it |

Esc goes one question back.

Everything else works from the start and is kept in `~/.yuyutsava`: your chats,
long-term memory, TODOs, and finding any of them again later, even when you ask in
different words. Run one part again with `yuyutsava setup --section search`.

Running it on a server is a different job, with its own sections (`storage`,
`diagrams`, `observability`) and its own guide:
[docs/guides/deploy.md](docs/guides/deploy.md).

### Changing settings

Every setting has a default, so there is nothing to work through. To change one:

```bash
yuyutsava config
```

It opens a menu with the settings people do change. Type a word to find any other.
The same from a script:

```bash
yuyutsava config list                        # the common ones, and any you changed
yuyutsava config set TAVILY_API_KEY tvly-…   # change one
yuyutsava config check                       # does it actually work?
```

They are kept in `~/.yuyutsava/settings.toml`, which the terminal, the daemon and the
desktop app share. A variable set in your shell wins over it. If you already keep
settings in `~/.yuyutsava/.env`, that still works; `yuyutsava config move --to settings`
moves them.

**MCP servers** go in `~/.yuyutsava/mcp_config.json`, by hand for now:
[how](docs/reference/configuration.md).

### Choosing models

Which providers, logins and models YUYUTSAVA uses lives in one file,
`~/.yuyutsava/models.toml`. Fill it with the setup wizard (`yuyutsava models
setup`, or the desktop app), by hand, or a bit of both — a running YUYUTSAVA
picks up a change without a restart:

```toml
version = 1

[defaults]
model = "gemini-flash"               # every task without its own model uses this

[tasks]                              # optional: cheap work on a cheap model
triage = "local/llama3.2:3b"         # <provider>/<model id> needs no alias

[providers.google]
type     = "vertex"
project  = "my-project"
location = "asia-south1"
auth     = { method = "adc" }        # `gcloud auth application-default login`

[providers.local]
type = "ollama"

[models.gemini-flash]                # a short name, and settings for one model
provider = "google"
id       = "gemini-3.5-flash"
```

Keys never go in it: write `secret:<name>` (kept in `~/.yuyutsava/secrets.toml`,
readable by you alone — `yuyutsava models secrets set <name>`), `env:VARIABLE`
or `file:<path>`. `yuyutsava models security on` makes changing a key ask for
Touch ID or your password first (Windows Hello on Windows, polkit on Linux).

| Provider types | |
|---|---|
| OpenAI-compatible (no extra install) | `groq` · `openrouter` · `ollama` · `openai` · `openai_compatible` |
| Native SDK, in every install | `anthropic` · `google` · `azure` |
| Native SDK, [added when you want it](#install) | `vertex` · `bedrock` · `mistral` · `cohere` |

`openai_compatible` plus a base URL covers xAI, DeepSeek, Together, Fireworks,
Perplexity, Cerebras, DeepInfra and anything else speaking that API. `ollama`
runs fully local with no key.

`yuyutsava models` lists, checks and changes it: `list`, `doctor`, `discover`,
`verify`, `use <model> [--task …]`, `alias`, `edit`, `schema`, and more
(`yuyutsava models --help`). In a chat, `/model` — or the model button in the
app — moves that conversation to another model from its next message.

The whole story — a ready-to-paste block for every provider and every way of
logging in, switching, keys, and what to do when something is wrong — is in
**[docs/guides/models.md](docs/guides/models.md)**.

**Without `models.toml`**, models still come from the environment, as before:
`LLM_PROVIDER` and that provider's variables (`.env.example`, section 1). Once
the file exists those are not read; YUYUTSAVA names any still set, and
`yuyutsava models clean-env` removes them from the `.env` they are in.

---

## The CLI

```bash
yuyutsava "your task"                 # one-shot
yuyutsava chat                        # interactive REPL
yuyutsava --continue "and now …"      # resume the latest session here
yuyutsava --resume <id> "…"           # resume a specific session
yuyutsava --list-sessions             # what's persisted
```

Useful flags: `--workspace/-w` (the root the agent may touch, default cwd),
`--verbose/-v`, `--execution docker`, `--print-tools`, `--list-scenarios`.
Full list via `yuyutsava --help`.

### Sandboxed execution

Agents run commands in a sandbox: they reach your project and nothing else of yours, get none
of your keys, and connect only to websites you allowed. They can change files in the project,
but not delete or rename them until you say so.

| | What it uses | What you do |
|---|---|---|
| Mac | The Mac's own sandbox | Nothing |
| Linux, WSL2 | [bubblewrap](https://github.com/containers/bubblewrap) | `sudo apt install bubblewrap`, or your system's own way |
| Windows, or if you prefer | Docker | See below |

`yuyutsava permissions` says which one you have, or how to get one. Without a sandbox every
command asks first. See [Permissions and the sandbox](docs/guides/permissions.md).

For Docker, `yuyutsava permissions` prints the command that makes the image, once Docker runs
and this is set:

```bash
yuyutsava config set YUYUTSAVA_EXECUTION docker
```

`--execution docker` does it for one run. `--docker-memory`, `--docker-cpus` and
`--docker-pids-limit` limit the container.

---

## The daemon and desktop app

```bash
yuyutsava daemon               # add --verbose to watch it work
yuyutsava daemon --status      # PID, URLs, uptime
yuyutsava daemon --stop
```

It serves on `http://127.0.0.1:7654`. Loopback binds skip auth; binding
elsewhere requires `YUYUTSAVA_API_TOKEN`.

> Do **not** pass `--no-ui` if you want the desktop app — that flag is headless
> mode and shuts off the web API the app connects to. To serve the API without
> opening the app (how the app itself starts the daemon), pass `--no-app`.

The desktop app is an Electron client in [`electron-app/`](electron-app/). It needs
[the source code](#working-on-yuyutsava) and Node 18 or newer:

```bash
cd electron-app
npm install
npm run dev       # Vite + Electron together
npm run dist      # package a distributable
```

Other subcommands — these are dispatched before argument parsing, so they do
**not** appear in `yuyutsava --help`:

| Command | Purpose |
|---|---|
| `yuyutsava chat` | Interactive REPL |
| `yuyutsava daemon` | Run the background daemon |
| `yuyutsava attach` | Attach a terminal to a running daemon's session |
| `yuyutsava prefs {list\|get\|set\|delete}` | Read/write user preference rows |
| `yuyutsava permissions` | See what agents may do without asking, and take it back |

---

## What it does

**Agent core** — one permission gateway in front of every tool of every agent, MCP
tools included. It asks before anything outside your project, shows exactly what is
about to happen, and remembers only what you said yes to.

**Background work** — long jobs run as detached subagents; completion wakes the
orchestrator on the parent thread rather than blocking a turn.

**Event-driven triage** — filesystem, clipboard, hotkey and app-focus sources
feed a bus; a cheap triage model decides what deserves the expensive one.

**Voice** — speech in, speech out, over the same WebSocket the text chat uses.
Wake word, VAD, barge-in. Providers are configurable (faster-whisper/Groq for
STT, Piper/ElevenLabs for TTS), with a zero-config macOS `say` fallback.

**TODO board** — a persistent planning surface with a dedicated agent that
works cards, attaches artifacts, and delegates.

**Memory and retrieval** — pgvector-backed semantic memory and skill recall,
with automatic context compaction and tool-result offloading.

**MCP** — connects to Model Context Protocol servers (stdio or SSE), scoped per
agent so each subagent sees only the tools it should, hot-reloadable on
`SIGHUP`.

**Visuals** — charts, styled tables, syntax-highlighted code, math and diagrams
rendered to images the agent can hand back.

**Storage** — SQLite by default, PostgreSQL when you want durability and
semantic search, behind one dialect layer.

---

## Configuration

Optional files in `~/.yuyutsava/` (override with `YUYUTSAVA_HOME`):

| File | Controls |
|---|---|
| `settings.toml` | Everything that is not a model ([Changing settings](#changing-settings)) |
| `models.toml` | Providers, logins, the default model and each task's ([Choosing models](#choosing-models)); its keys in `secrets.toml` |
| `mcp_config.json` | Which MCP servers start; which agents see their tools. A trusted workspace can add its own in `<workspace>/.yuyutsava/mcp_config.json` |
| `access/` | What you allowed agents ([Permissions](docs/guides/permissions.md)) |
| `permissions.json` | How often a day a tool may be used |
| `events_config.json` | Which event sources run, and their tuning |

Inside each workspace, everything yuyutsava writes lives under
`<workspace>/.yuyutsava/` — scratch sandbox, reusable scripts, deliverables,
`ChangeLog.md` / `Assumptions.md` / `workspace_memory.md`, workspace skills
and an optional workspace-level `mcp_config.json`. It carries its own `*`
`.gitignore`, so none of it is ever committed.

Full schemas and examples: **[docs/reference/configuration.md](docs/reference/configuration.md)**.

---

## Documentation

Start at **[docs/](docs/README.md)**.

| | |
|---|---|
| [Architecture overview](docs/architecture/overview.md) | The whole system, both modes, all subsystems |
| [Daemon flows](docs/architecture/daemon.md) | Boot, events, triage, orchestration, shutdown |
| [Transport](docs/architecture/transport.md) | Wire level — SSE/WebSocket frames, the voice PCM path |
| [`/v1` API](docs/reference/api-v1.md) | The daemon's HTTP contract |
| [Code review](docs/code-review/) | Versioned reviews: findings, metrics, remediation and what is carried |
| [Architecture decisions](docs/architecture/decisions/) | The ADRs behind today's structure |

---

## Project layout

```
yuyutsava/
  core/          agent construction, engine, streaming, config
  llm/           provider layer — one module per provider, plus quirks
  cli/           terminal entry point and rich REPL
  daemon/        always-on process: web server, orchestrator, triage
  agents/        task runner, orchestrator, tinker, subagents
  ports/         dependency-free protocols (the acyclic layer)
  policy/        cross-cutting policy in our own types, not the framework's
  storage/       SQLite/Postgres behind one dialect adapter
  context/       compaction and tool-result offloading
  memory/        semantic long-term memory (pgvector)
  retrieval/     shared retrieval base for memory and skills
  events/        bus, store, sources, registry
  mcp/           MCP client manager, tool adapter, scoping
  todoboard/     planning surface, cards, artifact blocks
  artifacts/     non-card artifact store for chat and voice
  voice/         STT/TTS/wake backends, VAD, earcons, synthesis, announcer
  conversation/  I/O-agnostic turn loop shared by CLI, app and voice
  skills/        SKILL.md pattern library
  visuals/       delivery-agnostic rendering library
  platform/      the ONE place OS-specific primitives live
  consent/       allowlist / risk-gated consent engine
electron-app/    desktop client (React + Vite + Electron)
docs/            documentation
test/            tests
```

---

## Working on YUYUTSAVA

For changing the code, or running the desktop app:

```bash
git clone https://github.com/Abhinav210310453045/YUYUTSAVA-backend.git
cd YUYUTSAVA-backend
python scripts/install.py              # the desktop app and the `yuyutsava` command
```

Any Python can run the installer; it fetches 3.11 for YUYUTSAVA itself. It installs from
`uv.lock` with every feature, and is also how to update after a pull:

```bash
python scripts/install.py --ui         # the desktop app only
python scripts/install.py --cli        # the `yuyutsava` command only
python scripts/install.py --extra dev  # plus the test tools
python scripts/install.py --lean       # without the optional features
python scripts/install.py --doctor     # check this machine, install nothing
```

`--ui` sets up the checkout's `.venv`, which the desktop app runs its daemon in, without
ever removing anything already there. `--cli` puts an editable `yuyutsava` on your PATH,
constrained to the lock. Don't install a checkout with `uv sync`, `pipx install -e .` or a
bare `uv tool install -e .`: the first uninstalls every optional feature it isn't told
about, and the others resolve versions the tests never ran. Here a `.env` works too;
[.env.example](.env.example) lists every variable.

**If the install fails**, run `python scripts/install.py --doctor`: it reports what about
this machine would break an install, each as a problem and a fix. The two that have
actually bitten someone:

- **A `.venv` inside OneDrive, Dropbox or Google Drive.** Sync takes ownership of
  installed files, and because uv hardlinks out of its cache, one synced `.venv` turns
  that shared cache into cloud placeholders for *every* project on the machine, after
  which Windows refuses to link them (`os error 396`). Installs here copy instead of
  linking, so they survive it; keep virtualenvs out of synced folders anyway.
- **The wrong interpreter.** Both installs are pinned to `.python-version`, so uv never
  picks the machine's newest Python, which may have no wheel for a pinned dependency.

When something it recognises goes wrong, the installer says so in plain terms and offers
the exact repair. `--heal=ask` is the default and waits for you; `--heal=auto` doesn't
ask; `--heal=never` exits 3 and prints the command for whatever is driving it (that is
how the desktop app asks you in a dialog).

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) says how
branches and version numbers go together, and what to run before you open one.

---

## Acknowledgements

Built on [LangGraph](https://github.com/langchain-ai/langgraph),
[LangChain](https://github.com/langchain-ai/langchain) and
[deepagents](https://github.com/langchain-ai/deepagents), and speaks the
[Model Context Protocol](https://modelcontextprotocol.io/).

---

## License

Licensed under the [Apache License 2.0](LICENSE).

Copyright 2026 Abhinav. See [NOTICE](NOTICE) for attribution and third-party
dependency notes, including the LGPL position on `pynput` and `psycopg`.
