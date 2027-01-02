# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""A 73 ends a contact, so the card must not say the station hasn't answered.

On 2026-12-31 it read "Calling W1AW/7WA, no answer yet" above "W1AW/7WA <K3CPK> 73",
the second one, sent because W1AW/7WA had repeated its RRR.
"""
import asyncio

import fake
import rig

S = asyncio.sleep
DX = "W1AW/7WA"
RRR, LAST = f"<K3CPK> {DX} RRR", f"{DX} <K3CPK> 73"


async def send(f, text, enabled=True):
    f.msg, f.tx, f.en = text, True, enabled
    f.status()
    await S(0.1)


async def quiet(f, enabled=False):
    f.tx, f.en = False, enabled
    f.status()
    await S(0.1)


async def contact(f, st):
    """Work the station up to its RRR."""
    f.dec(f"CQ {DX}")
    await S(0.1)
    await st.act("answer", DX)
    await send(f, f"<{DX}> K3CPK FM19")
    assert st.stage == "calling"
    await quiet(f, True)
    f.dec(f"K3CPK <{DX}> -09", ago=0)
    await S(0.1)
    assert st.stage == "answered"
    await send(f, f"<{DX}> K3CPK R-10")
    await quiet(f, True)
    f.dec(RRR, ago=0)
    await S(0.1)


def logged(f):
    f.raw(12, fake.t(f"<call:{len(DX)}>{DX} <mode:3>FT8 <band:3>40m <EOR>"))


def card(st):
    shown = st.snapshot()
    return shown["stage"], [line["text"] for line in shown["qso"]]


async def sent_again():
    """It missed our 73 and repeats RRR, so WSJT-X turns Tx back on to send another."""
    f, st = await rig.rig()
    await contact(f, st)
    await send(f, LAST, enabled=False)
    logged(f)
    await quiet(f)
    assert st.stage == "logged"
    f.dec(RRR, ago=0)
    await quiet(f, True)
    assert st.stage == "logged", "the card changed before the 73 went out"
    await send(f, LAST)
    assert st.stage == "logged" and card(st)[1][-2:] == [RRR, LAST], card(st)


async def name_cleared():
    """WSJT-X can clear the DX call when it logs, and name the station again for the 73."""
    for in_log, stage in ((True, "logged"), (False, "answered")):
        f, st = await rig.rig()
        await contact(f, st)
        if in_log:
            logged(f)
            await S(0.1)
        f.dx = ""
        await quiet(f)
        f.dx = DX
        await send(f, LAST)
        assert card(st) == (stage, [RRR, LAST]), card(st)


async def new_call():
    """Calling a logged station afresh, or calling CQ after it, still starts a new card."""
    f, st = await rig.rig()
    await contact(f, st)
    await send(f, LAST, enabled=False)
    logged(f)
    await quiet(f)
    f.dec(f"CQ {DX}", ago=0)
    await quiet(f, True)
    assert st.stage == "calling"
    await send(f, f"<{DX}> K3CPK FM19")
    assert card(st) == ("calling", [f"<{DX}> K3CPK FM19"]), card(st)
    await quiet(f)
    await send(f, "CQ K3CPK FM19")
    assert card(st) == ("calling", ["CQ K3CPK FM19"]), card(st)


async def main():
    for test in (sent_again, name_cleared, new_call):
        await asyncio.wait_for(test(), 30)
        print("ok", test.__name__)


asyncio.run(main())
print("CARD AFTER 73 OK")
