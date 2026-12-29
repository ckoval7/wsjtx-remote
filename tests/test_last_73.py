# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""The last 73 must name the station we worked.

WSJT-X keeps the old one when only the part after the slash changes, so on 2026-12-29 a contact
with W1AW/5MS ended with a 73 to W1AW/7OR.
"""
import asyncio

import rig
import wsjtx

S = asyncio.sleep
SENT = wsjtx.FREE_TEXT


async def call(f, st, who):
    f.dec(f"CQ {who}")
    await S(0.1)
    await st.act("answer", who)
    await S(0.5)


async def another_answers():
    """We call W1AW/7OR and W1AW/5MS answers, as it did on the air."""
    f, st = await rig.rig()
    await call(f, st, "W1AW/7OR")
    assert f.tx5 == "W1AW/7OR <K3CPK> 73" and SENT not in f.got
    f.dec("K3CPK W1AW/5MS +07", ago=0)
    f.answered_by("W1AW/5MS")
    assert f.tx5 == "W1AW/7OR <K3CPK> 73", "the simulator should keep the old one, as WSJT-X does"
    await S(0.5)
    assert f.tx5 == "W1AW/5MS <K3CPK> 73" and f.en and f.got.count(SENT) == 1
    await st.act("halt", "")
    await call(f, st, "W1AW/7OR")  # and back again
    assert f.tx5 == "W1AW/7OR <K3CPK> 73" and f.got.count(SENT) == 2


async def after_a_gap():
    """WSJT-X can clear the DX call between two contacts and still keep the old 73."""
    f, st = await rig.rig()
    await call(f, st, "W1AW/7OR")
    f.dx, f.en = "", False
    f.status()
    await S(0.3)
    await call(f, st, "W1AW/0NE")
    assert f.tx5 == "W1AW/0NE <K3CPK> 73"


async def unreadable():
    """Without a look at the screen, still correct it."""
    f, st = await rig.rig()
    f.locked = True
    await call(f, st, "W1AW/7OR")
    await call(f, st, "W1AW")
    assert f.tx5 == "W1AW K3CPK 73"


async def own_words():
    """The operator can type a message of their own in Tx 5, and freeze it. Leave that alone."""
    f, st = await rig.rig()
    await call(f, st, "W1AW/7OR")
    f.tx5 = "TNX 5W WIRE 73"
    await call(f, st, "W1AW/5MS")
    assert f.tx5 == "TNX 5W WIRE 73" and SENT not in f.got


async def ordinary():
    """Other callsigns need no help."""
    f, st = await rig.rig()
    for who in ("KB8U", "W9US", "KH6/W9US", "N1AA/P"):
        await call(f, st, who)
    assert f.tx5 == "N1AA/P K3CPK 73"
    assert f.got.count(SENT) == 1, "only W9US to KH6/W9US keeps the old 73"


def texts():
    for my_call, who, text in (("K3CPK", "KB8U", "KB8U K3CPK 73"),
                               ("K3CPK", "W1AW/7OR", "W1AW/7OR <K3CPK> 73"),
                               ("KH6/K3CPK", "KB8U", "<KB8U> KH6/K3CPK 73"),
                               ("KH6/K3CPK", "W1AW/7OR", "W1AW K3CPK 73")):
        assert wsjtx.last_73(my_call, who) == text


async def main():
    for test in (another_answers, after_a_gap, unreadable, own_words, ordinary):
        await asyncio.wait_for(test(), 30)
        print("ok", test.__name__)


texts()
asyncio.run(main())
print("LAST 73 OK")
