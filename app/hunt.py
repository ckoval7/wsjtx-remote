# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Following one hard-to-get station, to call it whenever it is free."""
import collections
import time

import wsjtx

SIGN_OFFS = (" 73", " RR73", " RRR")


class Hunt:
    """What the chosen station has been doing. Station decides when to call it."""

    SETTLES = 0.6  # seconds for the rest of a period's decodes, as some stations send several at once
    ANSWERS = 1.5  # seconds for the rest of a period's decodes, when we are calling someone else
    YIELDS = 2  # seconds in which WSJT-X may stop calling it, after a decode

    MOVED = 25  # Hz, half the width of an FT8 signal

    def __init__(self, call, mode):
        self.call = call
        self.period = wsjtx.period_seconds(mode)
        self.lines = collections.deque(maxlen=3)
        self.heard_at = self.to_me_at = self.started = time.time()
        self.heard = False
        self.snr = None
        self.slot = None  # the start time of the period it was last heard in
        self.working = ""  # who it was working in that period, if it wasn't also free
        self.trying = ""  # who it is calling, if that station hasn't answered it
        self.tries = 0  # how many periods in a row it has called without an answer
        self.free_until = 0.0
        self.parity = self.called_parity = None  # whether it sends in even or odd periods
        self.offsets = []  # the audio frequencies it used in that period; some stations use several
        self.called_offset = None  # where it was when WSJT-X was last told to call it
        self.sent_elsewhere = False  # its last message was to someone else
        self.calling = False  # WSJT-X was calling it when last looked at
        self.off_since = 0.0
        self.problem = ""

    def on_decode(self, decode, to, to_me, tries):
        """Take in something the station sent. Return whether it can be called now.

        tries counts its calls in a row, this one included, that nobody has answered."""
        now = time.time()
        message = decode["message"]
        self.lines.append({"sent": False, "text": message, "at": now})
        self.heard, self.heard_at, self.snr = True, now, decode["snr"]
        if decode["time_ms"] != self.slot:
            self.slot, self.working, self.free_until = decode["time_ms"], "", 0.0
            self.offsets = []
        self.offsets.append(decode["offset"])
        self.sent_elsewhere = not to_me and to != "CQ"
        self.parity = round(decode["time_ms"] / 1000 / self.period) % 2
        if to_me:
            self.to_me_at = now
        self.trying, self.tries = to if tries and not to_me else "", tries
        # A 73 to us needs no answer. WSJT-X refuses to reply to one.
        free = not message.endswith(" 73") if to_me else to == "CQ" or message.endswith(SIGN_OFFS)
        # Its first call may well be answered. After that, it is as good as free.
        free = free or tries >= 2
        if free:
            self.free()
        elif not to_me and not self.free_until:
            self.working = to
        return free

    def free(self):
        """It can be called until well into the period after its own."""
        self.free_until, self.working = time.time() + 0.6 * self.period, ""

    def on_sent(self, message):
        self.lines.append({"sent": True, "text": message, "at": time.time()})

    def leave_it(self):
        """WSJT-X is calling it already, so there is nothing to do.

        WSJT-X can stop by itself when the station sends to someone else near our Tx frequency.
        That comes just after the decode, so stay ready for it that long."""
        soon = self.heard_at + self.YIELDS if self.sent_elsewhere else 0.0
        self.free_until = min(self.free_until, soon)

    def has_moved(self):
        """Has it gone to another audio frequency since we began calling it?"""
        return bool(self.offsets) and self.called_offset is not None and all(
            abs(offset - self.called_offset) > self.MOVED for offset in self.offsets)

    def called(self):
        self.called_parity, self.called_offset = self.parity, self.offsets[-1]

    def is_free(self):
        return time.time() < self.free_until

    def why_hold(self, answered):
        """Say why calling it now is no use, or "" to keep going."""
        now = time.time()
        if now - self.heard_at > 8 * self.period:
            return "it hasn't been heard for a while"
        # Once it has answered us, only give up if it has clearly moved on.
        if self.working and now - self.heard_at > self.SETTLES and (
                not answered or now - self.to_me_at > 5 * self.period):
            return f"it is {'calling' if self.trying else 'working'} {self.working}"
        return ""

    def snapshot(self):
        return {"call": self.call, "calling": self.calling, "working": self.working,
                "trying": self.trying, "tries": self.tries, "snr": self.snr,
                "heard_at": self.heard_at if self.heard else 0, "lines": list(self.lines),
                "problem": self.problem}
