"""Splitting text into the words a search is made of.

A word is a run of letters, digits and combining marks, in any script. The marks
matter: Hindi vowel signs are marks, and a splitter that drops them breaks every
word into pieces. SQLite's index is told to split the same way
(:data:`yuyutsava.retrieval.text.TOKENIZER`).
"""

from __future__ import annotations

import unicodedata

#: Words that say nothing about what is being looked for.
STOP_WORDS = frozenset(
    """
    a about after again all also am an and any are aren as at be because been before being but by
    can could couldn did didn do does doesn doing don done for from get got had hadn has hasn have
    haven having he hello her here hey hi him his how i if in into is isn it its just let like ll me
    more most my no not now of off ok okay on once only or other our out over own please re same she
    should shouldn so some such tell than thank thanks that the their them then there these they
    this those to too under until up us ve very was wasn we were weren what when where which while
    who why will with won would wouldn yeah yes you your
    """.split()
)

#: A search made from a long message keeps this many words, half from each end:
#: people put the question first or last, and paste in the middle.
MAX_QUERY_WORDS = 32

_ENDINGS = ("ations", "ation", "ings", "ing", "edly", "ies", "ied", "ly", "ed", "es", "s", "e")
_SHORTEST_STEM = 3


def _in_word(char: str) -> bool:
    category = unicodedata.category(char)
    return category[0] in "LN" or category in ("Mc", "Mn", "Co")


def split_words(text: str) -> list[str]:
    """Every word of *text* in order, lower case."""
    return "".join(c if _in_word(c) else " " for c in text.lower()).split()


def query_words(text: str) -> list[str]:
    """The words worth searching for, each once. Empty when *text* has none."""
    words = [w for w in dict.fromkeys(split_words(text)) if len(w) > 1 and w not in STOP_WORDS]
    if len(words) <= MAX_QUERY_WORDS:
        return words
    half = MAX_QUERY_WORDS // 2
    return words[:half] + words[-half:]


def _stem(word: str) -> str:
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= _SHORTEST_STEM:
            word = word[: -len(ending)]
            break
    return word[:-1] if len(word) > 4 and word[-1] == word[-2] else word


def overlap(a: str, b: str) -> float:
    """How much two texts share, 0 to 1: common words over all their words.

    Says that two texts are about the same thing, never that they say the same
    thing: "the dog is called Rex" and "the dog is called Max" overlap heavily.
    """
    left = {_stem(w) for w in split_words(a) if len(w) > 1 and w not in STOP_WORDS}
    right = {_stem(w) for w in split_words(b) if len(w) > 1 and w not in STOP_WORDS}
    both = left | right
    return len(left & right) / len(both) if both else 0.0


__all__ = ["MAX_QUERY_WORDS", "STOP_WORDS", "overlap", "query_words", "split_words"]
