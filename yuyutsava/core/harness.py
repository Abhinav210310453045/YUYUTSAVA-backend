"""deepagents' harness, as this system builds it.

Two things deepagents puts on every graph are left out: its own summarizer
(below), and the ``general-purpose`` helper it adds when a graph names none.
That helper gets none of this system's policies: it held the raw ``execute`` and
file tools with nothing in front of them, and it was there even with subagents
switched off.

## The summarizer

``create_deep_agent`` puts its ``SummarizationMiddleware`` on every graph it
builds — the master, the general-purpose subagent and each declared subagent.
That summarizer decides from the model a graph was **built** with: it fires at
0.85 of that model's window, and on a provider's overflow error it summarizes
with that same model. A conversation that switches model (``llm/switch``) would
then summarize too early on a larger window, or call a provider the user has
since removed.

This system's own compactor (:class:`~yuyutsava.context.compaction.YuyutsavaCompactionMiddleware`)
already runs first (0.7 of the window), steers under the model each turn runs
on, and carries the overflow fallback, so it owns summarization (design rule 12,
owner's decision 2026-10-02, revisitable). What goes with deepagents' copy: its
``/conversation_history`` offload file — the transcript store and the
``ctx_history*`` readers cover evicted turns — and its clipping of
``write_file``/``edit_file`` arguments.

deepagents excludes middleware through a **harness profile**, looked up by the
provider of the model a graph is built on. :func:`leave_out_deepagents_extras`
registers the exclusion under that provider before each build;
``test/framework_contract/test_summarizer_exclusion_contract.py`` proves it
takes effect for every provider type this system builds.

## The prompt suffix follows the model

A profile can also carry a ``system_prompt_suffix`` — deepagents ships them for
some Claude and OpenAI Codex models — which deepagents bakes into the system
prompt from the build model. :func:`retarget_prompt` swaps it for the suffix of
the model a turn actually runs on (design rule 13); the model switch calls it
(``llm/switch``).
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    register_harness_profile,
)

# The functions deepagents itself uses to find a pre-built model's profile, so the
# key registered here is the key it looks up, and the suffix read is the one it
# applied (pinned by test/framework_contract/test_summarizer_exclusion_contract.py).
from deepagents._models import get_model_provider
from deepagents.profiles.harness.harness_profiles import (
    _get_harness_profile,
    _harness_profile_for_model,
)
from langchain_core.messages import SystemMessage

#: deepagents' summarizer, by the public name its middleware reports. A name
#: rather than the class: the class is private, and the name cannot match this
#: system's compactor, which reports its own.
_SUMMARIZER = "SummarizationMiddleware"

logger = logging.getLogger("yuyutsava.core.harness")

#: Registration merges into deepagents' registry; one at a time.
_lock = threading.Lock()


def leave_out_deepagents_extras(model: Any) -> bool:
    """Make every deepagents graph built on *model*'s provider leave out both extras.

    ``False`` when the provider cannot be told, and so nothing could be left out.

    Merged by deepagents into whatever that provider already has, and into any
    model-level profile it ships (Claude's, for one). Registered once per
    provider: deepagents logs every re-registration as a merge, and a switched
    turn asks for its model's profile on every call — that was a log line in the
    chat each time. A model whose provider cannot be told — a test double —
    keeps the summarizer, and says so.
    """
    provider = get_model_provider(model)
    if not provider:
        logger.warning(
            "cannot tell which provider %s belongs to; its deepagents graph keeps "
            "deepagents' summarizer",
            type(model).__name__,
        )
        return False
    with _lock:
        registered = _get_harness_profile(provider)
        if registered is None or _SUMMARIZER not in registered.excluded_middleware:
            register_harness_profile(
                provider,
                HarnessProfile(
                    excluded_middleware={_SUMMARIZER},
                    general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
                ),
            )
    return True


def prompt_suffix(model: Any) -> str:
    """The ``system_prompt_suffix`` deepagents adds to prompts for *model*; ``""`` for none.

    *model*'s provider is registered first, as for a graph build: once any
    profile is registered, deepagents warns on every lookup that matches none,
    and a model a turn switched to has had no build to register it.
    """
    leave_out_deepagents_extras(model)
    return _harness_profile_for_model(model, None).system_prompt_suffix or ""


def retarget_prompt(system_message: Any, built: Any, model: Any) -> Any:
    """*system_message* as written for *model* rather than *built*, the graph's own.

    Removes *built*'s suffix where deepagents put it (after a blank line) and
    appends *model*'s at the end — where in the prompt it sits does not change
    what it asks. Unchanged when both models share a suffix, or have none.
    """
    old, new = prompt_suffix(built), prompt_suffix(model)
    if old == new or system_message is None:
        return system_message
    blocks: list[Any] = []
    removed = not old
    for block in system_message.content_blocks:
        if not removed and block.get("type") == "text" and f"\n\n{old}" in block["text"]:
            block = {**block, "text": block["text"].replace(f"\n\n{old}", "", 1)}
            removed = True
        blocks.append(block)
    if new:
        blocks.append({"type": "text", "text": f"\n\n{new}"})
    return SystemMessage(content_blocks=blocks)


__all__ = ["leave_out_deepagents_extras", "prompt_suffix", "retarget_prompt"]
