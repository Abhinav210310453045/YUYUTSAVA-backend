"""The one place a configurable setting is declared.

Every surface that asks about a setting reads this catalog, so adding one is a
single entry here and nothing else:

* the first-run wizard (:mod:`yuyutsava.cli.setup_wizard.full`), through
  :attr:`ConfigVar.question`, :attr:`ConfigVar.required`, :attr:`ConfigVar.check`
  and :attr:`ConfigVar.service`;
* ``yuyutsava config``, the same entries one at a time;
* ``~/.yuyutsava/settings.toml`` (:mod:`yuyutsava.config.settings_file`), whose
  tables are these groups' :attr:`ConfigGroup.slug`;
* the desktop Settings form, over ``GET /config/schema`` — which is why this
  catalog was written: the old form hardcoded a stale subset and drifted from
  the daemon.

Each entry mirrors ``.env.example`` and the defaults baked into the settings
loaders (``core/config.py`` etc.). Models are **not** here: they live in
``models.toml``, changed through ``/models`` (Settings -> Models).

``reload_class`` tells the UI what applying a change requires:

* ``hot``               — applied live, no restart (events/MCP config; not env).
* ``restart_resume``    — graceful restart; an in-flight task resumes from its
                          last LangGraph checkpoint. The default for env vars.
* ``restart_no_resume`` — graceful restart, but the change invalidates the
                          checkpoint store or the connection the UI talks to
                          (storage backend / DB paths / port / host), so an
                          in-flight task re-runs from scratch.

The endpoint returns metadata only — never secret *values*. The renderer
overlays the user's current values (read from ``~/.yuyutsava/.env``).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from yuyutsava.config.network import DEFAULT_DAEMON_PORT

# reload_class constants
HOT = "hot"
RESTART_RESUME = "restart_resume"
RESTART_NO_RESUME = "restart_no_resume"


@dataclass(frozen=True)
class ConfigVar:
    key: str
    label: str
    type: str = "text"  # text | number | password | select | toggle
    default: str = ""
    secret: bool = False
    reload_class: str = RESTART_RESUME
    options: list[str] = field(default_factory=list)
    placeholder: str = ""
    help: str = ""
    # When set, the UI only shows this field if settings[depends_key] == depends_value.
    depends_key: str = ""
    depends_value: str = ""
    #: The whole sentence the wizard asks. Empty means the wizard never asks for
    #: it and it is reached through ``yuyutsava config set`` or the Settings form.
    question: str = ""
    #: Asked outright in its section; the rest are offered.
    required: bool = False
    #: The probe in :mod:`yuyutsava.config.checks` that says whether this works, by
    #: name. Read it through :meth:`check_for`: an answer that turns the thing off
    #: has nothing to check.
    check: str = ""
    #: The container service this needs before it can work, by name: ``postgres``,
    #: ``kroki`` or ``langfuse`` (:mod:`yuyutsava.setup.containers`). Read it
    #: through :meth:`service_for`.
    service: str = ""
    #: Where each of :attr:`options` is a different thing: its own probe and
    #: container, by option. One that is not named needs neither.
    checks: dict[str, str] = field(default_factory=dict)
    services: dict[str, str] = field(default_factory=dict)
    #: The setting that holds the address of one that runs somewhere else.
    address_key: str = ""
    #: What each of :attr:`options` is called to a person, and when to choose it.
    option_words: dict[str, str] = field(default_factory=dict)
    option_hints: dict[str, str] = field(default_factory=dict)
    #: Fine tuning most people never touch: one step further away on every surface.
    #: Set from :data:`_EVERYDAY`, so a new setting starts out of the way.
    advanced: bool = True

    def words(self, value: str) -> str:
        """*value* as a person would say it; never use it on a secret."""
        if self.type == "toggle" and value:
            return "On" if value.strip().lower() in ("1", "true", "yes", "on") else "Off"
        return self.option_words.get(value, value)

    def check_for(self, value: str) -> str:
        """The probe for this *answer*; empty when it needs nothing to work."""
        return self._for(value, self.check, self.checks)

    def service_for(self, value: str) -> str:
        """The container this *answer* needs; empty when it needs none."""
        return self._for(value, self.service, self.services)

    def _for(self, value: str, always: str, by_option: dict[str, str]) -> str:
        if by_option:
            return by_option.get(value or self.default, "")
        return always if value and self.words(value) != "Off" else ""

    @property
    def every_service(self) -> tuple[str, ...]:
        """Every container any answer needs."""
        return tuple(dict.fromkeys(filter(None, (self.service, *self.services.values()))))


@dataclass(frozen=True)
class ConfigGroup:
    name: str
    vars: list[ConfigVar]
    #: What it is called on screen, and what it is for. ``name`` when there is no title.
    title: str = ""
    about: str = ""

    @property
    def slug(self) -> str:
        """The name as ``settings.toml`` spells it: ``Execution & Docker`` is ``execution``."""
        return slug_of(self.name)


def slug_of(name: str) -> str:
    """A group name as a table name: lower case, first word of an ``&`` pair."""
    return name.split("&")[0].strip().lower().replace(" ", "-")


# Ordered groups. Keep the order user-friendly: most-touched first. Models are not
# here: they live in models.toml, changed through /models (Settings → Models).
_GROUPS: list[ConfigGroup] = [
    ConfigGroup(
        "Daemon",
        [
            ConfigVar(
                "YUYUTSAVA_DAEMON_PORT",
                "Port",
                "number",
                default=str(DEFAULT_DAEMON_PORT),
                reload_class=RESTART_NO_RESUME,
                placeholder=str(DEFAULT_DAEMON_PORT),
                help="The app reconnects on the new port after restart.",
            ),
            ConfigVar(
                "YUYUTSAVA_DAEMON_HOST",
                "Host",
                default="127.0.0.1",
                reload_class=RESTART_NO_RESUME,
                placeholder="127.0.0.1",
            ),
            ConfigVar(
                "YUYUTSAVA_PROPOSAL_EXPIRY_SEC",
                "Proposal expiry (seconds)",
                "number",
                default="300",
                placeholder="300",
            ),
            ConfigVar(
                "YUYUTSAVA_HEARTBEAT_SEC",
                "Heartbeat interval (seconds)",
                "number",
                default="30",
                placeholder="30",
            ),
            ConfigVar(
                "YUYUTSAVA_ASYNC_SUBAGENTS",
                "Background tasks",
                "toggle",
                default="1",
                help="Lets agents keep working on something while you do something else.",
            ),
            ConfigVar(
                "YUYUTSAVA_ORCHESTRATOR_TOKEN_BUDGET",
                "Orchestrator token budget",
                "number",
                default="60000",
                placeholder="60000",
            ),
            ConfigVar(
                "YUYUTSAVA_SUBAGENT_TOKEN_BUDGET",
                "Subagent token budget",
                "number",
                default="60000",
                placeholder="60000",
            ),
            ConfigVar(
                "YUYUTSAVA_API_TOKEN",
                "API token",
                "password",
                secret=True,
                help="Optional bearer token; required for non-loopback binds.",
            ),
            ConfigVar(
                "YUYUTSAVA_DAEMON_URL",
                "Daemon address",
                placeholder="http://127.0.0.1:7654",
                help="Where `yuyutsava attach` finds the daemon. Empty finds the one on this computer.",
            ),
            ConfigVar(
                "YUYUTSAVA_CORS_ORIGINS",
                "Other websites allowed to connect",
                placeholder="https://example.com",
                help="Comma-separated. This computer is always allowed.",
            ),
            ConfigVar(
                "YUYUTSAVA_ALLOWED_HOSTS",
                "Names a proxy uses for this computer",
                placeholder="yuyutsava.example.com",
                help="Comma-separated. For HTTPS or Tailscale in front of YUYUTSAVA. "
                "Whoever comes in under these names needs the API token.",
            ),
            ConfigVar(
                "YUYUTSAVA_DB_API_ENABLED",
                "Database viewer",
                "toggle",
                default="true",
                help="Lets the app show what is stored. It can only read.",
            ),
            ConfigVar("YUYUTSAVA_OUTPUT_DIR", "Output directory"),
        ],
    ),
    ConfigGroup(
        "Search",
        [
            ConfigVar(
                "TAVILY_API_KEY",
                "Tavily API key",
                "password",
                secret=True,
                placeholder="tvly-...",
                help="Lets agents search the web. There is a free plan at https://tavily.com.",
                question="Your Tavily API key, for web search",
                check="tavily",
            ),
            ConfigVar(
                "EXA_API_KEY",
                "Exa API key",
                "password",
                secret=True,
                help="Lets agents find pages like one you already have. Keys at https://exa.ai.",
                question="Your Exa API key, for finding pages like one you already have",
                check="exa",
            ),
        ],
    ),
    ConfigGroup(
        "Diagrams",
        [
            ConfigVar(
                "YUYUTSAVA_KROKI_URL",
                "Diagram service",
                default="http://localhost:8000",
                placeholder="http://localhost:8000",
                help="Only for diagrams written in PlantUML or D2. The app draws "
                "flowcharts, charts and tables itself. `yuyutsava setup --section "
                "diagrams` starts one, or use https://kroki.io, which sends your "
                "diagrams to a public server.",
                question="Where should PlantUML and D2 diagrams be drawn?",
                check="kroki",
                service="kroki",
            ),
        ],
    ),
    ConfigGroup(
        "Execution & Docker",
        [
            ConfigVar(
                "YUYUTSAVA_PERMISSIONS_LEVEL",
                "What agents may do without asking",
                "select",
                default="standard",
                options=["standard", "careful", "read_only"],
                help="A project or a chat can have its own: `yuyutsava permissions level`.",
            ),
            ConfigVar(
                "YUYUTSAVA_EXECUTION",
                "Sandbox for commands",
                "select",
                default="local",
                options=["local", "docker"],
            ),
            ConfigVar(
                "YUYUTSAVA_BASH_TIMEOUT",
                "Longest command in the app (seconds)",
                "number",
                default="300",
                placeholder="300",
                help="In the terminal, use `--bash-timeout`.",
            ),
            ConfigVar(
                "YUYUTSAVA_MCP_START_TIMEOUT_SEC",
                "Wait for an MCP server to start (seconds)",
                "number",
                default="60",
                placeholder="60",
            ),
            ConfigVar(
                "YUYUTSAVA_SANDBOX_DIR",
                "Scratch folder",
                help="Where agents keep temporary files. Empty uses .yuyutsava/sandbox in the folder you work in.",
            ),
            ConfigVar(
                "YUYUTSAVA_DOCKER_IMAGE",
                "Docker image",
                default="yuyutsava-sandbox:local",
                placeholder="yuyutsava-sandbox:local",
            ),
            ConfigVar(
                "YUYUTSAVA_DOCKER_MEMORY", "Memory limit", default="512m", placeholder="512m"
            ),
            ConfigVar("YUYUTSAVA_DOCKER_CPUS", "CPU limit", default="1.0", placeholder="1.0"),
            ConfigVar(
                "YUYUTSAVA_DOCKER_PIDS_LIMIT",
                "PIDs limit",
                "number",
                default="100",
                placeholder="100",
            ),
        ],
    ),
    ConfigGroup(
        "Context",
        [
            ConfigVar(
                "YUYUTSAVA_CONTEXT_MAX_INPUT_TOKENS",
                "Max input tokens",
                "number",
                default="128000",
                placeholder="128000",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_COMPACT_FRACTION",
                "Compact fraction",
                default="0.7",
                placeholder="0.7",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_KEEP_MESSAGES",
                "Keep recent messages",
                "number",
                default="20",
                placeholder="20",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_OFFLOAD_THRESHOLD_CHARS",
                "Tool-result offload threshold (chars)",
                "number",
                default="20000",
                placeholder="20000",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_ALWAYS_OFFLOAD_PREFIXES",
                "Always-offload tool prefixes",
                default="ws_",
                placeholder="ws_,db_",
                help="Comma-separated tool-name prefixes whose results are always "
                "offloaded regardless of size (the Context REPL). Default ws_ "
                "covers web search.",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_SEMANTIC_RECALL",
                "Look things up in saved results",
                "toggle",
                default="on",
                help="Long web pages and files are kept out of the chat. With this "
                "on, the agent can search them again instead of re-reading them.",
            ),
            ConfigVar(
                "YUYUTSAVA_SEARCH_WORDS",
                "Find old chats and notes by other words",
                "toggle",
                default="on",
                help="Now and then, a short call to the Summaries model adds similar "
                "words to notes you type and to older messages, so asking about "
                "a fitness centre finds your note about a gym. Off, only the exact "
                "words match. Not used when embeddings are set up.",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_PIN_FIRST_MESSAGES",
                "Pin first messages",
                "number",
                default="2",
                placeholder="2",
            ),
            ConfigVar(
                "YUYUTSAVA_CONTEXT_SUMMARIZER_INPUT_TOKENS",
                "Summarizer input tokens",
                "number",
                default="12000",
                placeholder="12000",
            ),
        ],
    ),
    ConfigGroup(
        "Memory & Embeddings",
        [
            ConfigVar(
                "YUYUTSAVA_MEMORY_ENABLED",
                "Remember across chats",
                "toggle",
                default="1",
                help="Facts and preferences you tell it, and how past tasks ended. "
                "Kept on this computer.",
            ),
            ConfigVar(
                "YUYUTSAVA_MEMORY_TOP_K",
                "Memory recall top-K",
                "number",
                default="5",
                placeholder="5",
            ),
            ConfigVar(
                "YUYUTSAVA_MEMORY_MIN_SCORE",
                "Closeness needed to recall a memory",
                "number",
                default="0.3",
                placeholder="0.3",
                help="From 0 to 1. Higher recalls fewer, closer ones.",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_MEMORY_DEDUP",
                "Closeness that counts as the same memory",
                "number",
                default="0.97",
                placeholder="0.97",
                help="From 0 to 1. A new memory this close to an old one is not saved twice.",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_EMBEDDINGS",
                "Search by meaning",
                "toggle",
                default="1",
                help="Uses the embedding model below, which has to be running. Off, "
                "Postgres finds things by their words, as storage on this computer does.",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_EMBED_MODEL",
                "Embedding model",
                default="nomic-embed-text",
                placeholder="nomic-embed-text",
                help="Must output 768-dim vectors.",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "EMBED_LLM_PROVIDER",
                "Embedder provider",
                default="ollama",
                placeholder="ollama",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "EMBED_BASE_URL",
                "Embedder base URL",
                default="http://localhost:11434/v1",
                placeholder="http://localhost:11434/v1",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "EMBED_API_KEY",
                "Embedder API key",
                "password",
                secret=True,
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_EMBED_CLOUD_URL",
                "Backup embedder address",
                help="Used when the embedder above does not answer. It must serve the same model.",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_EMBED_CLOUD_KEY",
                "Backup embedder API key",
                "password",
                secret=True,
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
        ],
    ),
    ConfigGroup(
        "Model Routing",
        [
            ConfigVar("YUYUTSAVA_MODEL_ROUTING", "Complexity-based routing", "toggle", default="0"),
            ConfigVar(
                "YUYUTSAVA_ROUTING_THRESHOLDS",
                "Routing thresholds",
                placeholder="comma-separated complexity cut points",
            ),
        ],
    ),
    ConfigGroup(
        "Storage",
        [
            ConfigVar(
                "YUYUTSAVA_STORAGE_BACKEND",
                "Where chats are kept",
                "select",
                default="sqlite",
                options=["sqlite", "postgres"],
                reload_class=RESTART_NO_RESUME,
                help="Changing it later starts empty: chats are not copied from one to the other.",
                question="Where should YUYUTSAVA keep your chats and memory?",
                required=True,
                checks={"sqlite": "sqlite", "postgres": "postgres"},
                services={"postgres": "postgres"},
                address_key="YUYUTSAVA_PG_DSN",
            ),
            ConfigVar(
                "YUYUTSAVA_PG_DSN",
                "Postgres address",
                "password",
                secret=True,
                reload_class=RESTART_NO_RESUME,
                placeholder="postgresql://yuyutsava:yuyutsava@127.0.0.1:5435/yuyutsava",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_PG_POOL_MIN",
                "PG pool min",
                "number",
                default="1",
                reload_class=RESTART_NO_RESUME,
                placeholder="1",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_PG_POOL_MAX",
                "PG pool max",
                "number",
                default="10",
                reload_class=RESTART_NO_RESUME,
                placeholder="10",
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_STORAGE_REQUIRE",
                "Require Postgres (no SQLite fallback)",
                "toggle",
                default="0",
                reload_class=RESTART_NO_RESUME,
                depends_key="YUYUTSAVA_STORAGE_BACKEND",
                depends_value="postgres",
            ),
            ConfigVar(
                "YUYUTSAVA_HOME",
                "Home directory",
                reload_class=RESTART_NO_RESUME,
                placeholder="~/.yuyutsava",
            ),
        ],
    ),
    ConfigGroup(
        "Resources",
        [
            ConfigVar(
                "YUYUTSAVA_RES_CPU_HIGH_PCT",
                "CPU high watermark (%)",
                "number",
                default="85.0",
                placeholder="85.0",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_MEM_MIN_MB",
                "Min free memory (MB)",
                "number",
                default="1024",
                placeholder="1024",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_DISK_MIN_GB",
                "Min free disk (GB)",
                "number",
                default="5.0",
                placeholder="5.0",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_SAMPLE_SEC",
                "Sample interval (s)",
                "number",
                default="5.0",
                placeholder="5.0",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_DEFER_MAX_SEC",
                "Max deferral (s)",
                "number",
                default="600.0",
                placeholder="600.0",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_HEAVY_COMPLEXITY",
                "Heavy-task complexity",
                "number",
                default="4",
                placeholder="4",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_HEAVY_HINTS",
                "Heavy-task hint keywords",
                placeholder="comma-separated keywords",
            ),
            ConfigVar(
                "YUYUTSAVA_MAX_HEAVY_TASKS",
                "Heavy tasks at the same time",
                "number",
                default="1",
                placeholder="1",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_EMIT_SEC",
                "Refresh the usage display every (s)",
                "number",
                default="10.0",
                placeholder="10.0",
            ),
            ConfigVar(
                "YUYUTSAVA_RES_DOCKER_STATS", "Count what containers use", "toggle", default="0"
            ),
        ],
    ),
    ConfigGroup(
        "Voice",
        [
            ConfigVar(
                "STT_PROVIDER",
                "Speech-to-text",
                "select",
                default="faster_whisper",
                options=["faster_whisper", "groq"],
            ),
            ConfigVar(
                "FASTER_WHISPER_MODEL",
                "faster-whisper model",
                default="base",
                placeholder="base",
                depends_key="STT_PROVIDER",
                depends_value="faster_whisper",
            ),
            ConfigVar(
                "FASTER_WHISPER_LANGUAGE",
                "Language you speak",
                default="en",
                placeholder="en",
                help="A language code such as en, hi or de.",
                depends_key="STT_PROVIDER",
                depends_value="faster_whisper",
            ),
            ConfigVar(
                "GROQ_WHISPER_MODEL",
                "Groq Whisper model",
                default="whisper-large-v3",
                placeholder="whisper-large-v3",
                depends_key="STT_PROVIDER",
                depends_value="groq",
            ),
            ConfigVar(
                "YUYUTSAVA_STT_MIN_CONFIDENCE",
                "Min ASR confidence",
                "number",
                default="0.35",
                placeholder="0.35",
                help="Below this faster-whisper confidence (0–1) the user is "
                "asked to repeat instead of running the agent on a garbled "
                "transcript. Set 0 to disable. Ignored by Groq (no signal).",
            ),
            ConfigVar(
                "TTS_PROVIDER",
                "Text-to-speech",
                "select",
                default="piper",
                options=["piper", "elevenlabs"],
            ),
            ConfigVar(
                "PIPER_MODEL", "Piper model", depends_key="TTS_PROVIDER", depends_value="piper"
            ),
            ConfigVar(
                "PIPER_MODEL_CONFIG",
                "Piper model settings file",
                help="Only when it is not beside the model.",
                depends_key="TTS_PROVIDER",
                depends_value="piper",
            ),
            ConfigVar(
                "MAC_SAY_VOICE",
                "Mac voice",
                placeholder="Samantha",
                help="Used on a Mac when no Piper model is set. `say -v ?` lists them.",
                depends_key="TTS_PROVIDER",
                depends_value="piper",
            ),
            ConfigVar(
                "ELEVENLABS_API_KEY",
                "ElevenLabs API key",
                "password",
                secret=True,
                depends_key="TTS_PROVIDER",
                depends_value="elevenlabs",
            ),
            ConfigVar(
                "ELEVENLABS_VOICE_ID",
                "ElevenLabs voice id",
                default="21m00Tcm4TlvDq8ikWAM",
                depends_key="TTS_PROVIDER",
                depends_value="elevenlabs",
            ),
            # Edited via the wake-word list editor, which pushes the new list to the
            # voice events-source params for hot-apply (no restart) — hence HOT.
            ConfigVar(
                "WAKE_WORDS",
                "Wake words",
                default="hey_jarvis",
                reload_class=HOT,
                placeholder="comma-separated",
            ),
            ConfigVar("WAKE_THRESHOLD", "Wake threshold", default="0.5", placeholder="0.5"),
            ConfigVar(
                "YUYUTSAVA_VOICE_BARGE_IN",
                "Interrupt by talking",
                "toggle",
                default="0",
                help="Off, the microphone waits while a reply is spoken and the Stop button interrupts it.",
            ),
            ConfigVar(
                "YUYUTSAVA_VAD_SILENCE_MS",
                "Silence that ends your turn (ms)",
                "number",
                default="2000",
                placeholder="2000",
            ),
            ConfigVar(
                "YUYUTSAVA_VAD_ENERGY",
                "Quietest speech to listen to",
                "number",
                default="1000",
                placeholder="1000",
                help="Raise it in a noisy room.",
            ),
            ConfigVar(
                "YUYUTSAVA_VOICE_POST_SPEAK_GRACE_SEC",
                "Wait after a reply before listening (s)",
                "number",
                default="1.2",
                placeholder="1.2",
                help="Raise it if YUYUTSAVA hears itself. Not used with interrupting by talking.",
            ),
            ConfigVar(
                "YUYUTSAVA_MIC_TUNE_LOG",
                "Mic tune score logging",
                "toggle",
                default="0",
                help="Log periodic wake-word peak scores to the voice log for "
                "tuning the mic threshold. Off by default; these lines "
                "flood the log when enabled.",
            ),
        ],
    ),
    ConfigGroup(
        "Terminal",
        [
            ConfigVar(
                "YUYUTSAVA_THEME",
                "Terminal colours",
                "select",
                options=["dark", "light"],
                help="Which background your terminal has. Worked out for you unless you choose.",
            ),
            ConfigVar(
                "YUYUTSAVA_REPL_DASHBOARD",
                "Split view with the context panel",
                "toggle",
                default="1",
                help="Off, a chat keeps the terminal's own scrolling and selection.",
            ),
            ConfigVar(
                "YUYUTSAVA_REPL_RICH",
                "Formatted replies",
                "toggle",
                default="1",
                help="Off prints plain text.",
            ),
            ConfigVar(
                "YUYUTSAVA_REPL_SMOOTH", "Show replies as steady typing", "toggle", default="1"
            ),
            ConfigVar(
                "YUYUTSAVA_REPL_SMOOTH_CPS",
                "Typing speed (characters a second)",
                "number",
                default="180",
                placeholder="180",
            ),
            ConfigVar(
                "YUYUTSAVA_REPL_RING",
                "Tool results kept for /expand",
                "number",
                default="50",
                placeholder="50",
            ),
            ConfigVar(
                "YUYUTSAVA_REPL_RING_ENTRY_KB",
                "Largest kept result (KB)",
                "number",
                default="100",
                placeholder="100",
            ),
        ],
    ),
    ConfigGroup(
        "Notifications",
        [
            ConfigVar(
                "YUYUTSAVA_TELEGRAM_BOT_TOKEN", "Telegram bot token", "password", secret=True
            ),
            ConfigVar(
                "YUYUTSAVA_TELEGRAM_CHAT_IDS",
                "Telegram chat IDs",
                placeholder="comma-separated chat ids",
            ),
        ],
    ),
    ConfigGroup(
        "Observability",
        [
            ConfigVar(
                "LANGFUSE_ENABLED",
                "Langfuse tracing",
                "toggle",
                default="1",
                help="Langfuse records every model call so a run can be read back later. "
                "Its stack is ClickHouse, Redis and MinIO beside Postgres, and its web "
                "container takes host port 3000 -- the same port most frontend dev "
                "servers want.",
                question="Record model calls to Langfuse?",
                check="langfuse",
                service="langfuse",
            ),
            ConfigVar(
                "LANGFUSE_PUBLIC_KEY",
                "Langfuse public key",
                "password",
                secret=True,
                placeholder="pk-lf-...",
            ),
            ConfigVar(
                "LANGFUSE_SECRET_KEY",
                "Langfuse secret key",
                "password",
                secret=True,
                placeholder="sk-lf-...",
            ),
            ConfigVar(
                "LANGFUSE_HOST",
                "Langfuse host",
                default="http://localhost:3000",
                placeholder="http://localhost:3000",
            ),
        ],
    ),
]


#: The settings people do change. Everything else is ``advanced``: it works as it is,
#: and nobody should have to read past it.
_EVERYDAY = frozenset(
    {
        "ELEVENLABS_API_KEY",
        "ELEVENLABS_VOICE_ID",
        "EXA_API_KEY",
        "FASTER_WHISPER_LANGUAGE",
        "LANGFUSE_ENABLED",
        "LANGFUSE_HOST",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "MAC_SAY_VOICE",
        "PIPER_MODEL",
        "STT_PROVIDER",
        "TAVILY_API_KEY",
        "TTS_PROVIDER",
        "WAKE_WORDS",
        "YUYUTSAVA_ASYNC_SUBAGENTS",
        "YUYUTSAVA_PERMISSIONS_LEVEL",
        "YUYUTSAVA_BASH_TIMEOUT",
        "YUYUTSAVA_DAEMON_PORT",
        "YUYUTSAVA_EMBEDDINGS",
        "YUYUTSAVA_EXECUTION",
        "YUYUTSAVA_KROKI_URL",
        "YUYUTSAVA_MEMORY_ENABLED",
        "YUYUTSAVA_MODEL_ROUTING",
        "YUYUTSAVA_OUTPUT_DIR",
        "YUYUTSAVA_PG_DSN",
        "YUYUTSAVA_REPL_DASHBOARD",
        "YUYUTSAVA_REPL_SMOOTH",
        "YUYUTSAVA_STORAGE_BACKEND",
        "YUYUTSAVA_TELEGRAM_BOT_TOKEN",
        "YUYUTSAVA_TELEGRAM_CHAT_IDS",
        "YUYUTSAVA_THEME",
        "YUYUTSAVA_VOICE_BARGE_IN",
    }
)

#: What each choice is called, by variable.
_OPTION_WORDS: dict[str, dict[str, str]] = {
    "STT_PROVIDER": {
        "faster_whisper": "Faster Whisper, on this computer",
        "groq": "Groq, online",
    },
    "TTS_PROVIDER": {"piper": "On this computer", "elevenlabs": "ElevenLabs, online"},
    "YUYUTSAVA_PERMISSIONS_LEVEL": {
        "standard": "Work in the project, ask before anything else",
        "careful": "Ask before every change and command too",
        "read_only": "Only read: change nothing, run nothing",
    },
    "YUYUTSAVA_EXECUTION": {"local": "This computer's own", "docker": "Docker"},
    "YUYUTSAVA_STORAGE_BACKEND": {
        "sqlite": "On this computer",
        "postgres": "In a Postgres database",
    },
    "YUYUTSAVA_THEME": {"dark": "Dark", "light": "Light"},
}

#: When to choose it, by variable.
_OPTION_HINTS: dict[str, dict[str, str]] = {
    "YUYUTSAVA_STORAGE_BACKEND": {
        "sqlite": "Recommended. Nothing to install",
        "postgres": "For running YUYUTSAVA on a server",
    },
}

#: Each group's title and what it is for.
_GROUP_TEXT: dict[str, tuple[str, str]] = {
    "Daemon": ("Service settings", "How the background service runs."),
    "Search": ("Web search", "Keys for the search services."),
    "Diagrams": ("Diagrams", "The service that draws PlantUML, D2 and similar."),
    "Execution & Docker": ("Running commands", "Where agents run commands."),
    "Context": ("Long chats", "How a long chat is kept within what a model can read."),
    "Memory & Embeddings": ("Memory", "Lets it recall earlier work across chats."),
    "Model Routing": ("Automatic model choice", "Sends simple requests to a cheaper model."),
    "Storage": ("Storage", "Where your chats and memory are kept."),
    "Resources": ("Busy computer", "When to hold back heavy work."),
    "Voice": ("Speech", "How it hears you and how it sounds."),
    "Terminal": ("Terminal", "How a chat looks when you run it in a terminal."),
    "Notifications": ("Telegram alerts", "Hear from YUYUTSAVA when you are away."),
    "Observability": ("Tracing", "Keeps a record of each run in Langfuse."),
}


def _finished(found: ConfigGroup) -> ConfigGroup:
    title, about = _GROUP_TEXT.get(found.name, ("", ""))
    shown = [
        replace(
            v,
            advanced=v.key not in _EVERYDAY,
            option_words=_OPTION_WORDS.get(v.key, {}),
            option_hints=_OPTION_HINTS.get(v.key, {}),
        )
        for v in found.vars
    ]
    return replace(found, vars=shown, title=title or found.name, about=about)


_GROUPS = [_finished(found) for found in _GROUPS]


_PATH = "moves one file; YUYUTSAVA_HOME moves all of them"
_TUNING = "a measured value for one detector, not a preference"
_DEBUG = "for finding faults in YUYUTSAVA itself; set it in the shell for one run"
_PLUMBING = "set by YUYUTSAVA for its own processes"

#: Variables the code reads that are not offered as settings, each with the reason.
#: ``test/config/test_every_setting_is_declared.py`` fails on one that is in neither
#: list, so a new setting cannot be reachable only by reading the source.
INTERNAL: dict[str, str] = {
    "YUYUTSAVA_ALLOW_BLOCKING": _DEBUG,
    "YUYUTSAVA_DEBUG_PLUMBING": _DEBUG,
    "YUYUTSAVA_DEBUG_PROMPT": _DEBUG,
    "YUYUTSAVA_DEBUG_PROMPT_DUMP": _DEBUG,
    "YUYUTSAVA_VOICE_LOG_LEVEL": _DEBUG,
    "YUYUTSAVA_BLOBS_DIR": _PATH,
    "YUYUTSAVA_CHANNELS_CONFIG": _PATH,
    "YUYUTSAVA_CHECKPOINTS_DB": _PATH,
    "YUYUTSAVA_EARCONS_DIR": _PATH,
    "YUYUTSAVA_EVENTS_CONFIG": _PATH,
    "YUYUTSAVA_INTERRUPTS_DB": _PATH,
    "YUYUTSAVA_RUN": _PLUMBING,
    "YUYUTSAVA_SANDBOX": _PLUMBING,
    "YUYUTSAVA_SESSIONS_DB": _PATH,
    "YUYUTSAVA_STATE_DB": _PATH,
    "FASTER_WHISPER_VAD_FILTER": _TUNING,
    "FASTER_WHISPER_VAD_THRESHOLD": _TUNING,
    "YUYUTSAVA_BARGE_GRACE_SEC": _TUNING,
    "YUYUTSAVA_VAD_AGGRESSIVENESS": _TUNING,
    "YUYUTSAVA_VAD_BARGE_ENERGY": _TUNING,
    "YUYUTSAVA_VAD_BARGE_FRAMES": _TUNING,
    "YUYUTSAVA_VAD_MIN_UTTERANCE_MS": _TUNING,
    "YUYUTSAVA_LOADED_SETTINGS": _PLUMBING,
    "YUYUTSAVA_PRESENCE_ONLY_ASK_IF_POSSIBLE": _PLUMBING,
    "YUYUTSAVA_PRESENCE_REASON": _PLUMBING,
    "YUYUTSAVA_WORKSPACE": "a placeholder in mcp_config.json, not a variable to set",
    "YUYUTSAVA_CLI_LABEL": "the --label option of `yuyutsava attach`",
    "YUYUTSAVA_DAEMON_OPEN_BROWSER": "from the browser interface, which is gone",
    "YUYUTSAVA_EMBED_PREFIXES": "follows from the embedding model",
    "YUYUTSAVA_SESSIONS_BACKEND": "follows from YUYUTSAVA_STORAGE_BACKEND, the one to set",
    "YUYUTSAVA_SESSIONS_BUSY_TIMEOUT_MS": "a database lock wait, not a preference",
    "YUYUTSAVA_SKIP_SETUP": "for scripts, which set it in the shell",
    "LANGFUSE_TIMEOUT": "a network wait, not a preference",
    "VERTEX_MAX_RETRIES": "when a provider stays busy the chat asks what to do",
    "VERTEX_RETRY_BUDGET_SEC": "when a provider stays busy the chat asks what to do",
    "WAKE_PROVIDER": "there is one, openwakeword",
}


def config_groups() -> list[ConfigGroup]:
    """The ordered config-variable catalog (metadata only, no values)."""
    return _GROUPS


def group(name: str) -> ConfigGroup:
    """One group by its name or its slug; raises :class:`KeyError` if there is none."""
    wanted = slug_of(name)
    for found in _GROUPS:
        if found.slug == wanted:
            return found
    raise KeyError(f"no settings group called {name!r}")


def variable(key: str) -> ConfigVar:
    """One variable by its name; raises :class:`KeyError` if the catalog has none."""
    for found in _GROUPS:
        for var in found.vars:
            if var.key == key:
                return var
    raise KeyError(f"{key} is not a setting YUYUTSAVA knows (see `yuyutsava config list`)")


def known_keys() -> frozenset[str]:
    """Every variable name the catalog declares."""
    return frozenset(var.key for found in _GROUPS for var in found.vars)


def group_of(key: str) -> ConfigGroup:
    """The group *key* belongs to; raises :class:`KeyError` if the catalog has none."""
    for found in _GROUPS:
        if any(var.key == key for var in found.vars):
            return found
    raise KeyError(f"{key} is not a setting YUYUTSAVA knows (see `yuyutsava config list`)")
