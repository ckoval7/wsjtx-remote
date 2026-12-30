# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Following a hard-to-get station, and calling it as soon as it is free."""
import asyncio
import time
import traceback

import fake
import station
import rig as rigs
from rig import S

ME, DX = "K3CPK", "3Y0J"


async def rig():
    f, st = await rigs.rig()
    f.now = time.time()
    return f, st


async def hunting():
    f, st = await rig()
    print(await st.act("hunt", " 3y0j "))
    assert st.hunt.call == DX and not f.got
    return f, st


def replies(f):
    return f.got.count(4)


async def sent(f, message):
    f.tx, f.msg = True, message
    f.status()
    await S(0.1)
    f.tx = False
    f.status()
    await S(0.1)


async def calling(f, st):
    f.dec(f"CQ {DX} JD15")
    await S(0.8)
    assert f.dx == DX and f.en and st.hunt.calling and st.phone_started_tx


async def each_sign_off():
    """It is called on any sign-off, and left alone while it works someone."""
    for ending in ("RR73", "RRR", "73"):
        f, st = await hunting()
        f.dec(f"W1AW {DX} -10")
        await S(1)
        assert replies(f) == 0 and st.snapshot()["hunt"]["working"] == "W1AW"
        f.dec(f"W1AW {DX} {ending}", ago=0)
        await S(1.6)
        assert f.dx == DX and f.en and st.hunt.calling and st.alert["kind"] == "pounce", ending


async def holds_off():
    """Someone else gets the answer: stop, wait, and call again."""
    f, st = await hunting()
    await calling(f, st)
    assert replies(f) == 1
    f.dec(f"CQ {DX} JD15")
    await S(0.6)
    assert replies(f) == 1, "called a station it was calling already"
    f.dec(f"W1AW {DX} -10", ago=0)
    await S(1.6)
    assert not f.en and not st.hunt.calling and st.hunt.call == DX
    await S(2)
    assert st.hunt and not f.en, "took its own halt for one on the PC"
    f.dec(f"W1AW {DX} RR73", ago=-15)
    await S(1)
    assert f.en and st.hunt.calling and replies(f) == 2


async def several_at_once():
    """A station that sends several signals can sign off with one and work another."""
    f, st = await hunting()
    await calling(f, st)
    f.dec(f"W9US {DX} -10", ago=0)
    f.dec(f"W1AW {DX} RR73", ago=0)
    await S(1.5)
    assert f.en and st.hunt.calling and 8 not in f.got


async def tries_others():
    """It calls one station after another, and nobody answers it. As K7LNY did on 2026-12-27."""
    f, st = await hunting()
    f.dec(f"KT4GH {DX} JD15", ago=30)
    f.dec(f"KT4GH {DX} JD15", ago=30)  # the same call, decoded twice
    await S(1)
    hunted = st.snapshot()["hunt"]
    assert replies(f) == 0 and hunted["trying"] == "KT4GH" and hunted["tries"] == 1, "gave it no time"
    f.dec(f"W6NJB {DX} JD15", ago=0)
    await S(1.6)
    assert f.dx == DX and f.en and st.hunt.calling and replies(f) == 1
    f.dec(f"W6NJB {DX} JD15", ago=-30)
    await S(1)
    assert f.en and st.hunt.calling and replies(f) == 1 and 8 not in f.got
    f.dec(f"W6NJB {DX} R-12", ago=-60)  # W6NJB answered, in a period when we were sending
    await S(1.6)
    assert not f.en and st.hunt and st.snapshot()["hunt"]["working"] == "W6NJB"


async def tries_and_is_answered():
    """We heard the answer, so a repeated call only means that the station didn't."""
    f, st = await hunting()
    f.dec(f"W6NJB {DX} JD15", ago=30)
    f.dec(f"{DX} W6NJB -12", ago=15)
    f.dec(f"W6NJB {DX} JD15", ago=0)
    await S(1.2)
    assert replies(f) == 0 and st.snapshot()["hunt"]["working"] == "W6NJB"


async def tries_before_pounce():
    """The calls it made before the tap on Pounce count too."""
    f, st = await rig()
    f.dec(f"KT4GH {DX} JD15", ago=30)
    f.dec(f"W6NJB {DX} JD15", ago=0)
    await S(0.6)
    assert DX not in [d["call"] for d in st.snapshot()["stations"]]
    await st.act("hunt", DX)
    await S(1.6)
    assert f.dx == DX and f.en and st.hunt.calling


async def wsjtx_yields():
    """WSJT-X stops by itself when the station calls someone else on our frequency."""
    f, st = await hunting()
    f.dec(f"KT4GH {DX} JD15", ago=30)
    f.dec(f"W6NJB {DX} JD15", ago=0)
    await S(1.6)
    assert f.en and replies(f) == 1
    f.dec(f"W6NJB {DX} JD15", ago=-30)
    await S(0.5)
    f.en = False
    f.status()
    await S(1.6)
    assert st.hunt and f.en and replies(f) == 2


async def answers_late():
    """It answers after we have stopped calling."""
    f, st = await hunting()
    await calling(f, st)
    f.dec(f"W1AW {DX} -10", ago=0)
    await S(1.6)
    assert not f.en
    f.dec(f"{ME} {DX} -15", ago=-15)
    await S(1.5)
    assert f.en and st.stage == "answered" and st.alert["kind"] == "answered"
    f.dec(f"W1AW {DX} RR73", ago=-15)
    f.dec(f"W9US {DX} -10", ago=-30)
    await S(1.2)
    assert f.en and st.stage == "answered", "dropped a contact under way"
    await sent(f, f"{DX} {ME} RR73")
    assert st.hunt is None
    f.en = False
    f.status()
    n = replies(f)
    f.dec(f"CQ {DX} JD15", ago=-45)
    await S(1)
    assert replies(f) == n and not f.en, "called a station it had worked"


async def answers_us():
    """WSJT-X carries on by itself. The odd period here must not restart the contact."""
    f, st = await hunting()
    await calling(f, st)
    f.dec(f"{ME} {DX} -15", ago=0)
    await S(0.8)
    assert f.en and st.stage == "answered" and replies(f) == 1 and 8 not in f.got


async def moved_period():
    f, st = await hunting()
    await calling(f, st)
    f.dec(f"CQ {DX} JD15", ago=0)
    await S(0.6)
    assert replies(f) == 2 and f.en


async def moved_frequency():
    """It calls CQ somewhere else on the waterfall, as W1AW/7ID did on 2026-12-30."""
    f, st = await hunting()
    await calling(f, st)
    f.dec(f"CQ {DX} JD15", ago=-15, at=910)  # only drifting
    await S(0.6)
    assert replies(f) == 1
    f.dec(f"CQ {DX} JD15", ago=-45, at=1600)
    await S(0.6)
    assert replies(f) == 2 and f.en and f.off == {"tx": 1600, "rx": 1600}
    f.tx = True
    f.status()
    f.dec(f"CQ {DX} JD15", ago=-75, at=1100)
    await S(0.6)
    assert replies(f) == 2, "moved our signal while it was on the air"
    f.tx = False
    f.status()
    await S(0.6)
    assert replies(f) == 3 and f.off["tx"] == 1100 and st.hunt.calling
    f.hold = True
    f.dec(f"CQ {DX} JD15", ago=-105, at=2000)
    await S(0.6)
    assert f.off == {"tx": 1100, "rx": 2000} and f.en, "Hold Tx Freq was on"
    f.dec(f"{ME} {DX} +02", ago=-135, at=700)  # it answers from yet another place
    await S(0.6)
    assert replies(f) == 4 and f.en and st.stage == "answered"


async def moved_after_tap():
    """The operator was already calling it in WSJT-X, and then tapped Pounce."""
    f, st = await rig()
    f.dx, f.en, f.off = DX, True, {"tx": 1655, "rx": 1655}
    f.status()
    f.dec(f"CQ {DX} JD15", at=1655)
    await S(0.1)
    await st.act("hunt", DX)
    await S(0.6)
    assert replies(f) == 0
    f.dec(f"CQ {DX} JD15", ago=-15, at=1151)
    await S(0.6)
    assert replies(f) == 1 and f.en and f.off["tx"] == 1151


async def several_places():
    """A station that sends several signals at once hasn't moved."""
    f, st = await hunting()
    await calling(f, st)
    for ago in (-15, -45):
        f.dec(f"CQ {DX} JD15", ago=ago, at=900)
        f.dec(f"CQ {DX} JD15", ago=ago, at=1300)
        await S(0.6)
    assert replies(f) == 1


async def stop():
    f, st = await hunting()
    await calling(f, st)
    await st.act("halt", "")
    f.dec(f"CQ {DX} JD15", ago=-15)
    await S(1)
    assert st.hunt is None and not f.en and replies(f) == 1


async def stop_while_pouncing():
    f, st = await hunting()
    f.slow = 0.5
    f.dec(f"W1AW {DX} RRR")
    await S(1.2)  # now pressing Enable Tx
    await st.act("halt", "")
    await S(2)
    assert st.hunt is None and not f.en and not st.busy()


async def stop_on_pc():
    f, st = await hunting()
    await calling(f, st)
    f.en = False
    f.status()
    await S(2.2)
    assert st.hunt is None and st.alert["kind"] == "hunt_over"


async def watchdog():
    f, st = await hunting()
    await calling(f, st)
    f.en, f.watchdog = False, True
    f.status()
    await S(2.2)
    assert st.hunt and not st.hunt.calling
    f.watchdog = False
    f.dec(f"CQ {DX} JD15", ago=-15)
    await S(0.8)
    assert f.en


async def no_phone():
    f, st = await hunting()
    st.phone_left()
    f.dec(f"CQ {DX} JD15")
    await S(1)
    assert st.hunt and not f.en and replies(f) == 0
    st.phone_joined()
    f.dec(f"CQ {DX} JD15", ago=-15)
    await S(0.8)
    assert f.en
    st.ABANDONED_AFTER, st.HUNT_STAYS = 0.5, 3
    st.tasks.append(asyncio.create_task(st.watch()))
    st.phone_left()
    await S(2.1)
    assert not f.en and st.hunt and not st.hunt.calling
    await S(2.5)
    assert st.hunt is None


async def faded():
    f, st = await hunting()
    await calling(f, st)
    st.hunt.heard_at -= 130
    await S(0.5)
    assert not f.en and st.hunt


async def in_a_contact():
    """A contact with someone else is finished first."""
    f, st = await rig()
    f.dec("CQ KB8U EN71")
    await S(0.1)
    await st.act("answer", "KB8U")
    f.dec(f"{ME} KB8U +01")
    await S(0.1)
    await st.act("hunt", DX)
    f.dec(f"W1AW {DX} RRR")
    await S(0.6)
    assert f.dx == "KB8U" and st.next_call == DX and f.en
    f.en = False
    f.status()
    await S(2.2)
    assert f.dx == DX and f.en


async def working(f, st):
    """KB8U has answered us, and has just sent RR73 while the hunted station also signs off."""
    f.dec("CQ KB8U EN71", ago=60)
    await S(0.1)
    await st.act("answer", "KB8U")
    f.dec(f"{ME} KB8U +01", ago=30)
    await S(0.1)
    f.dec(f"W1AW {DX} RR73", ago=0)
    f.dec(f"{ME} KB8U RR73", ago=0)
    await S(0.6)
    assert f.dx == "KB8U" and st.stage == "answered"


async def last_73(clears):
    """Calling the hunted station before our 73 has gone out would send that 73 to it instead."""
    f, st = await hunting()
    st.TX_GAP = station.Station.TX_GAP
    await working(f, st)
    n = replies(f)
    # WSJT-X turns Enable Tx off as it starts the 73, a moment before it reports transmitting.
    f.en, f.msg = False, f"KB8U {ME} 73"
    f.status()
    await S(0.5)
    assert replies(f) == n and f.dx == "KB8U", "called the hunted station before our 73 began"
    f.tx = True
    f.status()
    f.raw(12, fake.t("<call:4>KB8U <band:3>40m <mode:3>FT8 <EOR>"))
    if clears:  # its "Clear DX call and grid after logging" setting
        f.dx = ""
        f.status()
    await S(1)
    f.dec(f"W1AW {DX} RR73", ago=0)
    await S(1)
    assert replies(f) == n, "called the hunted station during our 73"
    f.tx = False
    f.status()
    f.dec(f"CQ {DX} JD15", ago=-30)
    await S(4.5)
    assert f.dx == DX and f.en and replies(f) == n + 1 and st.hunt.calling


async def last_73_kept():
    await last_73(False)


async def last_73_cleared():
    await last_73(True)


async def slow_answer():
    """Someone calls us, and we answer half a minute later. That is a contact too."""
    f, st = await hunting()
    f.dec(f"{ME} W9US EN52", ago=30)
    await S(0.1)
    st.heard["W9US"]["at"] -= 30
    await st.act("answer", "W9US")
    f.dec(f"W1AW {DX} RR73", ago=0)
    await S(2.2)
    assert f.dx == "W9US" and f.en and st.next_call == DX


async def answered_as_it_frees():
    """The station we were calling meanwhile answers in the same period, decoded a little later."""
    f, st = await hunting()
    f.dec("CQ KB8U EN71", ago=30)
    await S(0.1)
    await st.act("answer", "KB8U")
    f.dec(f"W1AW {DX} RR73", ago=0)
    await S(0.6)
    f.dec(f"{ME} KB8U +01", ago=0)
    await S(1.6)
    assert f.dx == "KB8U" and f.en and st.next_call == DX


async def while_calling_cq():
    f, st = await hunting()
    await calling(f, st)
    await st.act("halt", "")
    await st.act("hunt", DX)
    await S(0.6)
    await st.act("halt", "")
    await st.act("cq", "")
    await st.act("hunt", "VP8LP")
    f.dx = "VP8LP"  # as WSJT-X may still name it
    f.status()
    f.dec("W1AW VP8LP -10")
    await S(1.2)
    assert f.en, "stopped a CQ because of the station it is after"
    n = replies(f)
    f.dec("W1AW VP8LP RR73", ago=-15)
    await S(2.2)
    assert replies(f) == n + 1 and f.en


async def give_up():
    f, st = await hunting()
    await calling(f, st)
    print(await st.act("unhunt", ""))
    assert st.hunt is None and not f.en
    for bad in ("", "HELLO", ME):
        try:
            await st.act("hunt", bad)
            raise AssertionError(bad)
        except station.Refused:
            pass
    f.dec(f"CQ {DX} JD15")
    await S(0.1)
    await st.act("hunt", DX)  # already on the list, so it is called at once
    await S(0.8)
    assert f.en
    await st.act("hunt", "VP8LP")
    assert st.hunt.call == "VP8LP" and not f.en


async def band_change():
    f, st = await hunting()
    f.press_band("20m")
    await S(0.2)
    assert st.hunt is None and "band" in st.alert["text"]


TESTS = (each_sign_off, holds_off, several_at_once, tries_others,
         tries_and_is_answered, tries_before_pounce, wsjtx_yields, answers_late, answers_us, moved_period,
         moved_frequency, moved_after_tap, several_places, stop, stop_while_pouncing,
         stop_on_pc, watchdog, no_phone, faded, in_a_contact, last_73_kept,
         last_73_cleared, slow_answer, answered_as_it_frees, while_calling_cq, give_up, band_change)


async def main():
    results = await asyncio.gather(*(test() for test in TESTS), return_exceptions=True)
    for test, problem in zip(TESTS, results):
        if problem:
            print("FAILED", test.__name__)
            traceback.print_exception(problem)
    assert not any(results), "POUNCE FAILED"
    print("POUNCE OK")


asyncio.run(main())
