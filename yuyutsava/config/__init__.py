"""Configuration. These have no dependencies, and every layer may read them:

    env        reading settings from the environment (``env``, ``env_flag``, …)
    limits     size limits and timing (``LIMITS``, ``TIMING``)
    execution  where tools run (``DockerSettings``, ``LocalSettings``)
    search     web search providers (``SearchConfig``)

They import nothing from ``yuyutsava`` outside this package and ``platform``.
Reading and writing the settings files (``env_file``, ``settings_file``,
``source``) needs the state directory, and ``checks`` the database, so those four
sit higher (docs/code-review/v0.1.0/01-standards.md §3).

This package re-exports nothing: import a name from the module that owns it.
Settings that belong to one subsystem live with it — ``llm.settings``,
``events.config``, ``daemon.config``.
"""
