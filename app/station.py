# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""What WSJT-X is doing, and the actions the phone can ask for."""
import asyncio
import collections
import logging
import re
import struct
import time
from concurrent.futures import ThreadPoolExecutor

import hunt
import places
import settings
import spectrum
import worked
import wsjtx
from screen import ScreenError

log = logging.getLogger("station")
SHOW = {"show": True}  # marks a log line for the helper's window as well as its log file

REPORT = re.compile(r" (R?)[+-]\d\d$")  # "R" means they have our report and now need RR73


class Refused(Exception):
    """An action that could not be done. The text is shown on the phone."""


class Station:
    LIST_SETTLES = 0.4  # seconds without a decode before the list is redrawn
    SNR_WOBBLE = 5  # dB a listed station may change before it is re-sorted
    CARD_STAYS = 60  # seconds a finished contact stays on show
    REPEAT_WITHIN = 900  # seconds after logging in which a repeated R-report is the same contact
    CALLER_STAYS = 4.7  # periods a station that called us stays listed
    LOG_GRACE = 6  # seconds to let the log finish before calling the next station
    SCREEN_LIMIT = 15  # seconds to wait for a button press; the first one searches WSJT-X's window
    ABANDONED_AFTER = 22  # seconds without a phone before its transmission is stopped
    HUNT_STAYS = 600  # seconds without a phone before a hunt ends; it never calls meanwhile
    TX_GAP = 3  # seconds WSJT-X can report Tx off in a contact, as it does just before its last 73
    PC_STOP = 1.5  # seconds Tx stays off, for no reason we know, before it counts as stopped on the PC

    def __init__(self, sock, make_screen):
        self.sock = sock
        self.make_screen = make_screen
        self.screen = None
        # UI Automation objects belong to the thread that made them, so use just one.
        self.screen_thread = ThreadPoolExecutor(max_workers=1)
        self.action_lock = asyncio.Lock()
        self.addr, self.client_id, self.schema, self.last_seen = None, "", 2, 0.0
        self.ignored = set()  # names of other programs that have been mentioned in the log
        self.status = {}
        self.heard = {}  # callsign -> latest decode that is a CQ or calls us
        self.latest = {}  # callsign -> (decode, who it was sent to, when, unanswered calls)
        self.listed = []  # the callers on show; only changes once a burst of decodes ends
        self.list_due = 0.0  # 0 when no redraw is waiting
        self.listed_cycle = 0
        self.decoded_at = 0.0
        self.qso = collections.deque(maxlen=12)
        self.stage = ""  # "", "calling", "answered" or "logged"
        self.qso_at = 0.0
        self.next_call = ""  # the station to answer once this contact ends
        self.hunt = None  # the hard-to-get station we are after, if any
        self.calling_cq = False  # WSJT-X can still name the last station while it calls CQ
        self.idle_since = 0.0
        self.tx5_call = ""  # the station that the 73 in WSJT-X's Tx 5 box is for, as far as we know
        self.alert = None
        self.alerted = {}  # callsign -> when it last raised an alert
        self.logged = collections.deque(maxlen=20)
        self.resent = {}  # callsign -> when RR73 was sent again, so it isn't logged twice
        self.notice = ""
        self.phone_started_tx = False
        self.halts = 0
        self.phones = 0
        self.phone_last_seen = 0.0
        self.changed = asyncio.Event()
        self.worked_before = worked.WorkedBefore()
        self.places = places.Places()
        self.grids = {}  # callsign -> the grid square it last sent
        self.signals = {}  # audio frequency -> when a signal was last decoded there
        self.waterfall = spectrum.Waterfall()
        self.sound_problem = ""
        self.hold_checked = 0.0
        self.hold_tx = None  # WSJT-X's Hold Tx Freq, or None when not known
        self.auto_clear = False  # move to a clear Tx spot before calling anyone

    # --- What WSJT-X tells us ---

    def on_datagram(self, data, addr):
        try:
            header = wsjtx.read_header(data)
            if header:
                self.on_message(*header, addr)
        except struct.error:
            log.warning("Ignored a malformed datagram")

    def on_message(self, r, schema, kind, client_id, addr):
        if self.addr is None:
            if kind not in (wsjtx.HEARTBEAT, wsjtx.STATUS):
                return
            if not settings.is_wsjtx(client_id):
                # Programs such as Nexus send the same reports under their own name.
                if client_id not in self.ignored and len(self.ignored) < 20:
                    self.ignored.add(client_id)
                    log.info("Ignoring %r, which is not WSJT-X", client_id, extra=SHOW)
                return
            self.client_id = client_id
            log.info("Connected to %s", client_id, extra=SHOW)
        if client_id != self.client_id:
            return  # another program, or a second WSJT-X
        self.addr, self.schema, self.last_seen = addr, schema, time.time()
        if kind == wsjtx.STATUS:
            self.on_status(wsjtx.read_status(r))
        elif kind == wsjtx.DECODE:
            self.on_decode(wsjtx.read_decode(r))
        elif kind == wsjtx.CLEAR:
            self.clear_heard()
        elif kind == wsjtx.LOGGED_ADIF:
            self.on_logged(wsjtx.read_adif(r.text()))
        elif kind == wsjtx.CLOSE:
            log.info("WSJT-X was closed", extra=SHOW)
            self.disconnect()
        self.changed.set()

    def disconnect(self):
        self.addr, self.status, self.phone_started_tx = None, {}, False
        self.stage, self.next_call = "", ""
        self.end_hunt("WSJT-X is gone")
        self.clear_heard()
        self.changed.set()

    def clear_heard(self):
        self.heard.clear()
        self.latest.clear()
        self.listed = []
        self.signals.clear()
        self.waterfall.clear()

    def on_status(self, status):
        old, self.status = self.status, status
        now = time.time()
        if status["freq"] != old.get("freq") or status["mode"] != old.get("mode"):
            self.clear_heard()
            if old:
                self.end_hunt("the band or mode changed")
        if status["dx_call"] != old.get("dx_call"):
            self.start_qso(status["dx_call"])
            if wsjtx.base_call(status["dx_call"]) != wsjtx.base_call(self.tx5_call):
                self.tx5_call = status["dx_call"] or self.tx5_call
        message = status["tx_message"]
        started = status["transmitting"] and not old.get("transmitting")
        if status["transmitting"] and message and (started or message != old.get("tx_message")):
            self.calling_cq = message.startswith("CQ ")
            if self.calling_cq:
                self.start_qso("")
            self.qso.append({"sent": True, "text": message, "at": now})
            self.qso_at = now
            log.info("Sending '%s'", message)
            if self.hunt and status["dx_call"] == self.hunt.call and not self.calling_cq:
                self.hunt.on_sent(message)
                if message.endswith(hunt.SIGN_OFFS):
                    self.hunt = None  # got it; the contact card shows the rest
                    self.heard.pop(status["dx_call"], None)
            if status["dx_call"] in self.resent and message.endswith((" RR73", " RRR")):
                self.stage = "logged"  # it already is, so this ends the contact
            elif self.stage in ("", "calling") and message.endswith(hunt.SIGN_OFFS):
                self.on_late_73(status["dx_call"])
        if (self.stage == "logged" and status["tx_enabled"] and not old.get("tx_enabled")
                and not self.signed_off(status["dx_call"])):
            # Tx came back on after a contact, so something new is starting. But a station that
            # repeats its RR73 has missed our 73, and only gets that again.
            self.start_qso("")
            self.next_call = ""
        if status["tx_enabled"] and self.stage == "":
            self.stage = "calling"
        if self.busy():
            self.idle_since = 0.0
        else:
            self.idle_since = self.idle_since or now
            if not self.action_lock.locked():
                self.phone_started_tx = False

    def busy(self):
        return bool(self.status) and (self.status["tx_enabled"] or self.status["transmitting"])

    def on_hunted(self):
        """Is WSJT-X calling or working the station we are after?"""
        return self.busy() and self.status["dx_call"] == self.hunt.call and not self.calling_cq

    def start_qso(self, call):
        """Clear the contact on show. WSJT-X may name the station after we heard it reply."""
        self.qso.clear()
        self.notice, self.stage = "", ""
        heard = self.heard.get(call)
        recent = 1.3 * wsjtx.period_seconds(self.status.get("mode"))
        if heard and heard["to_me"] and time.time() - heard["at"] < recent:
            self.on_reply(call, heard["message"])

    def signed_off(self, call):
        """Return the RR73 or RRR a station has just sent us, or "" if that wasn't its last message."""
        decode, to, at, _ = self.latest.get(call, (None, "", 0, 0))
        recent = time.time() - at < 2.5 * wsjtx.period_seconds(self.status.get("mode"))
        ours = decode and recent and to == self.status["my_call"]
        return decode["message"] if ours and decode["message"].endswith((" RR73", " RRR")) else ""

    def on_late_73(self, call):
        """A 73 ends a contact, so the station has answered us, even if its card was cleared."""
        self.stage = "logged" if self.just_logged(call) else "answered"
        message = self.signed_off(call)
        if message and all(line["sent"] for line in self.qso):
            last = self.qso.pop()
            self.qso.extend(({"sent": False, "text": message, "at": self.latest[call][2]}, last))

    def on_reply(self, call, message):
        self.qso.append({"sent": False, "text": message, "at": time.time()})
        self.qso_at = time.time()
        self.notice = ""
        if self.stage != "logged":
            self.stage = "answered"
            self.raise_alert("answered", call)

    def raise_alert(self, kind, call, text=""):
        """Make the phone buzz. One station raises one alert per contact."""
        now = time.time()
        if kind in ("called", "answered"):
            if now - self.alerted.get(call, 0) < 120:
                return
            self.alerted[call] = now
        elif kind == "logged":
            self.alerted.pop(call, None)
        self.alert = {"id": now, "kind": kind, "call": call, "text": text}

    def missed_rr73(self, call, decode):
        """Is a station we have just logged still sending its R-report?"""
        report = REPORT.search(decode["message"])
        return bool(decode["to_me"] and report and report[1]) and self.just_logged(call)

    def just_logged(self, call):
        """Did we log this station on this band and mode a short while ago?"""
        band, mode = worked.band_of(self.status.get("freq", 0)), self.status.get("mode")
        return any(q["call"] == call and q["band"].upper() == band and q["mode"] == mode
                   and time.time() - q["at"] < self.REPEAT_WITHIN for q in self.logged)

    def count_tries(self, sender, to, decode):
        """How many periods in a row has a station called someone without getting an answer?"""
        if to == "CQ" or len(decode["message"].split()) != 3 or not places.grid_in(decode["message"]):
            return 0  # only a call has two callsigns and a grid
        answer, answered, at, _ = self.latest.get(to, (None, "", 0, 0))
        if (answered == sender and not answer["message"].endswith(hunt.SIGN_OFFS)
                and time.time() - at < 2.5 * wsjtx.period_seconds(self.status.get("mode"))):
            return 0  # it has been answered, and may just not have heard it
        before, _, _, tries = self.latest.get(sender, ({"time_ms": None}, "", 0, 0))
        return max(tries, 1) if before["time_ms"] == decode["time_ms"] else tries + 1

    def on_decode(self, decode):
        if not decode["new"]:
            return
        now = time.time()
        self.decoded_at, self.list_due = now, now + self.LIST_SETTLES
        self.signals[decode["offset"]] = now
        to, sender = wsjtx.parse_message(decode["message"])
        if not sender:
            return
        tries = self.count_tries(sender, to, decode)
        self.latest[sender] = decode, to, now, tries
        grid = places.grid_in(decode["message"])
        if grid:
            self.grids.pop(sender, None)
            self.grids[sender] = grid
            if len(self.grids) > 5000:
                del self.grids[next(iter(self.grids))]  # the one heard longest ago
        my_call, dx_call = self.status.get("my_call"), self.status.get("dx_call")
        to_me = bool(my_call) and to == my_call
        signing_off = decode["message"].endswith(hunt.SIGN_OFFS)
        # RR73 to someone else means that contact is over, so the sender is free to be called.
        finished = not to_me and decode["message"].endswith(" RR73")
        # For the station we are after, any sign-off will do.
        wanted = bool(self.hunt) and sender == self.hunt.call and self.hunt.on_decode(decode, to, to_me, tries)
        if to == "CQ" or finished or wanted or (to_me and not signing_off):
            self.heard[sender] = {**decode, "to_me": to_me, "at": now}
        else:
            self.heard.pop(sender, None)  # busy with someone else now
        if (sender in self.heard and self.missed_rr73(sender, self.heard[sender])
                and not (sender == dx_call and self.busy())):
            if sender == dx_call:
                self.on_reply(sender, decode["message"])
            self.raise_alert("repeat", sender)
        elif sender == dx_call and to_me:
            self.on_reply(sender, decode["message"])
        elif sender == dx_call and (to == "CQ" or finished):
            self.notice = ""
        elif sender == dx_call and self.status["tx_enabled"]:
            self.notice = f"{dx_call} is {'calling' if tries else 'working'} {to}"
        elif to_me and not signing_off:
            self.raise_alert("called", sender)

    def on_logged(self, record):
        call = record.get("call", "?")
        self.logged.appendleft({"call": call, "band": record.get("band", ""),
                                "mode": record.get("submode") or record.get("mode", ""),
                                "sent": record.get("rst_sent", ""), "rcvd": record.get("rst_rcvd", ""),
                                "time": record.get("time_off", "")[:4], "at": time.time()})
        self.heard.pop(call, None)  # it is only waiting for us if it calls again
        if self.hunt and self.hunt.call == call:
            self.hunt = None
        if call == self.status.get("dx_call"):
            self.stage, self.qso_at, self.notice = "logged", time.time(), ""
        self.worked_before.add(record)
        self.raise_alert("logged", call)
        waiting = [d["call"] for d in self.listed if d["to_me"] and d["call"] != call]
        if waiting and not self.next_call:
            self.raise_alert("waiting", waiting[0])
        log.info("QSO logged: %s", call, extra=SHOW)

    def refresh_list(self):
        """Redraw the list once per cycle, when its decodes arrive, and otherwise hold it still."""
        now = time.time()
        period = wsjtx.period_seconds(self.status.get("mode"))
        # With nothing decoded at all, tidy up halfway through a cycle, when nobody is choosing.
        quiet = now - self.decoded_at > period + 2 and abs(now % period - period / 2) < 1
        if now < self.list_due or not (self.list_due or quiet):
            return
        self.list_due = 0.0
        if not self.busy() and now - self.qso_at >= self.CARD_STAYS:
            if self.stage:
                self.stage = ""
                self.changed.set()
        # A station that keeps calling is heard every second period.
        for call in [call for call, d in self.heard.items()
                     if now - d["at"] > (self.CALLER_STAYS if d["to_me"] else 2.5) * period]:
            del self.heard[call]
        self.latest = {call: d for call, d in self.latest.items() if now - d[2] < 5 * period}
        self.signals = {f: at for f, at in self.signals.items() if now - at < 2.5 * period}
        shown = {d["call"]: d for d in self.listed}
        listed = []
        for call, d in self.heard.items():
            # Small changes in SNR don't move a station that is already on show.
            rank = shown[call]["rank"] if call in shown else d["snr"]
            if abs(rank - d["snr"]) > self.SNR_WOBBLE:
                rank = d["snr"]
            listed.append({"call": call, "message": d["message"], "snr": d["snr"], "rank": rank,
                           "worked": self.worked_before(call, self.status.get("freq", 0),
                                                        self.status.get("mode", "")),
                           "missed_rr73": self.missed_rr73(call, d),
                           **self.where(call),
                           "to_me": d["to_me"], "time_ms": d["time_ms"], "at": d["at"]})
        cycle = int((now + period / 3) // period)  # decodes start before a cycle ends
        if cycle == self.listed_cycle:
            # Late decodes go underneath, so the rows already on show stay put.
            place = {call: i for i, call in enumerate(shown)}
            listed.sort(key=lambda d: (place.get(d["call"], len(place)), -d["rank"], d["call"]))
        else:
            listed.sort(key=lambda d: (-d["rank"], d["call"]))
        self.listed_cycle = cycle
        if listed != self.listed:
            self.listed = listed
            self.changed.set()

    def where(self, call):
        """Where a station is. An RR73 has no grid, so use one it sent earlier."""
        grid = self.grids.get(call, "")
        if not grid and call == self.status.get("dx_call"):
            grid = self.status["dx_grid"]
        return self.places.describe(call, grid, self.status.get("my_grid", ""))

    def snapshot(self):
        """Everything the phone shows."""
        s = self.status
        now = time.time()
        stage = self.stage
        hunted = self.hunt.call if self.hunt else ""
        shown_above = s.get("dx_call") if self.busy() or stage == "logged" else ""
        return {
            "type": "state", "now": now, "connected": bool(self.addr and s),
            "status": {k: s[k] for k in ("freq", "mode", "dx_call", "tx_enabled", "transmitting",
                                         "my_call", "tx_message", "tx_offset", "rx_offset")} if s else None,
            "hold_tx": self.hold_tx, "signals": sorted(self.signals),
            "signal_width": spectrum.signal_width(s.get("mode")), "sound_problem": self.sound_problem,
            "log_problem": self.worked_before.problem,
            "period": wsjtx.period_seconds(s.get("mode")),
            # The station in the contact on show has its own card.
            "stations": [d for d in self.listed if d["call"] != hunted and (
                d["call"] != shown_above or (d["missed_rr73"] and not self.busy()))],
            "hunt": {**self.hunt.snapshot(), **self.where(hunted)} if hunted else None,
            "where": self.where(s["dx_call"]) if s and s["dx_call"] else None,
            "stage": stage, "qso": list(self.qso) if stage else [], "notice": self.notice,
            "next": self.next_call, "logged": list(self.logged), "alert": self.alert,
        }

    # --- What the phone asks for ---

    def send(self, kind, body):
        if self.addr is None:
            raise Refused("WSJT-X is not connected to the helper")
        try:
            self.sock.sendto(wsjtx.build(self.schema, kind, self.client_id, body), self.addr)
        except OSError as error:
            raise Refused(f"Could not reach WSJT-X: {error}") from error

    async def wait_for(self, test, seconds):
        deadline = time.monotonic() + seconds
        while not (self.status and test(self.status)):
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def on_screen(self, method, *args):
        """Run a Screen method on its own thread.

        Windows can keep it waiting for a program that has frozen. Give up then, and don't let
        it press anything once it gets through."""
        deadline = time.monotonic() + self.SCREEN_LIMIT

        def work():
            if self.screen is None:
                self.screen = self.make_screen()
            self.screen.deadline = deadline
            return getattr(self.screen, method)(*args)
        try:
            return await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(self.screen_thread, work), self.SCREEN_LIMIT)
        except asyncio.TimeoutError:
            log.warning("Windows took over %d s for %s", self.SCREEN_LIMIT, method)
            raise Refused("Windows on the PC isn't responding, so nothing was pressed") from None
        except ScreenError as error:
            raise Refused(str(error)) from error
        except Exception as error:
            log.exception("Screen action %s failed", method)
            raise Refused(f"Could not press the button in WSJT-X ({type(error).__name__})") from error

    def send_halt(self):
        self.send(wsjtx.HALT_TX, struct.pack(">?", False))

    async def halt(self):
        self.hunt = None  # or it would start calling again by itself
        self.changed.set()
        return await self.stop_tx()

    async def correct_73(self):
        """Put the present station in WSJT-X's last 73.

        WSJT-X writes a new 73 only when the base callsign changes. So after W1AW/7OR, a contact
        with W1AW/5MS would end with a 73 to W1AW/7OR."""
        call, mode = self.status.get("dx_call"), self.status.get("mode")
        if not call or call == self.tx5_call or mode not in ("FT8", "FT4", "FST4"):
            return
        my_call = self.status["my_call"]
        try:
            old = await self.on_screen("read_tx5")
        except Refused as error:
            log.warning("Could not check the last 73: %s", error)
        else:
            to, sender = wsjtx.parse_message(old)
            if old and not (old.endswith(" 73") and wsjtx.base_call(sender) == wsjtx.base_call(my_call)):
                self.tx5_call = call  # the operator's own words, which name no station
                return
        if self.status.get("dx_call") != call:
            return  # it moved on meanwhile, so look again
        self.tx5_call = call
        text = wsjtx.last_73(my_call, call)
        log.info("Setting the last 73 to '%s'", text)
        # False means only fill in the box. It doesn't choose the message or transmit.
        self.send(wsjtx.FREE_TEXT, wsjtx.pack_text(text) + struct.pack(">?", False))

    async def stop_tx(self):
        # Never waits for another action, so Stop always goes out at once.
        self.halts += 1
        self.next_call = ""
        self.send_halt()
        if not await self.wait_for(lambda s: not s["tx_enabled"] and not s["transmitting"], 4):
            raise Refused("WSJT-X still reports transmit on. Use Halt Tx on the PC")
        self.idle_since = 1.0  # long ago, as a stopped contact has no 73 to wait for
        return "Transmit is off"

    async def enable_tx(self, halts):
        if self.halts != halts:
            raise Refused("Stopped")
        for _ in range(2):  # WSJT-X can drop the first press while it is still stopping
            if not self.status["tx_enabled"]:  # the button is a toggle
                await self.on_screen("press_enable_tx")
            if await self.wait_for(lambda s: s["tx_enabled"], 2):
                return
            if self.halts != halts:
                raise Refused("Stopped")
            log.warning("Enable Tx is still off after pressing it")
        raise Refused("WSJT-X did not turn on Enable Tx")

    async def answer(self, call, halts):
        decode = self.heard.get(call)
        if decode is None:
            raise Refused(f"{call} is no longer calling")
        log.info("Replying to '%s' (Enable Tx %s, transmitting %s, DX call '%s')", decode["message"],
                 *(self.status[k] for k in ("tx_enabled", "transmitting", "dx_call")))
        if self.busy() and decode["to_me"]:
            # WSJT-X may ignore a second caller while it is still calling someone else.
            self.send_halt()
            if not await self.wait_for(lambda _: not self.busy(), 4):
                raise Refused("WSJT-X did not stop its current call")
        await self.clear_tx_first()
        again = self.missed_rr73(call, decode)
        if decode["to_me"] and self.status["dx_call"] != call and REPORT.search(decode["message"]):
            # In the middle of another contact, WSJT-X would start this one over with a signal
            # report. After Tx 6 it goes by what the station sent, so R-09 gets RR73. Nothing
            # is transmitted while Enable Tx is off.
            try:
                await self.on_screen("select_cq")
            except Refused as error:
                if again:
                    raise  # better than working a logged station from the start
                log.warning("WSJT-X may start this contact over: %s", error)
        self.phone_started_tx = True
        self.calling_cq = False
        self.send(wsjtx.REPLY, decode["raw"] + b"\0")
        if not await self.wait_for(lambda s: s["dx_call"] == call, 1.5):
            # It can also hold on to the last contact. Selecting Tx 6 resets that, and sends
            # nothing while Enable Tx is off.
            if self.halts == halts and decode["to_me"] and not self.busy():
                await self.on_screen("select_cq")
            self.send(wsjtx.REPLY, decode["raw"] + b"\0")
            if not await self.wait_for(lambda s: s["dx_call"] == call, 2):
                raise Refused("WSJT-X did not take the call. Is 'Accept UDP requests' on?")
        if again:
            self.resent[call] = time.time()
            self.start_qso(call)
        elif decode["to_me"] and self.stage in ("", "calling"):
            self.on_reply(call, decode["message"])  # it called us, so this is a contact already
        # WSJT-X turns on Enable Tx itself for a CQ, but not for a station calling us.
        if not await self.wait_for(lambda s: s["tx_enabled"], 0.6):
            await self.enable_tx(halts)
        return f"Resending RR73 to {call}" if again else f"Calling {call}"

    def in_contact(self):
        """Is a contact under way? WSJT-X turns Enable Tx off, and may clear the DX call, before
        its last 73 has gone out. Calling anyone then would send that 73 to them instead."""
        if self.status.get("transmitting") and self.status["tx_message"].endswith(hunt.SIGN_OFFS):
            return True
        return bool(self.status) and self.stage in ("answered", "logged") and (
            self.busy() or time.time() - self.idle_since < self.TX_GAP)

    def in_contact_with_other(self, call):
        return self.in_contact() and self.status["dx_call"] != call

    def line_up(self, call):
        """Choose who to answer after this contact, or un-choose them on a second tap."""
        self.changed.set()
        if self.next_call == call:
            self.next_call = ""
            return f"{call} is no longer next"
        if call not in self.heard:
            raise Refused(f"{call} is no longer calling")
        self.next_call = call
        return f"{call} is next, after {self.status['dx_call'] or 'this contact'}"

    async def answer_next(self):
        """Call the lined-up station once the current contact is over."""
        call = self.next_call
        if not call:
            return
        if call not in self.heard:
            self.next_call, self.notice = "", f"{call} is no longer free to answer"
        elif self.phones and not self.busy() and not self.in_contact() and not self.action_lock.locked():
            # Let the finished contact reach the log before the DX call changes.
            if self.stage != "logged" and time.time() - self.idle_since < self.LOG_GRACE:
                return
            self.next_call = ""
            try:
                log.info("Next: %s", await self.act("answer", call))
                return
            except Refused as error:
                log.warning("Next: %s", error)
                self.notice = str(error)
        else:
            return
        self.changed.set()

    async def start_hunt(self, call):
        """Follow one station, and call it each time it is free, until it is worked."""
        call = call.strip().upper()
        if not self.status:
            raise Refused("WSJT-X is not connected to the helper")
        if not wsjtx.is_callsign(call) or call == self.status["my_call"]:
            raise Refused(f"'{call}' is not a callsign to call")
        if self.hunt and self.hunt.call != call:
            await self.stop_hunt()
        if not self.hunt:
            self.hunt = hunt.Hunt(call, self.status["mode"])
            decode, to, at, tries = self.latest.get(call, (None, "", 0, 0))
            if time.time() - at < 2.5 * self.hunt.period:
                to_me = to == self.status["my_call"]
                if self.hunt.on_decode(decode, to, to_me, tries):
                    self.heard[call] = {**decode, "to_me": to_me, "at": at}
                self.hunt.heard_at = at
            log.info("After %s", call)
        self.changed.set()
        return f"Pouncing on {call} when it's free"

    async def stop_hunt(self):
        """Give up on the station. A contact it has begun with us carries on."""
        if not self.hunt:
            return "Not after anyone"
        call, unanswered = self.hunt.call, self.on_hunted() and self.stage == "calling"
        self.hunt = None
        self.changed.set()
        if unanswered:
            await self.stop_tx()
        if self.stage == "calling" and self.status.get("dx_call") == call and not self.busy():
            self.stage = ""  # or its contact card would come back
        return f"No longer after {call}"

    def end_hunt(self, why):
        if self.hunt:
            log.info("No longer after %s: %s", self.hunt.call, why)
            self.raise_alert("hunt_over", self.hunt.call, f"No longer after {self.hunt.call}: {why}")
            self.hunt = None
            self.changed.set()

    async def pounce(self):
        """Call the station we are after as soon as it is free, and hold off while it isn't."""
        target = self.hunt
        if not target or not self.status or self.action_lock.locked():
            return
        if self.on_hunted():
            if not target.calling:
                target.calling, target.off_since = True, 0.0
                if target.called_parity is None:
                    target.called_parity = target.parity
                    target.called_offset = self.status["rx_offset"]  # WSJT-X set it to the station's
                self.changed.set()
            why = target.why_hold(self.stage == "answered")
            if why:
                log.info("Holding off %s, as %s", target.call, why)
                target.calling, self.stage = False, "calling"
                self.changed.set()
                self.send_halt()
                await self.wait_for(lambda _: not self.busy(), 4)
                return
            moved = target.has_moved()
            if not target.is_free() or self.stage == "answered" or (
                    target.parity == target.called_parity and not moved):
                target.leave_it()
                return
            if moved:
                if self.status["transmitting"]:
                    return  # replying now would shift our signal midway
                # A new reply takes Rx along, and Tx too unless Hold Tx Freq is on.
                log.info("%s moved from %d to %d Hz", target.call, target.called_offset, target.offsets[-1])
        elif target.calling:
            # Tx went off, or moved to someone else, and we didn't ask for it.
            now = time.time()
            target.off_since = target.off_since or now
            if self.busy() or target.working or target.is_free() or self.status["watchdog"]:
                target.calling = False
                self.changed.set()
            elif now - target.off_since > self.PC_STOP:
                self.end_hunt("Tx was turned off on the PC")
                return
        if not target.is_free() or not self.phones:
            return
        if self.in_contact_with_other(target.call):
            if not self.next_call:
                self.next_call = target.call
                self.changed.set()
            return
        if self.busy() and not self.on_hunted() and time.time() - target.heard_at < target.ANSWERS:
            return  # the station we are calling may have answered in this same period
        target.free_until, target.problem = 0.0, ""
        resumed = not target.calling
        try:
            log.info("Pouncing: %s", await self.act("answer", target.call))
            target.called()
            if resumed and self.hunt is target and self.stage != "answered":
                self.raise_alert("pounce", target.call)
        except Refused as error:
            log.warning("Pouncing on %s: %s", target.call, error)
            target.problem = str(error)
        self.changed.set()

    async def call_cq(self, halts):
        if not self.status:
            raise Refused("WSJT-X is not connected to the helper")
        self.phone_started_tx = True
        self.next_call = ""
        await self.clear_tx_first()
        await self.on_screen("select_cq")
        self.start_qso("")
        self.calling_cq = True
        await self.enable_tx(halts)
        return "Calling CQ"

    async def set_offset(self, which, hertz):
        if not self.status:
            raise Refused("WSJT-X is not connected to the helper")
        if not spectrum.LOW <= hertz <= spectrum.HIGH:
            raise Refused(f"Choose a frequency from {spectrum.LOW} to {spectrum.HIGH} Hz")
        if which == "tx":
            if self.status["transmitting"]:
                raise Refused("Wait for this transmission to end, then change Tx")
            await self.on_screen("hold_tx", True)  # or WSJT-X moves Tx when you answer someone
            self.hold_tx = True
        await self.on_screen("set_offset", which, hertz)
        if not await self.wait_for(lambda s: s[f"{which}_offset"] == hertz, 2):
            raise Refused(f"WSJT-X did not move {which.title()}")
        return f"{which.title()} is at {hertz} Hz"

    def find_clear_spot(self):
        """Return (frequency, how much better it is than the present one)."""
        levels = self.waterfall.levels()
        if not self.status or (levels is None and not self.signals):
            raise Refused("Nothing heard yet, so there's no telling what is clear")
        width = spectrum.signal_width(self.status["mode"])
        best, cost = spectrum.clear_spot(self.signals, levels, width)
        return best, spectrum.cost(self.status["tx_offset"], self.signals, levels, width) - cost

    async def move_to_clear_spot(self):
        best, _ = self.find_clear_spot()
        await self.set_offset("tx", best)
        return f"Tx moved to {best} Hz"

    async def clear_tx_first(self):
        """If asked to, leave a busy Tx frequency before calling. Never stops the call."""
        if not self.auto_clear or self.status["transmitting"]:
            return
        try:
            best, gain = self.find_clear_spot()
            if gain > 15:  # stay put when the present spot is about as good
                log.info("%s", await self.set_offset("tx", best))
        except Refused as error:
            log.warning("Kept the Tx frequency: %s", error)

    async def set_hold(self, on):
        if not self.status:
            raise Refused("WSJT-X is not connected to the helper")
        await self.on_screen("hold_tx", on)
        self.hold_tx = on
        self.changed.set()
        return "Tx stays put when you answer" if on else "Tx moves to the station you answer"

    async def change_band(self, band):
        if not self.status:
            raise Refused("WSJT-X is not connected to the helper")
        if self.status["tx_enabled"] or self.status["transmitting"]:
            raise Refused("Stop transmitting before changing band")
        before = self.status["freq"]
        await self.on_screen("press_band", band)
        if not await self.wait_for(lambda s: s["freq"] != before, 6):
            raise Refused(f"The dial did not move. Already on {band}?")
        return f"Now on {band}"

    async def act(self, name, argument):
        """Do one phone request and return the text to show."""
        if name == "halt":
            return await self.halt()
        if name == "hunt":
            return await self.start_hunt(argument)
        if name == "unhunt":
            return await self.stop_hunt()
        if name == "answer" and self.in_contact_with_other(argument):
            return self.line_up(argument)
        if self.action_lock.locked():
            raise Refused("Still working on the last request")
        async with self.action_lock:
            halts = self.halts
            try:
                if name == "answer":
                    return await self.answer(argument, halts)
                if name == "cq":
                    return await self.call_cq(halts)
                if name == "clear":
                    return await self.move_to_clear_spot()
                if name == "hold":
                    return await self.set_hold(argument == "on")
                if name in ("tx", "rx"):
                    return await self.set_offset(name, int(argument))
                return await self.change_band(argument)
            finally:
                if self.halts != halts:  # Stop was pressed meanwhile, so make sure it won
                    await self.stop_tx()

    # --- Running in the background ---

    def phone_joined(self):
        self.phones += 1

    def phone_left(self):
        self.phones -= 1
        self.phone_last_seen = time.time()

    async def watch(self):
        """Stop an abandoned transmission, and notice if WSJT-X goes away."""
        while True:
            await asyncio.sleep(1)
            if self.addr and time.time() - self.last_seen > 45:  # it sends a heartbeat every 15 s
                log.warning("WSJT-X stopped talking. It may have been closed")
                self.disconnect()
            if self.phones == 0 and time.time() - self.phone_last_seen > self.HUNT_STAYS:
                self.end_hunt("no phone was connected")
            if (self.phone_started_tx and self.phones == 0
                    and time.time() - self.phone_last_seen > self.ABANDONED_AFTER):
                log.warning("No phone connected, so stopping its transmission")
                try:
                    await self.stop_tx()
                    self.phone_started_tx = False
                    if self.hunt:
                        self.hunt.calling = False  # it may go on once a phone is back
                except Refused as error:
                    log.error("%s", error)  # tries again next time round

    async def keep_list(self):
        while True:
            await asyncio.sleep(0.2)
            self.refresh_list()

    async def keep_worked(self):
        """Follow WSJT-X's log, including changes made by other programs."""
        while True:
            if self.addr:
                await asyncio.to_thread(self.worked_before.refresh, self.client_id)
                await asyncio.to_thread(self.places.refresh, self.client_id)
            await asyncio.sleep(5 if self.addr else 0.5)

    async def keep_going(self):
        while True:
            await asyncio.sleep(0.2)
            try:
                await self.correct_73()
            except Refused as error:
                log.warning("Could not correct the last 73: %s", error)
            await self.answer_next()
            await self.pounce()

    async def read_hold(self):
        """Notice if Hold Tx Freq is changed on the PC."""
        if self.hold_tx is None and time.time() - self.hold_checked < 30:
            return  # it wasn't found, and searching the window again is slow
        self.hold_checked = time.time()
        try:
            hold = await self.on_screen("holding_tx")
        except Refused:
            hold = None  # the Log QSO watcher reports trouble reaching the window
        if hold != self.hold_tx:
            self.hold_tx = hold
            self.changed.set()

    async def accept_logs(self):
        """Accept each Log QSO window, as the operator always does.

        WSJT-X opens it again after a repeated RR73. That contact is in the log already."""
        last_problem = ""
        while True:
            await asyncio.sleep(1.5)
            if not self.addr:
                self.hold_tx = None
                continue
            try:
                await self.read_hold()
                self.resent = {call: at for call, at in self.resent.items() if time.time() - at < 180}
                pressed = await self.on_screen("close_log_window", frozenset(self.resent))
                if pressed == "OK":
                    log.info("Accepted the Log QSO window")
                elif pressed:
                    log.info("Cancelled the Log QSO window, as that contact is already logged")
                last_problem = ""
            except Refused as error:
                if str(error) != last_problem:
                    log.error("Watching for the Log QSO window: %s", error)
                last_problem = str(error)
