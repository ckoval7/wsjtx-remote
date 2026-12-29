# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Presses WSJT-X's own buttons through Windows UI Automation.

WSJT-X has no network request for Enable Tx, calling CQ, changing band setting the Tx
frequency or accepting the Log QSO window. Every method here must run on the one thread that made the Screen.
"""
import re
import time

INVOKE_PATTERN, VALUE_PATTERN, RANGE_VALUE_PATTERN, TOGGLE_PATTERN = 10000, 10002, 10003, 10015


# "WSJT-X" with a version, so not the helper's own window or a browser showing the phone page.
WSJTX_TITLE = re.compile(r"WSJT-X.* v\d")


class ScreenError(Exception):
    """A problem worth showing on the phone."""


class Screen:
    BANDS = {f"{band}m": f"pb{band}" for band in (160, 80, 60, 40, 30, 20, 17, 15, 12, 10, 6, 2)}
    BANDS["70cm"] = "pb70"
    OFFSETS = {"tx": "TxFreqSpinBox", "rx": "RxFreqSpinBox"}
    HOLD = "cbHoldTxFreq"
    WANTED = {"autoButton", "txb6", "tx5", HOLD, *BANDS.values(), *OFFSETS.values()}
    deadline = float("inf")  # when whoever asked for a press stops waiting; set before each one

    def __init__(self):
        import uiautomation  # starts COM on this thread
        self.auto = uiautomation
        self.controls = {}

    def windows(self):
        """WSJT-X windows. Windows may list a dialog on its own or inside its owner."""
        for top in self.auto.GetRootControl().GetChildren():
            try:
                ours = WSJTX_TITLE.match(top.Name or "")
            except Exception:  # some other program's window closed just now
                continue
            if ours:
                yield top
                yield from (w for w in top.GetChildren() if w.ControlTypeName == "WindowControl")

    def find_controls(self):
        """Search the main window. This is slow, so the result is kept."""
        for window in self.windows():
            found = {}
            for control, _ in self.auto.WalkControl(window, maxDepth=30):
                name = (control.AutomationId or "").rsplit(".", 1)[-1]
                if name in self.WANTED:
                    found.setdefault(name, control)
            if "autoButton" in found:
                self.controls = found
                return
        raise ScreenError("Can't find the WSJT-X window on the PC")

    def press(self, name, missing):
        self.use(name, missing, self.invoke)

    def use(self, name, missing, action):
        """Run action on a control, looking it up again if it has gone stale."""
        for last_try in (False, True):
            if name not in self.controls:
                self.find_controls()
            if name not in self.controls:
                raise ScreenError(missing)
            if time.monotonic() > self.deadline:
                raise ScreenError("Windows on the PC took too long to answer")
            try:
                return action(self.controls[name])
            except ScreenError:
                raise
            except Exception:
                self.controls = {}  # WSJT-X restarted, or changed its window
                if last_try:
                    raise

    def invoke(self, control):
        # Always Invoke. Toggle would change how Enable Tx looks without
        # running its click handler, so the button would lie about the state.
        before = self.auto.GetForegroundWindow()
        control.GetPattern(INVOKE_PATTERN).Invoke(waitTime=0)  # its default adds half a second
        time.sleep(0.2)
        if before and self.auto.GetForegroundWindow() != before:
            self.auto.SetForegroundWindow(before)  # best effort; Windows may refuse

    def press_enable_tx(self):
        self.press("autoButton", "Can't find the Enable Tx button")

    def select_cq(self):
        self.press("txb6", "Can't find the Tx 6 button. Is tab 1 showing in WSJT-X?")

    def read_tx5(self):
        """The message in the Tx 5 box, which is the last 73 of a contact."""
        return self.use("tx5", "Can't find the Tx 5 message in WSJT-X",
                        lambda control: control.GetPattern(VALUE_PATTERN).Value.strip().upper())

    def press_band(self, band):
        self.press(self.BANDS[band], f"No {band} button. Turn on View > Band Buttons in WSJT-X")

    def set_offset(self, which, hertz):
        """Set the Tx or Rx audio frequency."""
        def change(control):
            if not control.IsEnabled:
                raise ScreenError(f"WSJT-X won't change the {which.title()} frequency right now")
            control.GetPattern(RANGE_VALUE_PATTERN).SetValue(hertz, waitTime=0)

        self.use(self.OFFSETS[which], f"Can't find the {which.title()} frequency box in WSJT-X", change)

    def holding_tx(self):
        """Is Hold Tx Freq ticked? Without it, answering a CQ moves Tx onto the caller."""
        return self.use(self.HOLD, "Can't find Hold Tx Freq in WSJT-X",
                        lambda control: control.GetPattern(TOGGLE_PATTERN).ToggleState == 1)

    def hold_tx(self, on):
        if self.holding_tx() != on:
            self.press(self.HOLD, "Can't find Hold Tx Freq in WSJT-X")

    def close_log_window(self, already_logged):
        """Press OK in an open Log QSO window, or Cancel if its callsign is in already_logged.

        Returns the name of the button pressed, or "" if no window is open."""
        for window in self.windows():
            if not (window.Name or "").endswith("Log QSO"):
                continue
            call, buttons = "", {}
            for control, _ in self.auto.WalkControl(window, maxDepth=10):
                if control.ControlTypeName == "ButtonControl":
                    buttons[control.Name] = control
                elif already_logged and (control.AutomationId or "").endswith("LogQSO.call"):
                    call = control.GetPattern(VALUE_PATTERN).Value.strip().upper()
            press = "Cancel" if call in already_logged and "Cancel" in buttons else "OK"
            if press in buttons:
                self.invoke(buttons[press])
                return press
        return ""
