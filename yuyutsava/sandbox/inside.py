"""Runs inside a Linux sandbox, just before the command. Standard library only.

Started as a file with ``python -I``, by whatever Python the sandbox has, so it
imports nothing of this package. Two jobs:

- **No deleting outside the allowed folders.** A mount can make a folder read-only
  or not, nothing in between. Landlock, part of Linux since 5.13, can take away
  just removing and renaming, for this process and everything it starts.
- **The way to the web gate.** The sandbox has no network, not even to this
  computer. Connections to a port in here are carried, several over one pipe, to
  the proxy outside (:mod:`yuyutsava.sandbox.relay`).

Usage: ``inside.py '{"delete": [folders], "relay": fd, "wait": port, "port": n}' cmd …``,
each part optional. Without a command it is only the relay, on its input and output.
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import struct
import sys
import threading
import time

# Landlock, from <linux/landlock.h>. The numbers are the same on every machine.
_CREATE, _ADD_RULE, _RESTRICT = 444, 445, 446
_REMOVE_DIR, _REMOVE_FILE, _REFER = 1 << 4, 1 << 5, 1 << 13
_PR_SET_NO_NEW_PRIVS = 38

FRAME = struct.Struct("!cII")
OPEN, DATA, END = b"O", b"D", b"E"


def landlock_version() -> int:
    """The kernel's Landlock version; 0 or less when it has none."""
    try:
        return ctypes.CDLL(None, use_errno=True).syscall(_CREATE, None, 0, 1)
    except (AttributeError, OSError):
        return 0


def only_delete_in(folders: list[str]) -> None:
    """Take away removing and renaming everywhere but in *folders*, for good."""
    libc = ctypes.CDLL(None, use_errno=True)
    handled = _REMOVE_DIR | _REMOVE_FILE | (_REFER if landlock_version() >= 2 else 0)
    asked = ctypes.create_string_buffer(struct.pack("Q", handled))
    ruleset = libc.syscall(_CREATE, asked, 8, 0)
    if ruleset < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    for folder in folders:
        if not os.path.exists(folder):
            continue
        fd = os.open(folder, os.O_PATH | os.O_CLOEXEC)  # type: ignore[attr-defined]
        rule = ctypes.create_string_buffer(struct.pack("=Qi", handled, fd))
        if libc.syscall(_ADD_RULE, ruleset, 1, rule, 0):
            raise OSError(ctypes.get_errno(), f"landlock_add_rule {folder}")
        os.close(fd)
    libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
    if libc.syscall(_RESTRICT, ruleset, 0):
        raise OSError(ctypes.get_errno(), "landlock_restrict_self")


class Relay:
    """Listens on a port in here; carries each connection over the pipe as frames."""

    def __init__(self, read_fd: int, write_fd: int) -> None:
        self._in = os.fdopen(read_fd, "rb", buffering=0)
        self._out = os.fdopen(write_fd, "wb", buffering=0)
        self._lock = threading.Lock()
        self._clients: dict[int, socket.socket] = {}

    def _send(self, kind: bytes, number: int, data: bytes = b"") -> None:
        with self._lock:
            view = memoryview(FRAME.pack(kind, number, len(data)) + data)
            while view:
                view = view[self._out.write(view) :]

    def _read(self, size: int) -> bytes:
        found = b""
        while len(found) < size:
            chunk = self._in.read(size - len(found))
            if not chunk:
                os._exit(0)
            found += chunk
        return found

    def _from_client(self, number: int, client: socket.socket) -> None:
        try:
            while data := client.recv(65536):
                self._send(DATA, number, data)
        except OSError:
            pass
        self._send(END, number)

    def _to_clients(self) -> None:
        while True:
            kind, number, size = FRAME.unpack(self._read(FRAME.size))
            data = self._read(size)
            client = self._clients.get(number)
            if client is None:
                continue
            try:
                if kind == DATA:
                    client.sendall(data)
                else:
                    del self._clients[number]
                    client.close()
            except OSError:
                self._clients.pop(number, None)

    def serve(self, server: socket.socket) -> None:
        threading.Thread(target=self._to_clients, daemon=True).start()
        number = 0
        while True:
            client, _ = server.accept()
            number += 1
            self._clients[number] = client
            self._send(OPEN, number)
            threading.Thread(target=self._from_client, args=(number, client), daemon=True).start()


def listen(port: int) -> socket.socket:
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(64)
    return server


def wait_for(port: int, seconds: float = 10.0) -> None:
    """Until something listens on *port*: the relay beside this command."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.05)


def main() -> None:
    asked, command = json.loads(sys.argv[1]), sys.argv[2:]
    if asked.get("relay") is not None:
        server = listen(asked["port"])
        if os.fork() == 0:
            # Its own output would hold the command's open.
            null = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(null, fd)
            Relay(asked["relay"], os.dup(asked["relay"])).serve(server)
        server.close()
        os.close(asked["relay"])
    if asked.get("wait"):
        wait_for(asked["wait"])
    if asked.get("delete") is not None:
        only_delete_in(asked["delete"])
    if command:
        os.execvp(command[0], command)
    # Docker: this runs beside the command, with the pipe as its input and output.
    Relay(0, 1).serve(listen(asked["port"]))


if __name__ == "__main__":
    main()
