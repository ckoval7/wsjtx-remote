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

    def __init__(self, call, mode):
        self.call = call
        self.period = wsjtx.period_seconds(mode)
        self.lines = collections.deque(maxlen=3)
        self.heard_at = self.to_me_at = self.started = time.time()
        self.heard = False
        self.snr = None
        self.slot = None  # the start time of the period it was last heard in
        self.working = ""  # who it was working in that period, if it wasn't also free
        self.free_until = 0.0
        self.parity = self.called_parity = None  # whether it sends in even or odd periods
        self.calling = False  # WSJT-X was calling it when last looked at
        self.off_since = 0.0
        self.problem = ""

    def on_decode(self, decode, to, to_me):
        """Take in something the station sent. Return whether it can be called now."""
        now = time.time()
        message = decode["message"]
        self.lines.append({"sent": False, "text": message, "at": now})
        self.heard, self.heard_at, self.snr = True, now, decode["snr"]
        if decode["time_ms"] != self.slot:
            self.slot, self.working, self.free_until = decode["time_ms"], "", 0.0
        self.parity = round(decode["time_ms"] / 1000 / self.period) % 2
        if to_me:
            self.to_me_at = now
        # A 73 to us needs no answer. WSJT-X refuses to reply to one.
        free = not message.endswith(" 73") if to_me else to == "CQ" or message.endswith(SIGN_OFFS)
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
            return f"it is working {self.working}"
        return ""

    def snapshot(self):
        return {"call": self.call, "calling": self.calling, "working": self.working, "snr": self.snr,
                "heard_at": self.heard_at if self.heard else 0, "lines": list(self.lines),
                "problem": self.problem}
