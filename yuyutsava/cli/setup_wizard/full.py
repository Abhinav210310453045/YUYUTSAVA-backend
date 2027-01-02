"""The whole first-run setup: a model, then web search, and it is done.

Everything else works without being set up: chats, memory and TODOs are kept in
files on this computer. What a server deployment adds — Postgres, tracing, a
diagram server — is never asked about in a first run. Each is a section of its
own, run by name (:data:`SERVER_SECTIONS`).

Three rules hold everywhere here, because they are what makes a setup
trustworthy rather than merely thorough:

**Nothing is nameless.** Every question names the file, container, port or
variable it is about. Not "remove them from that file" but "remove them from
C:\\Users\\you\\.yuyutsava\\.env". A person cannot consent to something they
cannot see.

**Nothing happens without a yes.** Nothing here spends a search credit, and a
container is started only when that is chosen from a list that says so.

**Only what was chosen is checked.** A check and a container belong to an answer
(:meth:`~yuyutsava.config.catalog.ConfigVar.check_for`), so someone who keeps
their chats on this computer never reads the word Postgres again.

**A section is data, not code.** The questions come from
:mod:`yuyutsava.config.catalog`: a setting with a ``question`` is asked. So the
next setting is one catalog entry, not another branch in here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from yuyutsava.cli.setup_wizard.prompter import GoBack, Option, Prompter
from yuyutsava.config import checks
from yuyutsava.config.catalog import ConfigVar, group, variable
from yuyutsava.config.checks import COSTS_A_CREDIT, Check
from yuyutsava.config.env_file import EnvFile
from yuyutsava.config.env_file import choices as env_choices
from yuyutsava.config.source import (
    Source,
    active_source,
    env_source,
    settings_source,
)
from yuyutsava.storage.paths import state_dir

#: What a first run asks, in order, by catalog group slug. Models come first
#: because nothing else matters without one.
SECTIONS: tuple[str, ...] = ("models", "search")

#: What only a server deployment needs, asked when named with ``--section``.
SERVER_SECTIONS: tuple[str, ...] = ("storage", "diagrams", "observability")

#: How each section reads in the menu: what it is for, in a person's terms.
HEADINGS: dict[str, tuple[str, str]] = {
    "models": ("Models", "which AI model answers you"),
    "search": ("Web search", "optional: lets it search the web and read pages"),
    "diagrams": ("Diagram server", "draws PlantUML and D2 pictures"),
    "storage": ("Storage", "where your history and memory are kept"),
    "observability": ("Tracing", "records model calls so a run can be read back"),
}


class Containers(Protocol):
    """Starting the containers a setting needs — :mod:`yuyutsava.setup.containers`."""

    def engine(self) -> Check:
        """Whether the container engine is running."""

    def engine_launch_command(self) -> str:
        """The command that would start Docker Desktop; empty where there is none."""

    def launch_engine(self) -> Check:
        """Start Docker Desktop and wait for its engine to answer."""

    def start(self, service: str) -> Check:
        """Start *service* and wait until it really works."""

    def command(self, service: str) -> str:
        """The exact command that starts *service*."""


def _containers() -> Containers:
    # noqa comment below: imported here so `yuyutsava config list` pays nothing for it.
    from yuyutsava.setup.containers import DockerContainers  # noqa: PLC0415

    return DockerContainers()


@dataclass
class Services:
    """What the setup works with — the real ones at a terminal, doubles in a test."""

    #: Runs the models wizard; whether ``models.toml`` was written.
    models: Callable[[], bool]
    #: Where settings are kept now.
    source: Callable[[], Source] = active_source
    #: The ``.env`` files a person may choose between.
    env_files: Callable[[], list[EnvFile]] = env_choices
    #: Runs one probe by name.
    check: Callable[..., Check] = checks.run
    #: Starts the containers a setting needs.
    containers: Containers = field(default_factory=_containers)


class FullSetup:
    """Every section of the first run, over a :class:`~.prompter.Prompter`."""

    def __init__(self, ui: Prompter, services: Services) -> None:
        self.ui = ui
        self.s = services
        #: What this run wrote and where, so the end can say it in one place.
        self._written: dict[str, str] = {}
        #: Whether the models wizard wrote models.toml this run.
        self._models_written = False

    # --- the whole run -----------------------------------------------------

    def run(self, sections: Sequence[str] = ()) -> bool:
        """A first run, or just the sections named; whether anything was written."""
        if not sections:
            self._where_settings_live()
        for name in tuple(sections) or SECTIONS:
            if name == "models":
                self._models_written = self.s.models()
            else:
                self.section(name)
        if not sections:
            self._what_needs_no_setup()
        return bool(self._written or self._models_written)

    def _what_needs_no_setup(self) -> None:
        """Say where everything is kept, and how to change any of it later."""
        self.ui.say()
        self.ui.say(
            f"That's all. Your chats, memory and TODOs are kept on this computer, in {state_dir()}. "
            "Change anything later with `yuyutsava config`.",
            tone="dim",
        )

    def in_force(self) -> str:
        """What is so when setup is left part-way, for someone who wonders."""
        storage = variable("YUYUTSAVA_STORAGE_BACKEND")
        kept = self._target().values().get(storage.key) or storage.default
        words = storage.words(kept)
        return f"Your chats are kept {words[:1].lower()}{words[1:]}."

    # --- section 0: which file holds the settings --------------------------

    def _where_settings_live(self) -> None:
        """Settle which file holds the settings, asking only when there is one to choose."""
        current = self.s.source()
        if current.exists:
            self.ui.say(
                f"Your settings are kept in {current.label}. "
                "Move them with `yuyutsava config move --to settings` or `--to env`.",
                tone="dim",
            )
            return
        env_files = self.s.env_files()
        if not any(found.exists for found in env_files):
            self._source = settings_source()
            return
        options = [
            Option(
                settings_source(),
                settings_source().path.name,
                "recommended",
                f"{settings_source().path}: checked before it is saved",
            )
        ]
        options += [
            Option(env_source(found.path), str(found.path), about=found.description)
            for found in env_files
        ]
        chosen = self.ui.choose("Where should YUYUTSAVA keep these settings?", options)
        self._source = chosen
        self.ui.say(f"  Settings will be written to {chosen.label}", tone="dim")

    def _target(self) -> Source:
        return getattr(self, "_source", None) or self.s.source()

    # --- every other section, from the catalog -----------------------------

    def section(self, name: str) -> None:
        """One catalog group, asked and checked."""
        try:
            found = group(name)
        except KeyError:
            self.ui.say(f"There is no setup section called {name}.", tone="warn")
            return
        asked = [var for var in found.vars if var.question]
        if not asked:
            return
        self._heading(name)
        if all(var.secret for var in asked):
            self._one_key_of(asked)
            return
        for var in asked:
            self._settle(var)

    def _one_key_of(self, asked: list[ConfigVar]) -> None:
        """Keys for services that do one job: choose one, or none."""
        values = self._target().values()
        options = [Option(None, "Not now", "you can add it any time")]
        options += [
            Option(
                var,
                var.label.removesuffix(" API key"),
                "set" if values.get(var.key) else "",
                var.help,
            )
            for var in asked
        ]
        while True:
            var = self.ui.choose("Which service should it use?", options, name="Service")
            if var is None:
                return
            try:
                typed = self.ui.secret(
                    f"{var.question}. Paste it here; it stays on this computer, readable only by you",
                    back=True,
                )
            except GoBack:
                continue
            if typed:
                self._write({var.key: typed})
                self._say_if_it_works(var.check_for(typed), typed)
            return

    def _settle(self, var: ConfigVar) -> None:
        """Ask for one setting until it is saved as something that works, or left broken knowingly."""
        while True:
            answer = self._answer(var, self._target().values().get(var.key, ""))
            changes = {var.key: answer}
            service = var.service_for(answer)
            if not self._say_if_it_works(var.check_for(answer), advise=not service):
                try:
                    changes = self._what_instead(var, answer)
                except GoBack:
                    continue
            self._write(changes)
            return

    def _answer(self, var: ConfigVar, current: str) -> str:
        """Ask for one setting the way its kind is asked for."""
        if var.type == "select":
            options = [
                Option(o, var.words(o), var.option_hints.get(o, ""), var.help) for o in var.options
            ]
            return self.ui.choose(
                var.question, options, default=current or var.default, name=var.label
            )
        if var.help:
            self.ui.say(f"  {var.help}", tone="dim")
        if var.type == "toggle":
            on = self.ui.confirm(var.question, default=(current or var.default) not in ("", "0"))
            return "1" if on else "0"
        return self.ui.ask(var.question, default=current or var.default)

    # --- checking, and the containers an answer needs ----------------------

    def _say_if_it_works(self, probe: str, value: str = "", *, advise: bool = True) -> bool:
        """Run the answer's check, if it has one, and say what it found.

        Without *advise* the fix is left out: a question about it comes next.
        """
        if not probe:
            return True
        if probe in checks.WAITS:
            self.ui.say("Checking …", tone="dim")
        found = self.s.check(probe, **({"key": value} if probe in COSTS_A_CREDIT else {}))
        if found.ok:
            self.ui.say(f"✓ {found.good or f'{found.name} works'}", tone="ok")
            return True
        self.ui.say(f"✗ {found.name}: {found.problem}", tone="warn")
        if found.fix and advise:
            self.ui.say(f"  {found.fix}", tone="dim")
        return False

    def _what_instead(self, var: ConfigVar, value: str) -> dict[str, str]:
        """One question about an answer that does not work yet; the settings to save.

        Leaving a setting pointing at something that is not running is how a first
        run ends in a chat that cannot start, so what needs nothing comes first.
        """
        service = var.service_for(value)
        others = [o for o in var.options if o != value and not var.service_for(o)]
        options = [
            Option(("use", o), f"{var.words(o)} instead", "nothing to install") for o in others
        ]
        if service and (how := self._how_to_start(service)):
            options.append(how)
        if service and var.address_key:
            options.append(Option(("address", ""), "I have one somewhere else"))
        if not others:
            label = "Not now" if service else "Go on anyway"
            options.append(Option(("use", value), label, "I'll do it myself later"))
        kind, chosen = self.ui.choose("What would you like to do?", options, name="Next", back=True)
        if kind == "use":
            if chosen != value and not self._say_if_it_works(var.check_for(chosen)):
                return {}
            return {var.key: chosen}
        if kind == "address":
            return self._elsewhere(var, value)
        if self._start(service):
            return {var.key: value}
        return self._what_instead(var, value)

    def _how_to_start(self, service: str) -> Option | None:
        """The choice to start *service* here, or ``None`` where Docker cannot be."""
        engine = self.s.containers.engine()
        launch = "" if engine.ok else self.s.containers.engine_launch_command()
        if not engine.ok and not launch:
            self.ui.say(f"  It can run in Docker here. {engine.problem}: {engine.fix}", tone="dim")
            return None
        hint = "in Docker" if engine.ok else "in Docker, which is started too"
        return Option(
            ("start", service),
            "Start it for me",
            hint,
            f"Runs: {self.s.containers.command(service)}",
        )

    def _start(self, service: str) -> bool:
        """Start Docker if it is not running, then *service*; both were just asked for."""
        steps: list[tuple[str, Callable[[], Check]]] = []
        if not self.s.containers.engine().ok:
            steps.append(("Docker", self.s.containers.launch_engine))
        steps.append((service, lambda: self.s.containers.start(service)))
        for name, step in steps:
            self.ui.say(
                f"Starting {name}. This can take a few minutes the first time …", tone="dim"
            )
            done = step()
            if not done.ok:
                self.ui.say(f"✗ {name} did not start: {done.problem}", tone="warn")
                if done.fix:
                    self.ui.say(f"  {done.fix}", tone="dim")
                return False
        self.ui.say(f"✓ {service.capitalize()} is running", tone="ok")
        return True

    def _elsewhere(self, var: ConfigVar, value: str) -> dict[str, str]:
        """The address of one that runs somewhere else, asked until it answers."""
        address = variable(var.address_key)
        while True:
            typed = self.ui.secret(f"{address.label}, like {address.placeholder}", back=True)
            found = self.s.check(var.check_for(value), dsn=typed)
            if found.ok:
                self.ui.say(f"✓ {found.good or f'{found.name} works'}", tone="ok")
                return {var.key: value, address.key: typed}
            self.ui.say(
                f"✗ {found.name}: {found.problem}. Try again, or Esc to go back.", tone="warn"
            )

    # --- writing and saying what happened ----------------------------------

    def _write(self, changes: dict[str, str]) -> None:
        target = self._target()
        now = target.values()
        changes = {key: value for key, value in changes.items() if value != now.get(key, "")}
        if not changes:
            return
        try:
            written = target.write(changes)
        except Exception as exc:  # noqa: BLE001 — a boundary: every writer failure reads the same
            self.ui.say(f"✗ Nothing was saved to {target.label}: {exc}", tone="warn")
            return
        for key in written:
            self._written[key] = target.label
        self.ui.say(f"  Saved in {target.label}", tone="dim")

    def _heading(self, name: str) -> None:
        title, purpose = HEADINGS.get(name, (name.title(), ""))
        self.ui.say()
        self.ui.say(f"{title}: {purpose}" if purpose else title, tone="title")


def overlapping(ui: Prompter, environ: Mapping[str, str] | None = None) -> None:
    """Say which variables both sources set, since one of them is being ignored."""
    settings, env = settings_source(), env_source()
    if not (settings.exists and env.exists):
        return
    both = settings.overlaps(env)
    if not both:
        return
    ui.say(
        f"! {', '.join(both)} are set in both {settings.label} and {env.label}. "
        f"{settings.label} wins; the ones in {env.label} are ignored.",
        tone="warn",
    )
