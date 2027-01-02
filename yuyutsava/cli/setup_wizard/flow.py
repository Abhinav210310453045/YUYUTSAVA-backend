"""The setup wizard: from "nothing configured" to a working ``models.toml``, one question at a time.

In order (design §3):

1. **One provider.** The logins and keys this machine has
   (:mod:`yuyutsava.llm.config.detect`) come first in the list, then every type
   that can be connected by hand.
2. **Its login**: only what that type needs, each said in plain words, and
   **checked**. Free: the provider's model list
   (:func:`~yuyutsava.llm.providers.registry.discover`). A failure is said
   with its fix, and the provider can be fixed, kept anyway or left out.
3. **The model**, picked from what the provider lists as ready. It is used for
   everything.
4. **Write** ``models.toml`` once, at the end, through the store — nothing is
   half-written if the wizard is left early. Secrets typed along the way are
   kept in ``secrets.toml`` as they are typed.

A second provider and another model for some jobs are not questions here: the end
names the command for each. Model variables a ``.env`` still sets, which
``models.toml`` now replaces, are named with the command that removes them.

The flow asks through a :class:`~.prompter.Prompter`, so tests drive it with a
script of answers.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from yuyutsava.cli.setup_wizard.prompter import GoBack, Option, Prompter
from yuyutsava.llm.config.detect import Finding
from yuyutsava.llm.config.edits import (
    ConfigEditError,
    Edit,
    add_model,
    add_provider,
    combine,
    keep_keys_in_secrets,
    use,
)
from yuyutsava.llm.config.guide import Field, provider_form, provider_forms, secret_name
from yuyutsava.llm.config.leftovers import Leftover
from yuyutsava.llm.config.loader import ModelsConfigError
from yuyutsava.llm.config.messages import type_label
from yuyutsava.llm.config.secrets import read_secrets_file
from yuyutsava.llm.config.store import ABSENT, ConfigStore, StaleWrite
from yuyutsava.llm.config.watch import snapshot_of
from yuyutsava.llm.discovery import Availability, Discovery
from yuyutsava.llm.providers.registry import missing_for
from yuyutsava.llm.target import ProviderAccess, access_for
from yuyutsava.platform.user_presence import PresenceNotConfirmed


def _no_leftovers() -> Sequence[Leftover]:
    return ()


@dataclass
class Services:
    """What the wizard works with — the real ones at a terminal, doubles in a test."""

    store: ConfigStore
    detect: Callable[[], list[Finding]]
    discover: Callable[[ProviderAccess], Discovery]
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    #: The command that adds what a provider type needs; ``""`` when it is here.
    missing: Callable[[str], str] = missing_for
    #: The environment's model variables ``models.toml`` makes unnecessary, read
    #: once it is written (:func:`~yuyutsava.llm.config.leftovers.leftovers_on_disk`).
    leftovers: Callable[[], Sequence[Leftover]] = _no_leftovers


@dataclass
class _Provider:
    name: str
    connection: dict[str, Any]
    #: A model to suggest, from a finding.
    model: str | None = None
    #: Settings that model runs with today (a thinking budget). Kept by giving
    #: it an alias that carries them — dropped, the import would quietly change
    #: how the model runs.
    model_settings: dict[str, Any] = field(default_factory=dict)

    @property
    def suggestion(self) -> str | None:
        """The reference to offer for :attr:`model`: its alias when it has settings."""
        if not self.model:
            return None
        return _alias_for(self.model) if self.model_settings else f"{self.name}/{self.model}"


class SetupWizard:
    """One run of the wizard: providers gathered, checked, then written once."""

    def __init__(self, ui: Prompter, services: Services) -> None:
        self.ui = ui
        self.s = services
        self._providers: list[_Provider] = []
        self._listed: dict[str, Discovery] = {}
        #: Secrets this run stored, so leaving a provider out takes its key with it.
        self._stored: set[str] = set()

    # ─── the two ways in ─────────────────────────────────────────────────

    def setup(self) -> bool:
        """One provider, its login and a model, written at the end."""
        revision = self.s.store.read()
        self.ui.say("Let's connect YUYUTSAVA to an AI model. It takes a minute.", tone="title")
        if revision.digest != ABSENT:
            self.ui.say(
                f"You already have models set up in {self.s.store.models_path}. "
                "What you add here joins them.",
                tone="dim",
            )
        return self._run(revision.digest, self.s.detect())

    def add(self) -> bool:
        """One more provider, and the choice to make one of its models the default."""
        revision = self.s.store.read()
        if revision.digest == ABSENT:
            return self.setup()
        return self._run(revision.digest, [], adding=True)

    def _run(self, digest: str, found: Sequence[Finding], *, adding: bool = False) -> bool:
        """Provider, then model; Esc at the model asks for the provider again."""
        while True:
            self._connect(found)
            if not self._providers:
                break
            try:
                default = "" if adding and not self._use_from_now_on() else self._choose_model()
            except GoBack:
                self._forget_keys_of(self._providers.pop())
                continue
            return self._write(digest, default)
        self.ui.say(
            "Nothing was saved: no provider was kept. Try again with `yuyutsava models setup`.",
            tone="warn",
        )
        return False

    def _use_from_now_on(self) -> bool:
        return self.ui.confirm("Use one of its models for everything from now on?", default=False)

    # ─── the provider ────────────────────────────────────────────────────

    def _connect(self, found: Sequence[Finding]) -> None:
        """Ask for a provider and log in to it, until one is kept or left out."""
        here = [
            Option(f, _capitalised(type_label(f.type)), "found on this computer", f.origin)
            for f in found
        ]
        others = [
            Option(f.type, _capitalised(f.label), about=f.introduction) for f in provider_forms()
        ]
        while True:
            chosen = self.ui.choose("Which AI provider do you use?", here + others, name="Provider")
            kind = chosen if isinstance(chosen, str) else chosen.type
            if self._needs_installing(kind):
                continue
            try:
                self._checked(
                    self._typed(kind) if isinstance(chosen, str) else self._from_here(chosen)
                )
            except GoBack:
                self._forget(set(self._stored))
                continue
            return

    def _from_here(self, finding: Finding) -> _Provider:
        """A login this computer has; its key is copied only with a yes."""
        connection = dict(finding.connection)
        variables = " and ".join(_env_keys(connection))
        if variables and self.ui.confirm(
            f"Save your {type_label(finding.type)} key for YUYUTSAVA, readable only by you? "
            f"Without it, this works only while {variables} is set.",
            default=True,
        ):
            try:
                connection = keep_keys_in_secrets(
                    connection,
                    provider=self._free_name(finding.name),
                    store_secret=self.s.store.store_secret,
                    environ=self.s.environ,
                )
            except PresenceNotConfirmed as exc:
                self.ui.say(
                    f"  Not saved ({exc}); YUYUTSAVA keeps reading it from {variables}.",
                    tone="warn",
                )
        return _Provider(
            self._free_name(finding.name), connection, finding.model, dict(finding.model_settings)
        )

    def _typed(self, kind: str) -> _Provider:
        # Named for the person, not by them: the name only tells two of a kind apart.
        name = self._free_name(kind)
        return _Provider(name, self._settings_for(kind, name))

    def _needs_installing(self, kind: str) -> bool:
        """Say what to add for a provider this install cannot use yet.

        Before its keys are asked for: a login that cannot be checked is a setup
        that ends with nothing working.
        """
        command = self.s.missing(kind)
        if command:
            self.ui.say(
                f"! {_capitalised(type_label(kind))} needs one more part of YUYUTSAVA. To use it, "
                "leave with Ctrl+C, run this and start again. Or choose another here:",
                tone="warn",
            )
            self.ui.say(f"    {command}")
        return bool(command)

    def _settings_for(self, kind: str, name: str) -> dict[str, Any]:
        form = provider_form(kind)
        connection: dict[str, Any] = {"type": kind}
        for field in form.settings:
            connection[field.name] = self._setting(field)
        method = (
            form.logins[0].method
            if len(form.logins) == 1
            else self.ui.choose(
                f"How should YUYUTSAVA log in to {form.label}?",
                [Option(f.method, f.label) for f in form.logins],
                name="Login",
                back=True,
            )
        )
        login = next(f for f in form.logins if f.method == method)
        auth: dict[str, Any] = {"method": login.method}
        for field in login.fields:
            if field.secret:
                secret = secret_name(name, field.name)
                try:
                    self.s.store.store_secret(secret, self._pasted(field.question))
                    self._stored.add(secret)
                except PresenceNotConfirmed as exc:
                    self.ui.say(f"  ✗ Not saved: {exc}", tone="warn")
                auth[field.name] = f"secret:{secret}"
            else:
                auth[field.name] = self._required(field.question, field.default)
        connection["auth"] = auth
        return connection

    def _setting(self, field: Field) -> str:
        """One setting: picked from its choices when it has some, else typed."""
        if not field.choices:
            return self._required(field.question, field.default)
        picked = self.ui.choose(
            field.question,
            [Option(c.value, c.label, c.hint) for c in field.choices] + [Option("", field.other)],
            back=True,
        )
        return picked or self._required(field.other_question, "")

    def _pasted(self, question: str) -> str:
        """A key or password: never empty, for a login without one cannot work."""
        while True:
            value = self.ui.secret(
                f"{question}. Paste it here; it stays on this computer, readable only by you",
                back=True,
            )
            if value:
                return value
            self.ui.say("  Nothing was pasted. Try again, or Esc to go back.", tone="warn")

    def _required(self, question: str, default: str) -> str:
        while True:
            answer = self.ui.ask(question, default=default, back=True)
            if answer:
                return answer
            self.ui.say("  This one is needed. Esc goes back.", tone="warn")

    def _free_name(self, wanted: str) -> str:
        taken = {p.name for p in self._providers} | self._existing_providers()
        name, n = wanted, 2
        while name in taken:
            name, n = f"{wanted}-{n}", n + 1
        return name

    def _existing_providers(self) -> set[str]:
        try:
            return set(self.s.store.preview(lambda document: None).providers)
        except (ModelsConfigError, ValueError):
            return set()

    # ─── checking a login ────────────────────────────────────────────────

    def _checked(self, provider: _Provider) -> None:
        """Log in to *provider* (free) and keep it, fixed, as it is, or not at all."""
        label = _capitalised(type_label(provider.connection["type"]))
        while True:
            self.ui.say("Checking your login (free: nothing is sent to a model) …", tone="dim")
            listed = self._discover(provider)
            if listed.ok:
                ready = sum(m.availability is Availability.AVAILABLE for m in listed.models)
                named = (
                    ""
                    if provider.name == provider.connection["type"]
                    else (f" (saved as {provider.name})")
                )
                found = len(listed.models)
                self.ui.say(
                    f"✓ {label} works{named}: {found} model{'' if found == 1 else 's'} found, "
                    f"{ready} ready for your account",
                    tone="ok",
                )
                self._listed[provider.name] = listed
                self._providers.append(provider)
                return
            self.ui.say(f"✗ That didn't work: {listed.problem}", tone="warn")
            if listed.fix:
                self.ui.say(f"  {listed.fix}", tone="dim")
            what = self.ui.choose(
                "What would you like to do?",
                [
                    Option("retry", "Try again", "after you've fixed it"),
                    Option("redo", "Change what I typed"),
                    Option("keep", "Keep it anyway", "and fix it later"),
                    Option("drop", "Leave it out"),
                ],
            )
            if what == "keep":
                self._providers.append(provider)
                return
            if what == "drop":
                self._forget_keys_of(provider)
                return
            if what == "redo":
                provider = _Provider(
                    provider.name,
                    self._settings_for(provider.connection["type"], provider.name),
                    provider.model,
                )

    def _forget_keys_of(self, provider: _Provider) -> None:
        """Remove the keys this run stored for *provider*, now left out."""
        used = provider.connection.get("auth", {}).values()
        self._forget({v.removeprefix("secret:") for v in used if isinstance(v, str)})

    def _forget(self, names: set[str]) -> None:
        for name in names & self._stored:
            try:
                self.s.store.forget_secret(name)
            except PresenceNotConfirmed:
                continue  # kept; the presence check said no
            self._stored.discard(name)

    def _discover(self, provider: _Provider) -> Discovery:
        edit = combine(add_provider(provider.name, provider.connection), use(f"{provider.name}/-"))
        try:
            config = self.s.store.preview(edit)
        except (ModelsConfigError, ConfigEditError) as exc:
            return Discovery(provider.name, problem=str(exc))
        snapshot = snapshot_of(config, read_secrets_file(self.s.store.secrets_path))
        access = access_for(
            config, provider.name, secrets=snapshot.secrets, unavailable=snapshot.unavailable
        )
        return self.s.discover(access)

    # ─── models and writing ──────────────────────────────────────────────

    def _write(self, expected: str, default: str) -> bool:
        edits: list[Edit] = [add_provider(p.name, p.connection) for p in self._providers]
        edits += [
            add_model(_alias_for(p.model), provider=p.name, model_id=p.model, **p.model_settings)
            for p in self._providers
            if p.model and p.model_settings
        ]
        if default:
            edits.append(use(default))
        try:
            self.s.store.apply(combine(*edits), expected=expected)
        except (ConfigEditError, ModelsConfigError, StaleWrite) as exc:
            self.ui.say(f"✗ Nothing was saved: {exc}", tone="warn")
            return False
        self.ui.say(f"✓ Saved in {self.s.store.models_path}", tone="ok")
        self.ui.say(
            "Change the model any time with /model in a chat. Another provider: "
            "`yuyutsava models add`. Everything about models: `yuyutsava models`.",
            tone="dim",
        )
        self._name_leftovers()
        return True

    def _name_leftovers(self) -> None:
        left = [leftover for leftover in self.s.leftovers() if leftover.files]
        if not left:
            return
        files = ", ".join(sorted({str(path) for item in left for path in item.files}))
        self.ui.say(
            f"{', '.join(item.name for item in left)} in {files} "
            f"{'is' if len(left) == 1 else 'are'} not used any more. "
            "`yuyutsava models clean-env` removes what is left over.",
            tone="dim",
        )

    def _choose_model(self) -> str:
        options = [*self._model_options(), Option("", "Another model: I'll type its name")]
        chosen = self.ui.choose(
            "Which model should YUYUTSAVA use?", options, name="Model", back=True
        )
        if chosen:
            return chosen
        model = self._required(
            "The model's name, as the provider writes it (e.g. gemini-3.5-flash)", ""
        )
        return f"{self._providers[-1].name}/{model}"

    def _model_options(self) -> list[Option]:
        seen: set[str] = set()
        options: list[Option] = []
        for provider in self._providers:
            label = type_label(provider.connection["type"])
            if provider.suggestion:
                reference = provider.suggestion
                seen.add(reference)
                seen.add(f"{provider.name}/{provider.model}")
                hint = "what YUYUTSAVA uses today"
                options.append(Option(reference, f"{provider.model} · {label}", hint))
            listed = self._listed.get(provider.name)
            ready = [
                m
                for m in (listed.models if listed else ())
                if m.availability is Availability.AVAILABLE
            ]
            for model in ready:
                reference = f"{provider.name}/{model.id}"
                if reference not in seen:
                    seen.add(reference)
                    options.append(
                        Option(reference, f"{model.id} · {label}", _window(model.context_window))
                    )
        return options


def _alias_for(model_id: str) -> str:
    """A ``[models]`` name for *model_id*: the id itself, with what a name cannot hold replaced."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "-", model_id).strip("-._") or "model"
    return name if name[0].isalnum() else f"m-{name}"


def _env_keys(connection: Mapping[str, Any]) -> list[str]:
    """The environment variables *connection*'s login reads its keys from."""
    auth = connection.get("auth", {})
    return [
        value.removeprefix("env:")
        for value in auth.values()
        if isinstance(value, str) and value.startswith("env:")
    ]


def _capitalised(label: str) -> str:
    """ "an OpenAI-compatible server" as the start of a line: "An OpenAI-compatible server"."""
    return label[:1].upper() + label[1:]


def _window(tokens: int | None) -> str:
    """``1048576`` as "1M context", ``131072`` and ``128000`` as "128k context"; "" when unknown."""
    if not tokens:
        return ""
    unit = 1024 if tokens % 1024 == 0 else 1000
    if tokens >= unit * unit:
        return f"{tokens // (unit * unit)}M context"
    return f"{tokens // unit}k context"


__all__ = ["Services", "SetupWizard"]
