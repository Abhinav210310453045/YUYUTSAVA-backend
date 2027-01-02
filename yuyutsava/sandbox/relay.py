"""The outside end of the pipe into a sandbox without a network.

:mod:`yuyutsava.sandbox.inside` is the other end. Each connection a program opens
in there becomes one to the :class:`~yuyutsava.sandbox.proxy.WebGate` here, which
decides about it like any other.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from yuyutsava.sandbox.inside import DATA, END, FRAME, OPEN

logger = logging.getLogger("yuyutsava.sandbox.relay")


async def carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, gate_port: int) -> None:
    """Pass frames between the pipe and the gate until the pipe closes."""
    clients: dict[int, asyncio.StreamWriter] = {}
    tasks: set[asyncio.Task[None]] = set()
    sending = asyncio.Lock()

    async def _send(kind: bytes, number: int, data: bytes = b"") -> None:
        async with sending:
            writer.write(FRAME.pack(kind, number, len(data)) + data)
            await writer.drain()

    async def _back(number: int, answers: asyncio.StreamReader) -> None:
        with contextlib.suppress(OSError):
            while data := await answers.read(65536):
                await _send(DATA, number, data)
            await _send(END, number)

    try:
        while True:
            kind, number, size = FRAME.unpack(await reader.readexactly(FRAME.size))
            data = await reader.readexactly(size)
            if kind == OPEN:
                answers, client = await asyncio.open_connection("127.0.0.1", gate_port)
                clients[number] = client
                task = asyncio.create_task(_back(number, answers))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            elif (client := clients.get(number)) is not None:
                with contextlib.suppress(OSError):
                    if kind == DATA:
                        client.write(data)
                        await client.drain()
                    elif client.can_write_eof():
                        client.write_eof()
    except (asyncio.IncompleteReadError, OSError):
        logger.debug("relay: the sandbox is gone")
    finally:
        for task in tasks:
            task.cancel()
        for client in clients.values():
            client.close()
