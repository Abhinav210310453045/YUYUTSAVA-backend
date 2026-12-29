"""What to tell a person when a model doesn't answer.

One wording for every surface: the prompt that offers another model, a failed turn's
line in the terminal, the app's error, a background task that stopped. A title says
what happened to which model; the text says what that means and what helps, in the
provider's own words where only it knows why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from yuyutsava.llm.config.messages import type_label
from yuyutsava.llm.naming import model_label, runs_here
from yuyutsava.llm.target import ModelTarget
from yuyutsava.llm.trouble import Kind, Trouble, provider_sentence, read_trouble


@dataclass(frozen=True)
class Words:
    """A failure as a person reads it."""

    title: str
    text: str

    def line(self) -> str:
        """Both on one line, for a surface with room for one."""
        return f"{self.title}. {self.text}".rstrip()


#: ``{model}`` and ``{provider}`` are names as the user knows them.
_TITLES = {
    Kind.BUSY: "{model} is busy",
    Kind.DOWN: "{model} isn't working right now",
    Kind.OFFLINE: "Can't reach {provider}",
    Kind.LOGIN: "{provider} didn't accept your login",
    Kind.REFUSED: "Your account can't use {model}",
    Kind.NO_QUOTA: "You've reached your limit for {model}",
    Kind.MISSING: "{provider} doesn't have {model}",
    Kind.TOO_LONG: "This chat is too long for {model}",
    Kind.REJECTED: "{model} couldn't take this message",
}

_TEXTS = {
    Kind.BUSY: "{provider} is getting too many requests right now.",
    Kind.DOWN: "{provider} had a problem on its side.",
    Kind.OFFLINE: "Check your internet connection.",
    Kind.LOGIN: (
        "The key may be wrong or expired. Update it in Settings, under Models, or with "
        "`yuyutsava models secrets set`."
    ),
    Kind.REFUSED: "Waiting won't fix this.",
    Kind.NO_QUOTA: "Trying again won't help until there is more.",
    Kind.MISSING: (
        "It may have been renamed, or not be offered in your region. "
        "`yuyutsava models discover` lists the ones you can use."
    ),
    Kind.TOO_LONG: (
        "It doesn't fit, even with the older messages summarised. A model that can read more "
        "can carry on, or start a new chat."
    ),
    Kind.REJECTED: "",
}

#: Where the provider's own sentence says more than ours does.
_QUOTED = frozenset({Kind.REFUSED, Kind.NO_QUOTA, Kind.REJECTED})


def in_words(
    trouble: Trouble,
    *,
    model: str = "the model",
    provider: str = "the provider",
    local: bool = False,
) -> Words:
    """*trouble* for the user. *local* says the provider is a server on this computer."""
    names = {"model": model, "provider": provider}
    parts = []
    if trouble.said and trouble.kind in _QUOTED:
        parts.append(f'{provider} says: "{trouble.said}"')
    if local and trouble.kind is Kind.OFFLINE:
        parts.append(f"Is {provider} running on this computer?")
    else:
        parts.append(_TEXTS[trouble.kind].format(**names))
    if trouble.link:
        parts.append(f"You can ask for more at {trouble.link}")
    return Words(
        _capital(_TITLES[trouble.kind].format(**names)),
        _capital(" ".join(part for part in parts if part)),
    )


def failure_of(target: ModelTarget, trouble: Trouble) -> Words:
    """*trouble* on *target*, naming it and its provider."""
    return in_words(
        trouble,
        model=model_label(target.model),
        provider=type_label(target.type),
        local=runs_here(target),
    )


def describe_model_failure(exc: BaseException) -> str | None:
    """One line saying why a model call failed and what helps, or ``None`` for anything else."""
    if isinstance(exc, ModelGaveUp):
        return exc.words.line()
    trouble = read_trouble(exc)
    if trouble is None or (trouble.kind is Kind.REJECTED and not trouble.said):
        return None
    if trouble.kind is Kind.REJECTED:
        return trouble.said
    return in_words(trouble).line()


def readable_failure(exc: BaseException) -> str:
    """*exc* as a person should read it on screen: never a dump of a provider's JSON."""
    said = describe_model_failure(exc) or provider_sentence(exc) or str(exc)
    return _capital(said) if said else type(exc).__name__


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


class ModelGaveUp(RuntimeError):
    """A turn stopped because its model didn't answer, and the user has been told why."""

    def __init__(self, words: Words) -> None:
        super().__init__(words.line())
        self.words = words


_ABOUT_THINKING = re.compile(r"thinking|reasoning|thought|effort|budget_tokens", re.IGNORECASE)


def refuses_thinking(exc: BaseException) -> bool:
    """Whether *exc* is a provider refusing what it was sent about thinking.

    A 400 alone would also be a bad image or a broken history, and retrying those
    without thinking would turn thinking off for nothing.
    """
    trouble = read_trouble(exc)
    return (
        trouble is not None
        and trouble.status == 400
        and _ABOUT_THINKING.search(str(exc)) is not None
    )


__all__ = [
    "ModelGaveUp",
    "Words",
    "describe_model_failure",
    "failure_of",
    "in_words",
    "readable_failure",
    "refuses_thinking",
]
