# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Nexus sends WSJT-X's kind of reports under its own name. Only WSJT-X itself may be followed."""
import struct

import fake
import station
import wsjtx


def main():
    rig = station.Station(None, lambda: None)
    beat = struct.pack(">I", 3) + wsjtx.pack_text("3.3.0") + wsjtx.pack_text("")

    def hear(name, kind, port):
        rig.on_datagram(wsjtx.build(2, kind, name, beat), ("127.0.0.1", port))

    hear("Nexus", wsjtx.HEARTBEAT, 5001)
    assert rig.addr is None and not rig.client_id
    for name in ("WSJT-X", "WSJT-X - IC-7300"):
        hear(name, wsjtx.HEARTBEAT, 5002)
        hear("Nexus", wsjtx.HEARTBEAT, 5001)
        hear("Nexus", wsjtx.CLOSE, 5001)
        assert rig.client_id == name and rig.addr == ("127.0.0.1", 5002)
        hear(name, wsjtx.CLOSE, 5002)
        assert rig.addr is None


main()
print("OTHER PROGRAM OK")
