"""
YUYUTSAVA — command-line AI agent that executes natural language tasks.

This file is the entry-point: build the argparse parser, dispatch to the
handler in ``cli/commands/*``. All the actual work lives in those handlers
(chat, sessions, prefs, scenarios). Procedural by design: parse, then hand off.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import io
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from yuyutsava.aio import run as aio_run
from yuyutsava.cli.commands import daemon_ctl
from yuyutsava.cli.commands.attach import run_attach
from yuyutsava.cli.commands.chat import run_chat
from yuyutsava.cli.commands.config import run_config
from yuyutsava.cli.commands.models import run_models
from yuyutsava.cli.commands.options import ChatOptions
from yuyutsava.cli.commands.permissions import run_permissions
from yuyutsava.cli.commands.prefs import run_prefs
from yuyutsava.cli.commands.scenarios import format_scenario_list, get_scenario
from yuyutsava.cli.commands.sessions import delete_session, print_sessions_table
from yuyutsava.cli.first_run import NO_MODEL, offer_setup, report_no_model, warn_leftovers
from yuyutsava.cli.startup_status import status as startup_status
from yuyutsava.cli.tooling import (
    builtin_tools_reference_json,
    export_agent_state_graph_png,
    setup_logging,
)
from yuyutsava.config.execution import DockerSettings, LocalSettings
from yuyutsava.config.installation import product_version
from yuyutsava.config.logs import quiet_grpc_fork_logs
from yuyutsava.config.search import SearchConfig
from yuyutsava.config.settings_file import load_settings
from yuyutsava.core.deps import MasterDeps
from yuyutsava.core.engine import build_cli_deepagent
from yuyutsava.llm.config.watch import ConfigSource
from yuyutsava.llm.selection import TaskModels
from yuyutsava.storage.backend import StorageSettings
from yuyutsava.storage.paths import (
    UnsafeWorkspace,
    ensure_state_dirs,
    models_config_path,
    secrets_path,
)
from yuyutsava.storage.pg.pool import PostgresUnavailable

# After the imports and before any model is built — see the function, which
# explains why that window is the whole requirement.
quiet_grpc_fork_logs()


@dataclass(frozen=True)
class Subcommand:
    """One ``yuyutsava <name>`` command.

    ``summary`` is what ``--help`` prints, so the help text and the dispatch
    read the same list; two lists would agree only by luck (`R-BUG-12`).
    """

    name: str
    summary: str
    #: Handed the argv *after* the command name; returns the process exit code.
    run: Callable[[list[str]], int]
    #: Whether Ctrl+C should exit 130 quietly rather than raise. Only the async
    #: paths need it: ``daemon`` installs its own handler and ``attach``
    #: catches its own, while ``prefs`` is short and synchronous.
    quiet_interrupt: bool = False


def _run_daemon(argv: list[str]) -> int:
    """Hand off to the always-on daemon; the rest of argv is the daemon's own."""
    handled = daemon_ctl.run_control(argv)
    if handled is not None:
        return handled
    # Deferred: the daemon adds ~195 modules (~120 ms) no other command needs.
    from yuyutsava.daemon.main import main as daemon_main  # noqa: PLC0415

    return daemon_main(argv)


def _run_chat(argv: list[str]) -> int:
    _offer_setup_before(argv)
    return aio_run(_async_main(argv, force_chat=True))


def _run_task(argv: list[str]) -> int:
    """No subcommand: argv is a task, or flags for the one-shot/REPL path."""
    _offer_setup_before(argv)
    return aio_run(_async_main(argv))


def _offer_setup_before(argv: list[str]) -> None:
    """On a first run, offer the setup wizard — before the event loop, which its prompts need.

    Only when *argv* is about to talk to a model: not for help, listings or
    session housekeeping. A malformed argv is left for the real parse to report.
    """
    if any(flag in argv for flag in ("-h", "--help")):
        return
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            args, _ = _build_parser().parse_known_args(argv)
    except SystemExit:
        return
    if args.list_scenarios or args.print_tools or args.list_sessions or args.delete_session:
        return
    load_settings()  # what the wizard finds includes a .env setup
    startup_status.pause()  # the offer asks a question; the warning is a line of its own
    try:
        if not offer_setup():  # the wizard has just asked about them itself
            warn_leftovers()
    finally:
        startup_status.resume()


def _run_setup(argv: list[str]) -> int:
    """``yuyutsava setup`` — the whole first run, or one section of it again."""
    # Imported here, not at the top: the wizard pulls in the catalog, the
    # checks and the provider SDKs, which every other command would otherwise
    # pay for at start-up.
    from yuyutsava.cli.setup_wizard import run_full_setup  # noqa: PLC0415
    from yuyutsava.cli.setup_wizard.full import SECTIONS, SERVER_SECTIONS  # noqa: PLC0415

    parser = argparse.ArgumentParser(
        prog="yuyutsava setup",
        description="Set YUYUTSAVA up: a model, then web search. That is all it needs.",
    )
    parser.add_argument(
        "--section",
        action="append",
        default=[],
        choices=(*SECTIONS, *SERVER_SECTIONS),
        metavar="NAME",
        help=f"run only this part: {', '.join(SECTIONS)}; "
        f"or, for a server: {', '.join(SERVER_SECTIONS)} (repeatable)",
    )
    args = parser.parse_args(argv)
    return run_full_setup(args.section)


#: Every subcommand, once. Nothing else may name one.
SUBCOMMANDS: tuple[Subcommand, ...] = (
    Subcommand(
        "chat",
        "interactive chat REPL (also the default when given no task)",
        _run_chat,
        quiet_interrupt=True,
    ),
    Subcommand("daemon", "run the always-on daemon", _run_daemon),
    Subcommand("attach", "answer a running daemon's approvals from this terminal", run_attach),
    Subcommand("prefs", "read or write stored preferences", run_prefs),
    Subcommand("models", "see, check and change which models are used (models.toml)", run_models),
    Subcommand("permissions", "see what agents may do, and take it back", run_permissions),
    Subcommand("setup", "set YUYUTSAVA up: a model, then web search", _run_setup),
    Subcommand("config", "see and change everything that is not a model", run_config),
)


def _quietly(run: Callable[[], int]) -> int:
    """Run *run*, turning a Ctrl+C outside a turn into a quiet exit 130.

    It arrives during the stack build, at a prompt, or in teardown, and the
    traceback tells the user nothing they did not already know.
    """
    try:
        return run()
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130


def dispatch(raw: list[str], commands: tuple[Subcommand, ...] = SUBCOMMANDS) -> int:
    """Route argv to a subcommand, or to the task path when it names none."""
    cmd = next((c for c in commands if raw and raw[0] == c.name), None)
    try:
        if cmd is None:
            return _quietly(lambda: _run_task(raw))
        rest = raw[1:]
        return _quietly(lambda: cmd.run(rest)) if cmd.quiet_interrupt else cmd.run(rest)
    except PostgresUnavailable as exc:
        return _report_postgres_unavailable(exc)
    except UnsafeWorkspace as exc:
        startup_status.done()
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except NO_MODEL as exc:
        startup_status.done()
        return report_no_model(exc)


def _report_postgres_unavailable(exc: PostgresUnavailable) -> int:
    """One message, not a psycopg traceback: which database, and what to do.

    Postgres is opt-in, so reaching here means it was chosen explicitly: the
    CLI has nothing to fall back to, and the daemon falls back to SQLite
    unless ``YUYUTSAVA_STORAGE_REQUIRE`` forbids it.
    """
    why = (
        "YUYUTSAVA_STORAGE_REQUIRE forbids a SQLite fallback"
        if StorageSettings.from_env().require
        else "YUYUTSAVA_STORAGE_BACKEND=postgres selects it, so there is no SQLite fallback"
    )
    print(
        f"yuyutsava: {exc}.\n"
        f"  {why}.\n"
        "  Start the database (docker compose up -d postgres), or unset\n"
        "  YUYUTSAVA_STORAGE_BACKEND to use SQLite.",
        file=sys.stderr,
    )
    return 2


def _subcommand_help() -> str:
    """The subcommand list for ``--help``, written from the registry.

    Not argparse subparsers: ``daemon``, ``attach`` and ``prefs`` each parse
    their own argv, and the options below belong to the task/chat path. Making
    them subparsers would change which command lines are accepted.
    """
    width = max(len(c.name) for c in SUBCOMMANDS)
    return "subcommands:\n" + "\n".join(f"  {c.name:<{width}}  {c.summary}" for c in SUBCOMMANDS)


def _add_task_args(p: argparse.ArgumentParser) -> None:
    """What to run, and where."""
    p.add_argument(
        "task",
        nargs="*",
        help="Natural-language task (omit if using --scenario).",
    )
    p.add_argument(
        "--scenario",
        "-s",
        metavar="ID",
        help="Run a built-in scenario (see --list-scenarios).",
    )
    p.add_argument(
        "--list-scenarios",
        action="store_true",
        help="Print available scenarios and exit.",
    )
    p.add_argument(
        "--print-tools",
        action="store_true",
        help="Print built-in file/shell tool reference (JSON) and exit.",
    )
    p.add_argument(
        "--workspace",
        "-w",
        type=Path,
        default=Path.cwd(),
        help="Workspace root the agent may read/write/run commands in (default: cwd).",
    )
    p.add_argument(
        "--recursion-limit",
        type=int,
        default=1000,
        help="LangGraph recursion limit for one invocation (default: 1000).",
    )
    p.add_argument(
        "--bash-timeout",
        type=int,
        default=120,
        help="Seconds before execute() kills the subprocess (default: 120).",
    )


def _add_display_args(p: argparse.ArgumentParser) -> None:
    """How much the terminal shows."""
    p.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"yuyutsava {product_version()}",
        help="Print the version and exit.",
    )
    p.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Print tool calls, results, and assistant text to stderr.",
    )
    p.add_argument(
        "--debug-plumbing",
        action="store_true",
        help=(
            "Show uvicorn / langgraph runtime / httpx logs (debugging only). "
            "Off by default — these are normally silenced regardless of --verbose. "
            "Also honoured via YUYUTSAVA_DEBUG_PLUMBING=1."
        ),
    )
    p.add_argument(
        "--classic",
        action="store_true",
        help=(
            "Chat in the single-pane transcript instead of the split view with "
            "the live context panel. The split view takes over the screen, "
            "which costs the terminal's own scrollback and mouse selection; "
            "this keeps them. Also honoured via YUYUTSAVA_REPL_DASHBOARD=0."
        ),
    )


def _add_session_args(p: argparse.ArgumentParser) -> None:
    """Listing, deleting and resuming sessions."""
    p.add_argument(
        "--list-sessions",
        action="store_true",
        help="List persisted sessions across all workspaces (id, workspace, timestamps, message count) and exit.",
    )
    p.add_argument(
        "--this-workspace",
        action="store_true",
        help="With --list-sessions: restrict to sessions whose workspace == --workspace (default cwd).",
    )
    p.add_argument(
        "--delete-session",
        metavar="ID",
        default=None,
        help="Delete the session row AND its LangGraph checkpoint rows, then exit.",
    )
    p.add_argument(
        "--resume",
        metavar="ID",
        default=None,
        help="Resume the session with this id (see --list-sessions). The given task is appended as the next user message.",
    )
    p.add_argument(
        "--continue",
        dest="continue_",
        action="store_true",
        help="Resume the most recently-updated session for the current --workspace.",
    )


def _add_graph_args(p: argparse.ArgumentParser) -> None:
    """Exporting the agent graph as an image."""
    p.add_argument(
        "--generate_agent_graph",
        action="store_true",
        help=(
            "Build the agent graph and save LangGraph+Mermaid PNG as "
            "State_Graph_v<n>.png (requires network for Mermaid.Ink). See --graph-dir."
        ),
    )
    p.add_argument(
        "--graph-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Directory for State_Graph_v*.png (default: current working directory).",
    )


def _add_docker_args(p: argparse.ArgumentParser) -> None:
    """Where tools run, and the Docker sandbox's limits."""
    p.add_argument(
        "--execution",
        choices=("local", "docker"),
        default=None,
        help="Where tools run: host (local) or Docker sandbox. Default: YUYUTSAVA_EXECUTION or local.",
    )
    p.add_argument(
        "--docker-image",
        default=None,
        metavar="IMAGE",
        help="Image for --execution docker (default: YUYUTSAVA_DOCKER_IMAGE or deepagent-sandbox:local).",
    )
    p.add_argument(
        "--docker-export-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help=(
            "Host directory mounted at /output in the container for deliverables. "
            "Optional; also YUYUTSAVA_DOCKER_EXPORT_DIR."
        ),
    )
    p.add_argument(
        "--docker-network",
        choices=("bridge", "none"),
        default=None,
        help="Docker network mode (default: YUYUTSAVA_DOCKER_NETWORK or bridge).",
    )
    p.add_argument(
        "--docker-memory",
        default=None,
        metavar="MEM",
        help="Container memory limit (default: YUYUTSAVA_DOCKER_MEMORY or 512m). E.g. 1g, 256m.",
    )
    p.add_argument(
        "--docker-cpus",
        default=None,
        metavar="CPUS",
        help="Container CPU limit (default: YUYUTSAVA_DOCKER_CPUS or 1.0). E.g. 2.0.",
    )
    p.add_argument(
        "--docker-pids-limit",
        type=int,
        default=None,
        metavar="N",
        help="Container max process count (default: YUYUTSAVA_DOCKER_PIDS_LIMIT or 100).",
    )


def _add_run_args(p: argparse.ArgumentParser) -> None:
    """Permission prompts, and the directories a run reads and writes."""
    p.add_argument(
        "--no-permission-check",
        action="store_true",
        default=False,
        help=(
            "Run commands, delete files and use paths outside the workspace without "
            "asking. For scripts and throwaway containers, where nobody can answer. "
            "System folders stay protected and admin commands still ask."
        ),
    )
    p.add_argument(
        "--docker-pull-paths",
        default="",
        metavar="PATHS",
        help=(
            "After the run (docker only): comma-separated virtual paths to copy out via "
            "docker cp into <export-dir>/_pulled or <workspace>/.yuyutsava/outputs/_pulled."
        ),
    )
    p.add_argument(
        "--sandbox-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help=(
            "Local sandbox directory for temporary work (default: YUYUTSAVA_SANDBOX_DIR "
            "or <workspace>/.yuyutsava/sandbox). Deleted after each run."
        ),
    )
    p.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help=(
            "Directory where the agent writes output files (default: YUYUTSAVA_OUTPUT_DIR "
            "or <workspace>/.yuyutsava/outputs)."
        ),
    )


def _build_parser() -> argparse.ArgumentParser:
    """The CLI's arguments, in the order ``--help`` lists them."""
    p = argparse.ArgumentParser(
        prog="yuyutsava",
        description=(
            "YUYUTSAVA: AI agent for natural language tasks. Runs tools on the "
            "host or in a Docker sandbox. Choose its models with "
            "`yuyutsava models setup` (~/.yuyutsava/models.toml)."
        ),
        epilog=_subcommand_help(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_task_args(p)
    _add_display_args(p)
    _add_session_args(p)
    _add_graph_args(p)
    _add_docker_args(p)
    _add_run_args(p)
    return p


def _task_models() -> TaskModels:
    """Which model each task uses: ``models.toml`` as it is now, or the environment."""
    source = ConfigSource(models_config_path(), secrets_path())
    source.reload()
    return TaskModels(source)


def _chat_options(args) -> ChatOptions:
    """Read the invocation's decisions off the parsed arguments, once.

    Both chat entry points take the same twelve values, and this list was
    written out at both call sites — so anything new had to be added in two
    places that nothing checks against each other.

    What legitimately differs stays out: the one-shot's task and its
    `--docker-pull-paths` (which copies files out *after the run*, and a session
    has no such moment), and the REPL's display flags.
    """
    models = _task_models()
    return ChatOptions(
        workspace=args.workspace.resolve(),
        settings=models.target("chat"),
        models=models,
        execution_mode=_resolved_execution_mode(args),
        docker_settings=_docker_settings_from_args(args),
        local_settings=_local_settings_from_args(args),
        search_config=SearchConfig.from_env(),
        bash_timeout_sec=args.bash_timeout,
        recursion_limit=args.recursion_limit,
        permission_check=not args.no_permission_check,
        resume_id=args.resume,
        continue_latest=args.continue_,
        verbose=args.verbose,
    )


def _resolved_execution_mode(args: argparse.Namespace) -> Literal["local", "docker"]:
    if args.execution is not None:
        return args.execution
    env = os.environ.get("YUYUTSAVA_EXECUTION", "local").strip().lower()
    return "docker" if env == "docker" else "local"


def _docker_settings_from_args(args: argparse.Namespace) -> DockerSettings:
    """Load DockerSettings from .env, then apply any CLI flag overrides on top."""
    cfg = DockerSettings.from_env()
    if args.docker_image:
        cfg = dataclasses.replace(cfg, image=args.docker_image)
    if args.docker_network is not None:
        cfg = dataclasses.replace(cfg, network=args.docker_network)
    if args.docker_memory:
        cfg = dataclasses.replace(cfg, memory=args.docker_memory)
    if args.docker_cpus:
        cfg = dataclasses.replace(cfg, cpus=args.docker_cpus)
    if args.docker_pids_limit is not None:
        cfg = dataclasses.replace(cfg, pids_limit=args.docker_pids_limit)
    if args.docker_export_dir is not None:
        cfg = dataclasses.replace(cfg, export_dir=args.docker_export_dir)
    return cfg


def _local_settings_from_args(args: argparse.Namespace) -> LocalSettings:
    """Load LocalSettings from .env, then apply CLI flag overrides."""
    cfg = LocalSettings.from_env()
    if args.sandbox_dir is not None:
        cfg = dataclasses.replace(cfg, sandbox_dir=args.sandbox_dir)
    if args.output_dir is not None:
        cfg = dataclasses.replace(cfg, output_dir=args.output_dir)
    return cfg


def main(argv: list[str] | None = None) -> int:
    """Sync entry point required by setuptools console_scripts."""
    ensure_state_dirs()
    load_settings()  # before any command: `setup`, `models` and `attach` read them too
    return dispatch(list(argv) if argv is not None else sys.argv[1:])


async def _async_main(argv: list[str] | None = None, *, force_chat: bool = False) -> int:
    load_settings()  # again: the first-run setup may just have written some

    args = _build_parser().parse_args(argv)
    setup_logging(verbose=args.verbose, debug_plumbing=args.debug_plumbing)

    if args.list_scenarios:
        sys.stdout.write(format_scenario_list())
        return 0

    if args.print_tools:
        sys.stdout.write(builtin_tools_reference_json() + "\n")
        return 0

    if args.list_sessions:
        # Short-circuit before build_cli_deepagent — no model, no Docker, no LLM keys needed.
        # Default: show every session so the user can discover ids regardless of cwd.
        # --this-workspace narrows to the current --workspace.
        ws_filter = args.workspace.resolve() if args.this_workspace else None
        return await print_sessions_table(workspace_filter=ws_filter)

    if args.delete_session:
        # Short-circuit: no model/sandbox needed to remove a session.
        return await delete_session(args.delete_session)

    if args.generate_agent_graph:
        if args.scenario or args.task:
            print(
                "Error: --generate_agent_graph cannot be used with a task or --scenario.",
                file=sys.stderr,
            )
            return 2
        settings = _task_models().target("chat")
        workspace = args.workspace.resolve()
        graph_bundle = build_cli_deepagent(
            workspace,
            settings,
            deps=MasterDeps(bash_timeout_sec=args.bash_timeout),
            execution_mode="local",
        )
        graph_dir = (args.graph_dir or Path.cwd()).resolve()
        try:
            try:
                path = export_agent_state_graph_png(graph_bundle.agent, graph_dir)
            except OSError as e:
                print(f"Error: could not write graph PNG: {e}", file=sys.stderr)
                return 1
            except Exception as e:  # noqa: BLE001 — any render failure is reported
                print(
                    "Error: PNG export failed (network needed for default Mermaid.Ink). "
                    f"Details: {e}",
                    file=sys.stderr,
                )
                return 1
            sys.stdout.write(f"Wrote {path}\n")
            return 0
        finally:
            graph_bundle.close()

    if args.scenario:
        try:
            task = get_scenario(args.scenario).prompt
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        if args.task:
            print("Error: do not pass a task text together with --scenario.", file=sys.stderr)
            return 2
    else:
        task = " ".join(args.task).strip()
        # No task + no scenario → drop into the interactive chat REPL.
        # Also when invoked explicitly via `yuyutsava chat`.
        if force_chat or not task:
            # Deferred: the REPL's prompt_toolkit and Rich stack (~160 modules) is only
            # needed for chatting, not for --list-sessions, --print-tools or prefs.
            from yuyutsava.cli.commands.chat_repl import run_chat_repl  # noqa: PLC0415

            return await run_chat_repl(
                _chat_options(args),
                debug_plumbing=args.debug_plumbing,
                classic=args.classic,
            )

    return await run_chat(
        _chat_options(args),
        task=task,
        docker_pull_paths=args.docker_pull_paths,
    )


if __name__ == "__main__":
    raise SystemExit(main())
