"""One list to choose from: arrow keys, or type to find.

``prompt_toolkit``'s own ``choice`` leaves every list it showed on screen, which
is right for a setup read from top to bottom and wrong for a menu a person walks
in and out of. This one takes itself away when it is answered, goes back on Esc,
and finds by typing, so a long list never has to be read.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.key_processor import KeyPressEvent
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

from yuyutsava.ansi import palette

#: What :func:`pick` returns for Esc.
BACK = object()

#: Lines around the list: the title, the search line, the note, the keys, and blanks.
_AROUND = 8


@dataclass(frozen=True)
class Row:
    """One thing to choose."""

    value: Any
    label: str
    #: Shown beside it: what it is set to now.
    now: str = ""
    #: Shown under the list while it is the one selected.
    about: str = ""
    #: Other words that find it.
    words: str = ""

    def matches(self, query: str) -> bool:
        text = f"{self.label} {self.now} {self.about} {self.words}".lower()
        return all(word in text for word in query.lower().split())


class _Picker:
    def __init__(
        self, title: str, rows: Sequence[Row], *, find: Sequence[Row], selected: Any
    ) -> None:
        self._title = title
        self._rows = list(rows)
        #: What typing searches; more than is listed, when a menu has levels.
        self._find = list(find) or self._rows
        self._query = ""
        self._at = next((i for i, row in enumerate(self._rows) if row.value == selected), 0)

    @property
    def _showing(self) -> list[Row]:
        if not self._query:
            return self._rows
        return [row for row in self._find if row.matches(self._query)]

    def _type(self, query: str) -> None:
        self._query, self._at = query, 0

    def _move(self, by: int) -> None:
        if count := len(self._showing):
            self._at = (self._at + by) % count

    def _text(self) -> list[tuple[str, str]]:
        size = get_app().output.get_size()
        width = max(20, size.columns - 1)
        rows = self._showing
        room = max(3, size.rows - _AROUND)
        first = max(0, min(self._at - room // 2, len(rows) - room))
        visible = rows[first : first + room]
        label_width = min(max((get_cwidth(r.label) for r in visible), default=0), width // 2)

        out = [("class:title", f"{self._title}\n")]
        out += [("class:query", f"  Find: {self._query}\n")] if self._query else [("", "\n")]
        for number, row in enumerate(visible, first):
            here = number == self._at
            label = _fit(row.label, label_width)
            now = _fit(row.now, max(0, width - label_width - 7)).rstrip()
            out.append(("class:here" if here else "", f"  {'❯' if here else ' '} {label}"))
            out.append(("class:quiet", f"   {now}\n"))
        if not rows:
            out.append(("class:quiet", "    Nothing matches. Backspace to change it.\n"))
        elif len(rows) > room:
            out.append(("class:quiet", f"    {self._at + 1} of {len(rows)}\n"))
        about = rows[self._at].about if rows else ""
        out.append(("", f"\n  {_fit(about, width - 2).rstrip()}\n"))
        out.append(("class:quiet", "  ↑↓ move · Enter choose · type to find · Esc back"))
        return out

    def _keys(self) -> KeyBindings:
        keys = KeyBindings()

        @keys.add("up")
        def _(event: KeyPressEvent) -> None:
            self._move(-1)

        @keys.add("down")
        def _(event: KeyPressEvent) -> None:
            self._move(1)

        @keys.add("enter")
        def _(event: KeyPressEvent) -> None:
            if rows := self._showing:
                event.app.exit(result=rows[self._at].value)

        @keys.add("escape", eager=True)
        def _(event: KeyPressEvent) -> None:
            if self._query:
                self._type("")
            else:
                event.app.exit(result=BACK)

        @keys.add("backspace")
        def _(event: KeyPressEvent) -> None:
            self._type(self._query[:-1])

        @keys.add("c-c")
        @keys.add("<sigint>")
        def _(event: KeyPressEvent) -> None:
            event.app.exit(exception=KeyboardInterrupt())

        @keys.add("c-d")
        def _(event: KeyPressEvent) -> None:
            event.app.exit(exception=EOFError())

        @keys.add(Keys.Any)
        def _(event: KeyPressEvent) -> None:
            if event.data.isprintable():
                self._type(self._query + event.data)

        return keys

    def run(self) -> Any:
        colours = palette()
        app: Application[Any] = Application(
            layout=Layout(
                Window(
                    FormattedTextControl(self._text, focusable=True, show_cursor=False),
                    dont_extend_height=True,
                )
            ),
            key_bindings=self._keys(),
            style=Style.from_dict(
                {
                    "title": f"bold {colours['key']}",
                    "here": f"bold {colours['you']}",
                    "query": colours["you"],
                    "quiet": colours["chrome"],
                }
            ),
            erase_when_done=True,
        )
        return app.run()


def _fit(text: str, width: int) -> str:
    """*text* in exactly *width* columns, cut with ``…`` when it is longer."""
    text = " ".join(text.split())
    if get_cwidth(text) <= width:
        return text + " " * (width - get_cwidth(text))
    while text and get_cwidth(text) > width - 1:
        text = text[:-1]
    return f"{text}…" if width > 0 else ""


def pick(title: str, rows: Sequence[Row], *, find: Sequence[Row] = (), selected: Any = None) -> Any:
    """The value of the row chosen, or :data:`BACK`. *find* is what typing searches."""
    return _Picker(title, rows, find=find, selected=selected).run()


__all__ = ["BACK", "Row", "pick"]
