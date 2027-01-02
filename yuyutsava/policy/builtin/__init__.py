"""Built-in policies that an agent build switches on from its profile.

- :mod:`~yuyutsava.policy.builtin.budget` — ``BudgetPolicy``, the cumulative-spend
  ceiling for one task
- :mod:`~yuyutsava.policy.builtin.usage` — ``UsagePolicy``, one ``llm_usage`` row per
  model call
- :mod:`~yuyutsava.policy.builtin.permission` — ``GatewayPolicy``, which puts the
  permission gateway (:mod:`yuyutsava.permissions`) in front of every tool
- :mod:`~yuyutsava.policy.builtin.tool_permissions` — the daily limits of ``ws_*``
  searches, from ``~/.yuyutsava/permissions.json``
- :mod:`~yuyutsava.policy.builtin.filesystem_prompt` — ``FilesystemPromptPolicy``,
  which strips deepagents' filesystem block from the system prompt
- :mod:`~yuyutsava.policy.builtin.tool_filter` — ``ToolFilterPolicy``, which hides
  lazily-discovered tool families from the model
- :mod:`~yuyutsava.policy.builtin.subagent_gate` — ``SubagentGatePolicy``, which
  enforces the user's subagent switches
- :mod:`~yuyutsava.policy.builtin.retrieval_injection` — retrieved memory and skills
  injected before a model call
- :mod:`~yuyutsava.policy.builtin.voice_style` — ``VoiceStylePolicy``, a spoken-style
  addendum on voice turns

This package re-exports nothing: import a name from the module that owns it.
"""
