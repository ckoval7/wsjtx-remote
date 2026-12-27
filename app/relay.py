# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Lets GridTracker, or a similar program, use WSJT-X at the same time as this one.

WSJT-X sends its reports to one address, normally 127.0.0.1. This program listens on exactly
that address, so Windows gives it every report. GridTracker listens on the same port on all of
the PC's addresses and would hear nothing. So each report is passed on to 127.0.0.2, another
address of this same PC that only a program listening on all of them hears. GridTracker answers
whoever a report came from, so its replies come back here and are passed on to WSJT-X.

Neither program needs a setting changed, and GridTracker still works when this one is closed.
"""
import logging
import socket
import struct
import time

import wsjtx

OTHERS = "127.0.0.2"
SILENT = 20  # seconds; WSJT-X sends a heartbeat every 15
log = logging.getLogger("relay")


class Relay:
    def __init__(self, port):
        self.others = (OTHERS, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))  # reachable from this PC only
        self.wsjtx = {}  # WSJT-X's name for itself -> its address. Several copies may be running.
        self.heard = {}  # the same names -> when it last sent something
        self.echoing = False

    def pass_on(self, data, addr):
        """Give the other program something WSJT-X sent. Returns whether WSJT-X did send it.

        The other program may be set to forward all it hears to this port. Passing that on would
        send it round for ever, and taking its address for WSJT-X's would misdirect Stop Tx.
        """
        header = self.header_of(data)
        if not header:
            return False
        _, _, kind, name = header
        now = time.monotonic()
        if self.wsjtx.get(name, addr) != addr and now - self.heard[name] < SILENT:
            if not self.echoing:
                log.warning("Another program is sending WSJT-X's reports back here. Ignoring them")
            self.echoing = True
            return False
        self.wsjtx[name], self.heard[name] = addr, now
        if kind == wsjtx.CLOSE:
            del self.wsjtx[name]  # it may come back at another address
        self.send(data, self.others)
        return True

    def pass_back(self, data, _addr):
        """Give WSJT-X the other program's reply."""
        header = self.header_of(data)
        addr = header and self.wsjtx.get(header[3])
        if addr:
            self.send(data, addr)

    def send(self, data, addr):
        try:
            self.sock.sendto(data, addr)
        except OSError:
            pass  # nobody is there, or this program is closing

    @staticmethod
    def header_of(data):
        try:
            return wsjtx.read_header(data)
        except struct.error:
            return None

    def close(self):
        self.sock.close()
