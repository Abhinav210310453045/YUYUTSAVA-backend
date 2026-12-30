"""Web search provider settings, from the environment."""

from __future__ import annotations

from dataclasses import dataclass

from yuyutsava.config.env import env

#: What an agent is told to do when no ws_* tool is listed. Every prompt that says
#: the agent can search the web carries it: with no key those tools do not exist,
#: and the agent would otherwise keep looking for them.
WHEN_NOT_SET_UP = (
    "If no ws_*_search tool is listed or found, web search is not set up on this "
    "computer. Then say so in one line, tell the user it needs a free Tavily key added "
    "with `yuyutsava setup --section search`, and do what you can without it."
)

#: Added to a provider's refusal, for the agent to pass on.
WHEN_REFUSED = (
    "If the key is wrong or out of credit, the user can change it with "
    "`yuyutsava setup --section search`."
)

# ---------------------------------------------------------------------------
# Search provider config
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SearchConfig:
    """API keys for external web search providers (Tavily, Exa).

    Missing keys are not an error — the corresponding ws_* tools are simply
    absent from make_search_tools() output. No provider configured = no tools.
    """

    tavily_api_key: str = ""
    exa_api_key: str = ""

    @classmethod
    def from_env(cls) -> SearchConfig:
        """Build from env; missing keys leave the provider unavailable."""
        return cls(
            tavily_api_key=env("TAVILY_API_KEY"),
            exa_api_key=env("EXA_API_KEY"),
        )

    def is_available(self) -> dict[str, bool]:
        """Return which providers have a configured API key."""
        return {
            "tavily": bool(self.tavily_api_key),
            "exa": bool(self.exa_api_key),
        }
