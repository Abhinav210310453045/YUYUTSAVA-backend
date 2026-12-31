"""The sandbox on a Mac: a profile for the built-in ``sandbox-exec``.

Everything starts denied and what a command needs is opened again. The last rule
that matches wins, so the profile goes from wide to narrow: the project may be
written, then nothing in it deleted, then the allowed folders, then what stays
protected whatever else was said.

Apple calls ``sandbox-exec`` outdated and gives no replacement for a command line
tool. Claude Code, Codex and Chrome depend on the same system.
"""

from __future__ import annotations

import os
import re
import subprocess
from functools import lru_cache

from yuyutsava.sandbox.spec import Spec, own_ports

_SANDBOX_EXEC = "/usr/bin/sandbox-exec"

#: What programs need to start, and where they are installed. No user files here.
_SYSTEM_READ = (
    "/usr /bin /sbin /System /Library /opt /Applications /private/etc /private/var/select "
    "/private/var/db/dyld /private/var/db/timezone /private/var/db/DarwinDirectory "
    "/private/var/run/resolv.conf /dev /nix /cores"
).split()

#: Services a plain program talks to. Not in the list, each for a reason: the
#: pasteboard, the keychain, Apple events (which make *other* apps do things),
#: Launch Services and launchd's job submission (which start programs outside).
_SERVICES = (
    "com.apple.system.opendirectoryd.libinfo",
    "com.apple.system.opendirectoryd.membership",
    "com.apple.system.notification_center",
    "com.apple.system.logger",
    "com.apple.logd",
    "com.apple.trustd",
    "com.apple.trustd.agent",
    "com.apple.SystemConfiguration.configd",
    "com.apple.bsd.dirhelper",
    "com.apple.diagnosticd",
    "com.apple.FSEvents",
)

#: Programs whose whole job is to get something done outside, by asking a service.
_NEVER_RUN = (
    "/usr/bin/osascript /usr/bin/open /bin/launchctl /usr/bin/security /usr/bin/pbcopy "
    "/usr/bin/pbpaste /usr/sbin/screencapture /usr/bin/sudo /usr/bin/crontab /usr/bin/at "
    "/usr/bin/automator /usr/bin/shortcuts"
).split()


@lru_cache(maxsize=1)
def works() -> bool:
    """Whether a profile can be applied here. Not inside another sandbox, for one."""
    if not os.path.exists(_SANDBOX_EXEC):
        return False
    probe = [_SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"]
    try:
        return subprocess.run(probe, capture_output=True, timeout=10).returncode == 0  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return False


def _text(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _under(paths: tuple[str, ...] | list[str]) -> str:
    return " ".join(f"(subpath {_text(p)})" for p in paths)


def _name_pattern(name: str) -> str:
    """A file name with ``*`` as a pattern, in any case: the disk ignores it."""
    parts = []
    for ch in name:
        if ch == "*":
            parts.append("[^/]*")
        elif ch.isalpha():
            parts.append(f"[{ch.lower()}{ch.upper()}]")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def _named(names: tuple[str, ...], root: str) -> str:
    """Matches a file or folder with one of *names* anywhere under *root*, and all in it."""
    listed = "|".join(_name_pattern(n) for n in names)
    pattern = f"^{re.escape(root.rstrip('/'))}/(.*/)?({listed})(/|$)"
    return f'(regex #"{pattern}")'


def profile(spec: Spec, proxy_port: int) -> str:
    """The profile for one command."""
    project = (spec.project,)
    readable = (*spec.readable, *project, *spec.scratch)
    writable = (*project, *spec.scratch)
    rules = [
        "(version 1)",
        "(deny default)",
        "(allow process-fork)",
        "(allow process-exec)",
        "(allow process-info* (target same-sandbox))",
        "(allow signal (target same-sandbox))",
        "(allow sysctl-read)",
        "(allow pseudo-tty)",
        "(allow ipc-posix-sem)",
        "(allow ipc-posix-shm)",
        "(allow mach-priv-task-port (target same-sandbox))",
        f"(allow mach-lookup {' '.join(f'(global-name {_text(s)})' for s in _SERVICES)})",
        "(allow file-read-metadata)",
        f'(allow file-read* (literal "/") {_under(_SYSTEM_READ)})',
        f"(allow file-read* {_under(readable)})",
        '(allow file-write* (regex #"^/dev/(null|zero|tty|dtracehelper|ptmx|ttys[0-9]+)$")'
        ' (regex #"^/dev/fd/"))',
        '(allow file-ioctl (regex #"^/dev/(tty|ptmx|ttys[0-9]+|null)"))',
        f"(allow file-write* {_under(writable)})",
        f"(deny file-write-unlink {_under(project)})",
        f"(allow file-write-unlink {_under(spec.scratch)})",
    ]
    if spec.delete_in:
        rules.append(f"(allow file-write* file-write-unlink {_under(spec.delete_in)})")
    if spec.protected_names:
        rules.append(f"(deny file-write* {_named(spec.protected_names, spec.project)})")
    # `delete: ["."]` is about the project's files. `.git` has to be named itself.
    protected = re.compile("|".join(_name_pattern(n) for n in spec.protected_names) or "(?!)")
    explicit = [d for d in spec.delete_in if any(map(protected.fullmatch, d.split("/")))]
    if explicit:
        rules.append(f"(allow file-write* file-write-unlink {_under(explicit)})")
        # `git commit` needs `.git`. Nothing needs to plant a hook in it.
        rules += [
            f"(deny file-write* (literal {_text(d)}) (subpath {_text(os.path.join(d, 'hooks'))})"
            f" (literal {_text(os.path.join(d, 'config'))}))"
            for d in explicit
            if os.path.basename(d) == ".git"
        ]
    if spec.hidden_names:
        rules.append(f"(deny file-read* file-write* {_named(spec.hidden_names, spec.project)})")
    if spec.shown_names:
        rules.append(f"(allow file-read* {_named(spec.shown_names, spec.project)})")
        rules.append(f"(allow file-write-data {_named(spec.shown_names, spec.project)})")
    if spec.hidden:
        rules.append(f"(deny file-read* file-write* {_under(spec.hidden)})")
    if spec.revealed:
        rules.append(f"(allow file-read* {_under(spec.revealed)})")
    # The scratch folder is the command's own, whatever it names things there.
    rules.append(f"(allow file-read* file-write* {_under(spec.scratch)})")
    never = " ".join(f"(literal {_text(p)})" for p in _NEVER_RUN)
    rules.append(f"(deny process-exec {never})")
    rules += _network(spec, proxy_port)
    return "\n".join(rules)


def _network(spec: Spec, proxy_port: int) -> list[str]:
    found = [
        f'(allow network-outbound (remote ip "localhost:{proxy_port}"))',
        # Sockets between a command's own programs, as files in its own folder.
        f"(allow network* {_under(spec.scratch)})",
    ]
    if spec.loopback:
        found += [
            '(allow network-bind (local ip "localhost:*"))',
            '(allow network-inbound (local ip "localhost:*"))',
            '(allow network-outbound (remote ip "localhost:*"))',
            *(f'(deny network-outbound (remote ip "localhost:{port}"))' for port in own_ports()),
        ]
    return found


def argv(spec: Spec, proxy_port: int, command: list[str]) -> list[str]:
    return [_SANDBOX_EXEC, "-p", profile(spec, proxy_port), *command]
