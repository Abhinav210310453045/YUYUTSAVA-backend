"""``yuyutsava config`` with nothing after it: change a setting without knowing its name.

There are close to a hundred settings and almost nobody needs one, so the menu's
job is to keep them out of the way:

* nothing here is asked for. Every setting has a default, and the title says so;
* the first screen is a handful of topics, and each opens on the few settings
  people do change (:attr:`~yuyutsava.config.catalog.ConfigVar.advanced`), with
  the rest behind one "More" row;
* typing on any screen finds any setting, wherever it is kept;
* a change is saved the moment it is made, so there is no Save to miss and
  leaving at any point is safe.

Everything it does has a plain command (``config set``) for scripts.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from yuyutsava.cli.picker import BACK, Row, pick
from yuyutsava.cli.setup_wizard.prompter import TerminalPrompter
from yuyutsava.config import checks
from yuyutsava.config.catalog import ConfigGroup, ConfigVar, config_groups, group, variable
from yuyutsava.config.checks import COSTS_A_CREDIT, Check
from yuyutsava.config.settings_file import load_settings
from yuyutsava.config.source import active_source

#: The topics on the first screen, by slug. Any other group is under "More settings".
TOPICS: tuple[str, ...] = (
    "search",
    "execution",
    "memory",
    "voice",
    "terminal",
    "notifications",
)

_MORE = "more"
_MODELS = "models"
_DEFAULT = object()
_CHANGE = object()


class Screen(Protocol):
    """How the menu shows and asks; a test answers from a list instead."""

    def pick(
        self, title: str, rows: list[Row], *, find: list[Row] | None = None, selected: Any = None
    ) -> Any: ...

    def ask(self, question: str) -> str: ...

    def secret(self, question: str) -> str: ...

    def say(self, text: str = "", *, tone: str = "") -> None: ...


class TerminalScreen(TerminalPrompter):
    """:class:`Screen` at a terminal."""

    def pick(
        self, title: str, rows: list[Row], *, find: list[Row] | None = None, selected: Any = None
    ) -> Any:
        return pick(title, rows, find=find or (), selected=selected)


#: ``(value, where it comes from)`` for a variable name.
Resolve = Callable[[str], tuple[str, str]]


class SettingsMenu:
    """The menu, from the first screen to one setting and back."""

    def __init__(
        self,
        screen: Screen,
        *,
        resolve: Resolve,
        set_up_models: Callable[[], object],
        check: Callable[[str], Check] = checks.run,
    ) -> None:
        self._screen = screen
        self._resolve = resolve
        self._set_up_models = set_up_models
        self._check = check
        self._changed = 0

    def run(self) -> int:
        try:
            self._first_screen()
        except (KeyboardInterrupt, EOFError):
            pass
        if self._changed:
            self._screen.say("Your next chat uses it.", tone="dim")
        return 0

    # --- screens -------------------------------------------------------------

    def _first_screen(self) -> None:
        at: Any = None
        while True:
            rows = [Row(_MODELS, "Models", about="Which AI answers you.")]
            rows += [self._group_row(group(slug)) for slug in TOPICS]
            rows.append(Row(_MORE, "More settings", about="For technical users."))
            at = self._screen.pick(
                "Settings: all optional, the defaults work",
                rows,
                find=self._everything(),
                selected=at,
            )
            if at is BACK:
                return
            if at == _MODELS:
                self._set_up_models()
            elif at == _MORE:
                self._other_groups()
            else:
                self._open(at)

    def _other_groups(self) -> None:
        at: Any = None
        while at is not BACK:
            rows = [self._group_row(g) for g in config_groups() if g.slug not in TOPICS]
            at = self._screen.pick("More settings", rows, find=self._everything(), selected=at)
            if at is not BACK:
                self._open(at)

    def _open(self, chosen: ConfigGroup | ConfigVar | str) -> None:
        """What a row stands for: a group's slug, or a variable's name."""
        if any(chosen == found.slug for found in config_groups()):
            self._group(group(str(chosen)))
        else:
            self._edit(variable(str(chosen)))

    def _group(self, found: ConfigGroup) -> None:
        at: Any = None
        everything = False
        while True:
            showing = [v for v in found.vars if self._applies(v)]
            few = [v for v in showing if not v.advanced]
            rest = len(showing) - len(few)
            if everything or not few:
                few, rest = showing, 0
            rows = [self._row(v) for v in few]
            if rest:
                rows.append(Row(_MORE, f"More ({rest})", about="Fine tuning. Rarely needed."))
            at = self._screen.pick(found.title, rows, find=self._everything(), selected=at)
            if at is BACK:
                if not everything:
                    return
                everything = False
            elif at == _MORE:
                everything = True
            else:
                self._edit(variable(at))

    # --- one setting ---------------------------------------------------------

    def _edit(self, var: ConfigVar) -> None:
        value, where = self._resolve(var.key)
        if var.options or var.type == "toggle":
            answer = self._choose(var, value)
        else:
            answer = self._type(var, value)
        if answer is BACK:
            return
        new = "" if answer is _DEFAULT else answer
        active_source().write({var.key: new})
        load_settings()  # what follows, a check included, sees the change
        self._changed += 1
        self._screen.say(f"✓ {var.label}: {self._now(var, new)}", tone="ok")
        if where == "your shell":
            self._screen.say(
                f"  Your shell also sets {var.key}, and that is used until you unset it.",
                tone="warn",
            )
        self._say_if_it_works(var, new)

    def _choose(self, var: ConfigVar, value: str) -> Any:
        options = var.options or ["1", "0"]
        rows = [
            Row(option, var.words(option), now=var.option_hints.get(option, ""))
            for option in options
            if option
        ]
        if value:
            rows.append(Row(_DEFAULT, "Use the default", now=var.words(var.default)))
        now = var.words(value or var.default)
        selected = next((o for o in options if var.words(o) == now), None)
        return self._screen.pick(self._question(var), rows, selected=selected)

    def _type(self, var: ConfigVar, value: str) -> Any:
        if value:
            back = "Remove it" if not var.default else "Use the default"
            picked = self._screen.pick(
                self._question(var),
                [Row(_CHANGE, "Change it", now=self._now(var, value))]
                + [Row(_DEFAULT, back, now="" if var.secret else var.default)],
            )
            if picked is not _CHANGE:
                return picked
        if var.help:
            self._screen.say(f"  {var.help}", tone="dim")
        ask = self._screen.secret if var.secret else self._screen.ask
        example = f", like {var.placeholder}" if var.placeholder and not var.secret else ""
        while True:
            answer = ask(f"{var.label}{example} (Enter to leave it as it is)").strip()
            if not answer:
                return BACK
            if var.type != "number" or _is_number(answer):
                return answer
            self._screen.say("  That needs to be a number.", tone="warn")

    def _say_if_it_works(self, var: ConfigVar, value: str) -> None:
        """Check a value just given, when that is free and it turned something on."""
        probe = var.check_for(value)
        if not probe or probe in COSTS_A_CREDIT or not value:
            return
        found = self._check(probe)
        if found.ok:
            self._screen.say(f"  {found.good or f'{found.name} works'}", tone="dim")
            return
        self._screen.say(f"  {found.name}: {found.problem}", tone="warn")
        if found.fix:
            self._screen.say(f"  {found.fix}", tone="dim")

    # --- how things read -----------------------------------------------------

    def _question(self, var: ConfigVar) -> str:
        return f"{var.label}. {var.help}" if var.help else var.label

    def _now(self, var: ConfigVar, value: str) -> str:
        if not value:
            if var.default:
                return f"{var.words(var.default)} (default)"
            return "automatic" if var.options else "not set"
        return "set" if var.secret else var.words(value)

    def _row(self, var: ConfigVar) -> Row:
        value, _ = self._resolve(var.key)
        words = f"{var.key} {' '.join(var.option_words.values())}"
        return Row(var.key, var.label, now=self._now(var, value), about=var.help, words=words)

    def _group_row(self, found: ConfigGroup) -> Row:
        changed = sum(1 for v in found.vars if self._resolve(v.key)[0])
        return Row(found.slug, found.title, f"{changed} changed" if changed else "", found.about)

    def _everything(self) -> list[Row]:
        return [self._row(v) for found in config_groups() for v in found.vars if self._applies(v)]

    def _applies(self, var: ConfigVar) -> bool:
        """Whether it does anything as things are: no Postgres settings without Postgres."""
        if not var.depends_key:
            return True
        value, _ = self._resolve(var.depends_key)
        return (value or variable(var.depends_key).default) == var.depends_value


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


__all__ = ["TOPICS", "Screen", "SettingsMenu", "TerminalScreen"]
