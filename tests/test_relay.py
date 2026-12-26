# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""GridTracker listens on the same port as the helper. Both have to hear WSJT-X and reach it."""

import asyncio
import pathlib
import socket
import struct
import sys
import tempfile

import fake
import helper
import wsjtx
from aiohttp import web


def gridtracker(port):
    """Listen as GridTracker does: on every address, sharing the port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(2)
    return sock


def helpers_socket(port):
    """What helper.run opens. Windows lets it share a port with GridTracker; Linux has to be asked."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if sys.platform != "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    return sock


def heard(sock):
    data, addr = sock.recvfrom(65535)
    return wsjtx.read_header(data)[2], addr


async def check(first):
    """Whichever program starts first, GridTracker works before, during and after the helper runs."""
    port = fake.free_port()
    tracker = gridtracker(port) if first == "gridtracker" else None
    if tracker:
        rig = fake.Fake(port)
        rig.status()
        kind, addr = heard(tracker)
        assert kind == wsjtx.STATUS and addr == rig.sock.getsockname()

    sock = helpers_socket(port)
    tracker = tracker or gridtracker(port)
    rig = fake.Fake(port)
    app = helper.make_app(sock, lambda: rig, pathlib.Path(tempfile.mkdtemp()) / "phones.json")
    runner = web.AppRunner(app)
    await runner.setup()
    station = app[helper.STATION]
    rig.status()
    kind, addr = await asyncio.to_thread(heard, tracker)
    assert kind == wsjtx.STATUS and addr != rig.sock.getsockname()
    await asyncio.sleep(0.1)
    assert station.status["my_call"] == "K3CPK"

    rig.en = True
    tracker.sendto(wsjtx.build(2, wsjtx.HALT_TX, "WSJT-X", struct.pack(">?", False)), addr)
    await asyncio.sleep(0.3)
    assert rig.got == [wsjtx.HALT_TX] and not rig.en
    tracker.sendto(b"not a WSJT-X message", addr)
    tracker.sendto(wsjtx.build(2, wsjtx.HALT_TX, "Some other copy", b"\0"), addr)
    await asyncio.sleep(0.3)
    assert rig.got == [wsjtx.HALT_TX]
    assert heard(tracker)[0] == wsjtx.STATUS  # what the halt changed

    tracker.close()  # the helper carries on without GridTracker
    rig.freq = 14074000
    rig.status()
    rig.status()
    await asyncio.sleep(0.3)
    assert station.status["freq"] == 14074000
    tracker = gridtracker(port)
    await runner.cleanup()
    rig.status()  # on Linux, a read that was already waiting keeps the closed socket for one more
    await asyncio.sleep(0.1)
    rig.status()  # with the helper gone, GridTracker hears WSJT-X itself again
    assert await asyncio.to_thread(heard, tracker) == (wsjtx.STATUS, rig.sock.getsockname())
    tracker.close()


for first in ("gridtracker", "helper"):
    asyncio.run(check(first))
print("RELAY OK")
