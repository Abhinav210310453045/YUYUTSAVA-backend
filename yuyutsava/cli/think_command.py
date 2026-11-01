"""``/think`` in a chat: how hard this conversation thinks, and changing it.

* ``/think`` — the five levels; ● marks this chat's, and each says what it means on
  this chat's model.
* ``/think <level>`` — this conversation thinks at it from your next message. The
  choice is the session's, so it stays with the conversation here and in the app,
  and it reaches the helpers and background tasks the chat starts.
* ``/think default <level>`` — every chat's default, written to ``models.toml``.
* ``/think reset`` — this conversation follows ``models.toml`` again.
* ``/think toggle`` — off, and back. What ``Ctrl+T`` sends in the split view.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from yuyutsava.ansi import CHROME, DIM, KEY, OK, RESET, VALUE, WARN
from yuyutsava.llm.config.edits import ConfigEditError, default_thinking
from yuyutsava.llm.config.loader import ModelsConfigError
from yuyutsava.llm.config.store import ConfigStore, StaleWrite
from yuyutsava.llm.providers.registry import provider_for
from yuyutsava.llm.selection import TaskModels
from yuyutsava.llm.target import ModelTarget
from yuyutsava.llm.thinking import LEVELS, Style, ThinkingLevel, level_named
from yuyutsava.storage.models import ModelChoice
from yuyutsava.storage.sessions.store import SessionStore

USAGE = "/think [off|low|medium|high|max] · /think default <level> · /think reset"


def _meaning(style: Style, level: ThinkingLevel) -> str:
    """What *level* comes to on this model, when that is worth saying."""
    if level is ThinkingLevel.OFF and not style.stops:
        return "this model always thinks a little"
    word = style.applied(level)
    return "" if not word or word == level.value else f"this model calls it {word}"


@dataclass
class ThinkCommand:
    """``/think`` for one chat: what it reads and writes, nothing about the terminal."""

    models: TaskModels
    sessions: SessionStore
    store: ConfigStore

    async def run(self, session_id: str, args: list[str]) -> list[str]:
        """The lines to show for ``/think <args>``."""
        choice = (await self.sessions.get(session_id)).models
        target = self._target(choice)
        if not args:
            return self._listing(choice, target)
        head, rest = args[0], args[1:]
        if head == "reset":
            await self.sessions.set_model_choice(session_id, replace(choice, thinking=""))
            return [
                f"  {OK}✓{RESET} this chat follows models.toml again, from your next message"
            ]
        if head == "default":
            return self._make_default(rest[0] if rest else "")
        if head == "toggle":
            return await self._toggle(session_id, choice, target)
        return await self._set(session_id, choice, head)

    def level_of(self, choice: ModelChoice) -> ThinkingLevel:
        """How *choice*'s conversation thinks on its next turn."""
        return level_named(choice.thinking) or self._target(choice).thinking

    # ─── reading ─────────────────────────────────────────────────────────

    def _target(self, choice: ModelChoice) -> ModelTarget:
        return self.models.resolve(choice.model) if choice.model else self.models.target("chat")

    def _listing(self, choice: ModelChoice, target: ModelTarget) -> list[str]:
        style = provider_for(target).thinking_for(target)
        if not style.thinks:
            return [f"  {DIM}{target.reference} takes no thinking setting{RESET}"]
        current = self.level_of(choice)
        lines = [f"{KEY}thinking{RESET} {DIM}(● this chat, on {target.reference}){RESET}"]
        for level in LEVELS:
            mark = f"{OK}●{RESET}" if level is current else f"{CHROME}○{RESET}"
            meaning = _meaning(style, level)
            tail = f"  {DIM}{meaning}{RESET}" if meaning else ""
            lines.append(f"  {mark} {level.value}{tail}")
        lines.append(f"  {DIM}{USAGE}{RESET}")
        return lines

    # ─── changing ────────────────────────────────────────────────────────

    async def _set(self, session_id: str, choice: ModelChoice, name: str) -> list[str]:
        level = level_named(name)
        if level is None:
            return [f"  {WARN}✗{RESET} no thinking level {name!r}", f"  {DIM}{USAGE}{RESET}"]
        await self.sessions.set_model_choice(session_id, replace(choice, thinking=level.value))
        return [
            f"  {OK}✓{RESET} this chat thinks at {VALUE}{level.value}{RESET} "
            "from your next message"
        ]

    async def _toggle(
        self, session_id: str, choice: ModelChoice, target: ModelTarget
    ) -> list[str]:
        """Off when it thinks; when it is off, back to what ``models.toml`` says."""
        if self.level_of(choice) is ThinkingLevel.OFF:
            await self.sessions.set_model_choice(session_id, replace(choice, thinking=""))
            return [f"  {OK}✓{RESET} thinking on, at {VALUE}{target.thinking.value}{RESET}"]
        await self.sessions.set_model_choice(session_id, replace(choice, thinking="off"))
        return [f"  {OK}✓{RESET} thinking off, from your next message"]

    def _make_default(self, name: str) -> list[str]:
        level = level_named(name)
        if level is None:
            return [f"  {WARN}✗{RESET} no thinking level {name!r}", f"  {DIM}{USAGE}{RESET}"]
        try:
            self.store.apply(default_thinking(level.value), expected=self.store.read().digest)
        except (ConfigEditError, ModelsConfigError, StaleWrite) as exc:
            return [f"  {WARN}✗{RESET} {exc}"]
        self.models.reload()
        return [f"  {OK}✓{RESET} chats now think at {VALUE}{level.value}{RESET} by default"]


__all__ = ["USAGE", "ThinkCommand"]
