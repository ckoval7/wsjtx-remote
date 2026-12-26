"""Lets GridTracker, or a similar program, use WSJT-X at the same time as this one.

WSJT-X sends its reports to one address, normally 127.0.0.1. This program listens on exactly
that address, so Windows gives it every report. GridTracker listens on the same port on all of
the PC's addresses and would hear nothing. So each report is passed on to 127.0.0.2, another
address of this same PC that only a program listening on all of them hears. GridTracker answers
whoever a report came from, so its replies come back here and are passed on to WSJT-X.

Neither program needs a setting changed, and GridTracker still works when this one is closed.
"""
import socket
import struct

import wsjtx

OTHERS = "127.0.0.2"


class Relay:
    def __init__(self, port):
        self.others = (OTHERS, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))  # reachable from this PC only
        self.wsjtx = {}  # WSJT-X's name for itself -> its address. Several copies may be running.

    def pass_on(self, data, addr):
        """Give the other program something WSJT-X sent."""
        name = self.name_in(data)
        if name is None:
            return
        self.wsjtx[name] = addr
        self.send(data, self.others)

    def pass_back(self, data, _addr):
        """Give WSJT-X the other program's reply."""
        addr = self.wsjtx.get(self.name_in(data))
        if addr:
            self.send(data, addr)

    def send(self, data, addr):
        try:
            self.sock.sendto(data, addr)
        except OSError:
            pass  # nobody is there, or this program is closing

    @staticmethod
    def name_in(data):
        try:
            header = wsjtx.read_header(data)
        except struct.error:
            return None
        return header[3] if header else None

    def close(self):
        self.sock.close()
