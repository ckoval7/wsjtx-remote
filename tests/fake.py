# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Fake WSJT-X + fake Screen, for tests."""

import socket
import struct
import threading
import time
import sys

import pathlib
import tempfile

APP = str(pathlib.Path(__file__).resolve().parents[1] / "app")
OUT = tempfile.mkdtemp()  # for screenshots
sys.path.insert(0, APP)
import wsjtx as W
from screen import ScreenError

t = W.pack_text


class Fake:
    def __init__(s, port):
        s.to = ("127.0.0.1", port)
        s.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sock.bind(("127.0.0.1", 0))
        s.off = {"tx": 1500, "rx": 1500}
        s.hold = False
        s.freq = 7074000
        s.mode = "FT8"
        s.dx = ""
        s.en = s.tx = False
        s.msg = ""
        s.got = []
        s.slow = 0
        s.logwin = False
        s.accepted = 0
        s.mute = False
        s.watchdog = False
        s.now = None  # set it to keep the periods still, so a test can't straddle two
        s.prog = 0
        s.tx5 = s.tx5_base = ""
        s.locked = False  # Tx 5 can't be read on the screen
        s.next = ""
        s.logdx = ""
        s.cancelled = 0
        s.stubborn = False
        s.cqsel = 0
        s.stubborn = False
        s.cqsel = 0
        threading.Thread(target=s.rx, daemon=True).start()

    def raw(s, k, b):
        s.sock.sendto(W.build(2, k, "WSJT-X", b), s.to)

    def status(s):
        s.raw(
            1,
            struct.pack(">Q", s.freq)
            + t(s.mode)
            + t(s.dx)
            + t("-10")
            + t(s.mode)
            + struct.pack(">???II", s.en, s.tx, False, s.off["rx"], s.off["tx"])
            + t("K3CPK")
            + t("FM19")
            + t("")
            + struct.pack(">?", s.watchdog)
            + t("")
            + b"\0\0"
            + struct.pack(">II", 50, 15)
            + t("Default")
            + t(s.msg),
        )

    def dec(s, m, snr=-5, ago=15, at=900):
        period = W.period_seconds(s.mode)
        # Like WSJT-X, in whole seconds.
        ms = int(((s.now or time.time()) // period * period - ago) % 86400) * 1000
        s.raw(2, b"\1" + struct.pack(">IidI", ms, snr, 0.3, at) + t("~") + t(m) + b"\0\0")

    def rx(s):
        while True:
            d, _ = s.sock.recvfrom(9999)
            r, _, k, _ = W.read_header(d)
            s.got.append(k)
            if s.mute:
                continue
            if k == 4 and s.stubborn:
                continue
            if k == 4:
                r.take("I"), r.take("i"), r.take("d")
                at = r.take("I")
                r.text()
                m = r.text()
                to, c = W.parse_message(m)
                s.reply(to, c, m)
                s.dx = c
                s.off["rx"] = at
                if to != "K3CPK" and not s.hold:
                    s.off["tx"] = at
                s.write_73()
                s.status()
                if to == "CQ":
                    s.en = True
                    s.status()
            if k == 9:
                s.tx5 = r.text()
                assert not r.take("?"), "asked WSJT-X to send the text"
            if k == 8:
                s.en = s.tx = False
                s.status()

    def reply(s, to, c, m):
        # As DecodedMessageReaction.cpp does over UDP with Hold Tx Freq off: 0 is Calling.
        e = m.split()[-1]
        if to != "K3CPK":
            s.next, s.prog = "Tx1", 1
        elif s.dx and s.dx != c and s.prog:
            s.next, s.prog = "Tx2", 2
        elif e[:2] in ("R-", "R+"):
            s.next, s.prog = "RR73", 4
        elif e[0] in "+-":
            s.next, s.prog = "Tx3", 3
        else:
            s.next, s.prog = "Tx2", 2

    def write_73(s):
        # As genStdMsgs in mainwindow.cpp: only a new base callsign changes Tx 5.
        base = W.base_call(s.dx)
        if base != s.tx5_base:
            s.tx5, s.tx5_base = W.last_73("K3CPK", s.dx), base

    def answered_by(s, call):
        # WSJT-X itself takes a reply from another station with the same base callsign.
        s.dx = call
        s.write_73()
        s.status()

    # Screen side
    def read_tx5(s):
        if s.locked:
            raise ScreenError("Can't find it")
        return s.tx5

    def set_offset(s, w, h):
        s.off[w] = h
        s.status()

    def holding_tx(s):
        return s.hold

    def hold_tx(s, on):
        s.hold = on

    def press_enable_tx(s):
        time.sleep(s.slow)
        s.en = not s.en
        s.status()

    def select_cq(s):
        time.sleep(s.slow)
        s.msg = "CQ K3CPK FM19"
        s.stubborn = False
        s.cqsel += 1
        s.prog = 0

    def press_band(s, b):
        s.freq = {"20m": 14074000, "40m": 7074000}[b]
        s.status()

    def close_log_window(s, done):
        if s.logwin and s.logdx and s.logdx in done:
            s.logwin = False
            s.cancelled += 1
            return "Cancel"
        if s.logwin:
            s.logwin = False
            s.accepted += 1
            s.raw(
                12,
                t(
                    "<adif_ver:5>3.1.8 <EOH> <call:6>KF8CNK <mode:3>FT8 <band:3>40m <rst_sent:3>-09 <rst_rcvd:3>+02 <time_off:6>022945 <EOR>"
                ),
            )
            return "OK"
        return ""


def sock(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))
    return s


def free_port():
    with sock(0) as s:
        return s.getsockname()[1]
