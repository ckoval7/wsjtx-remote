# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""A station we just logged didn't get RR73 and sends its R-report again."""

import fake
import station
import asyncio
import traceback

from rig import rig, S


def rows(st):
    return {d["call"]: d for d in st.snapshot()["stations"]}


async def logged(f, st, call="N8DBS"):
    """Work call through to RR73, as at 11:15 on 2026-12-26."""
    f.dec(f"CQ {call} EN90")
    await S(0.1)
    await st.act("answer", call)
    f.dec(f"K3CPK {call} R-09")
    await S(0.1)
    f.tx = True
    f.msg = f"{call} K3CPK RR73"
    f.status()
    f.raw(12, fake.t(f"<call:{len(call)}>{call} <band:3>40m <mode:3>FT8 <EOR>"))
    await S(0.1)
    f.en = f.tx = False
    f.prog = 0
    f.status()
    await S(0.7)
    assert st.stage == "logged" and call not in rows(st), (st.stage, rows(st))


async def rr73_out(f, st, call="N8DBS"):
    """It goes out, and WSJT-X asks to log the contact a second time."""
    f.tx = True
    f.msg = f"{call} K3CPK RR73"
    f.logwin = True
    f.logdx = call
    f.status()
    await S(1.8)
    assert f.cancelled == 1 and f.accepted == 0, (f.cancelled, f.accepted)
    assert len(st.logged) == 1 and st.stage == "logged"
    f.en = f.tx = False
    f.status()


async def busy():
    f, st = await rig()
    await logged(f, st)
    f.dec("CQ W1AW/9IN")
    await S(0.1)
    await st.act("answer", "W1AW/9IN")
    f.tx, f.msg = True, "W1AW/9IN K3CPK"
    f.status()
    await S(0.1)
    f.dec("K3CPK N8DBS R-09")
    await S(0.7)
    assert rows(st)["N8DBS"]["missed_rr73"] and st.alert["kind"] == "repeat"
    r = await st.act("answer", "N8DBS")
    print(r, "->", f.next)
    assert r == "Resending RR73 to N8DBS" and f.next == "RR73" and f.en and f.dx == "N8DBS" and f.cqsel == 1
    await rr73_out(f, st)


async def idle():
    f, st = await rig()
    await logged(f, st)
    f.dec("K3CPK N8DBS R-09")
    await S(0.7)
    assert "N8DBS" in rows(st) and st.alert["kind"] == "repeat", rows(st)
    print(await st.act("answer", "N8DBS"))
    assert f.next == "RR73" and f.en and st.stage == "answered", (f.next, st.stage)
    await rr73_out(f, st)


async def lined_up():
    f, st = await rig()
    await logged(f, st)
    f.dec("CQ KB8U EN71")
    await S(0.1)
    await st.act("answer", "KB8U")
    f.dec("K3CPK KB8U +01")
    await S(0.1)
    f.dec("K3CPK N8DBS R-09")
    await S(0.7)
    print(await st.act("answer", "N8DBS"))
    assert f.dx == "KB8U"
    f.en = False
    f.status()
    await S(2.2)
    assert f.dx == "N8DBS" and f.next == "RR73" and f.en, (f.dx, f.next)


async def plain():
    """Not logged yet: an R-report gets RR73 and is logged; +05 gets a report back, not a restart."""
    f, st = await rig()
    f.dec("CQ KB8U EN71")
    await S(0.1)
    await st.act("answer", "KB8U")
    f.dec("K3CPK KF8CNK R-02")
    f.dec("K3CPK K9GTA -25")
    await S(0.7)
    assert not rows(st)["KF8CNK"]["missed_rr73"]
    r = await st.act("answer", "K9GTA")
    assert r == "Calling K9GTA" and f.next == "Tx3"
    f.en = False
    f.status()
    await S(0.7)
    r = await st.act("answer", "KF8CNK")
    assert r == "Calling KF8CNK" and f.next == "RR73"
    f.logwin = True
    f.logdx = "KF8CNK"
    await S(1.8)
    assert f.accepted == 1 and not f.cancelled


async def no_button():
    f, st = await rig()
    await logged(f, st)
    f.dec("CQ KB8U EN71")
    await S(0.1)
    await st.act("answer", "KB8U")
    from screen import ScreenError

    def gone():
        raise ScreenError("Can't find Tx 6")

    f.select_cq = gone
    f.dec("K3CPK N8DBS R-09")
    f.dec("K3CPK K9GTA -25")
    await S(0.1)
    n = f.got.count(4)
    try:
        await st.act("answer", "N8DBS")
        assert 0
    except station.Refused as e:
        print(e)
    assert f.got.count(4) == n
    await st.act("answer", "K9GTA")
    assert f.dx == "K9GTA" and f.en and f.next == "Tx2"  # the fault itself, without Tx 6


async def main():
    r = await asyncio.gather(*(x() for x in (busy, idle, lined_up, plain, no_button)), return_exceptions=True)
    for x in r:
        if x:
            traceback.print_exception(x)
    assert not any(r), "RESEND FAILED"
    print("RESEND OK")


asyncio.run(main())
