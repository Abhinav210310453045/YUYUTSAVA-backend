# Working on YUYUTSAVA

Read [CONTRIBUTING.md](CONTRIBUTING.md) first. This page holds the rules that are
easiest to get wrong.

## Versions and branches

Versions are `MAJOR.MINOR.PATCH`. The branch name carries the number it will ship as.

| Change | Number | Branch | Example |
|---|---|---|---|
| A big new release, or something users rely on changes | first | `release/2.0.0` | 1.4.2 → 2.0.0 |
| A new feature | second | `feature/1.1.0-<name>` | 1.0.0 → 1.1.0 |
| A fix for that feature | third | `fix/1.1.1-<name>` | 1.1.0 → 1.1.1 |

- Start features from `main`. It is always releasable.
- A fix found **before** its feature has merged starts from the feature branch and
  merges back into it. The feature ships as the highest number it reached.
- A fix found **after** release starts from `main`.
- Two features at once take the next two free numbers. If the later one ships
  first, renumber the other before it merges: versions only go up.
- Before starting a branch, look at the tags and open branches for the next free number.
- A published version is never changed or reused. Fix it with the next patch.
- Test releases are `1.1.0rc1`, `1.1.0rc2` (`1.1.0-rc.1` in `electron-app/`).

Set the version with `python scripts/set_version.py 1.1.0`; it changes every file
that holds it. Add the change to `CHANGELOG.md` in the same branch.

**Never push, tag, publish or merge into `main` unless the owner asks for it.**
The steps are in [Making a release](CONTRIBUTING.md#making-a-release).

## Settings

- An installed user has no checkout and no `.env`. Settings live in
  `~/.yuyutsava/settings.toml`, models in `models.toml`, keys for them in `secrets.toml`.
- A new setting goes in `yuyutsava/config/catalog.py`, so `yuyutsava config set`,
  setup and the app all know it. An internal one goes in `INTERNAL` there, with a reason.
- Never tell a user to run `scripts/install.py`, `pip install` or edit a `.env`.
  Use the commands from `yuyutsava/config/installation.py`, which fit how they installed it.
