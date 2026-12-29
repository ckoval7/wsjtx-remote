# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake  # noqa: F401, puts the app folder on the path
from screen import *


class P:
    ToggleState = 0

    def __init__(s, c):
        s.c = c

    def SetValue(s, v, waitTime):
        if s.c.stale:
            s.c.stale = False
            raise OSError("stale")
        s.c.v = v

    def Invoke(s, waitTime):
        P.ToggleState ^= 1


class C:
    stale = False

    def __init__(s, i, en=True):
        s.AutomationId = i
        s.IsEnabled = en

    def GetPattern(s, k):
        assert k in (10000, 10003, 10015)
        return P(s)


x = Screen.__new__(Screen)
x.controls = {}
n = [0]
cs = [C("a.b.TxFreqSpinBox"), C("RxFreqSpinBox", False), C("q.cbHoldTxFreq"), C("autoButton")]
x.windows = lambda: (n.__setitem__(0, n[0] + 1), [1])[1]
x.auto = type(
    "A", (), {"WalkControl": lambda s, w, maxDepth: [(c, 0) for c in cs], "GetForegroundWindow": lambda s: 0}
)()
x.set_offset("tx", 1700)
assert cs[0].v == 1700
cs[0].stale = True
x.set_offset("tx", 1800)
assert cs[0].v == 1800 and n[0] == 2
try:
    x.set_offset("rx", 900)
    assert 0
except ScreenError as e:
    print(e)
assert not x.holding_tx()
x.hold_tx(True)
assert x.holding_tx()
x.hold_tx(True)
assert x.holding_tx()


class L:
    def __init__(s, k, n, i="", v=""):
        s.ControlTypeName = k
        s.Name = n
        s.AutomationId = i
        s.Value = v

    def GetPattern(s, k):
        assert k == 10002
        return s


q = "QApplication.LogQSO."
w = [
    L("EditControl", "Call", q + "call", "N8DBS"),
    L("ButtonControl", "Close"),
    L("ButtonControl", "OK"),
    L("ButtonControl", "Cancel"),
]
x.windows = lambda: [L("WindowControl", "WSJT-X - Log QSO")]
x.invoke = lambda c: done.append(c.Name)
done = []
x.auto = type("A", (), {"WalkControl": lambda s, _, maxDepth: [(c, 0) for c in w]})()
assert (
    x.close_log_window(frozenset()) == "OK"
    and x.close_log_window({"N8DBS"}) == "Cancel"
    and x.close_log_window({"K1ABC"}) == "OK"
    and done == ["OK", "Cancel", "OK"]
)
w[2:] = []
assert x.close_log_window({"N8DBS"}) == ""
x.controls = {"tx5": L("ComboBoxControl", "", "a.tx5", "W1AW/7OR <K3CPK> 73 ")}
assert x.read_tx5() == "W1AW/7OR <K3CPK> 73"
print("SCREEN OK")
