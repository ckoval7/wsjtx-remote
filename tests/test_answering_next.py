# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import asyncio

from rig import S, rig


async def contact(f, st):
    """KB8U answered, now sending 73."""
    f.dec("CQ KB8U EN71")
    await S(0.1)
    await st.act("answer", "KB8U")
    f.dec("K3CPK KB8U +01")
    await S(0.1)
    f.dec("K3CPK AC9HP EM69", -20)
    await S(1.1)
    assert st.stage == "answered" and [d["call"] for d in st.snapshot()["stations"]] == [
        "AC9HP"
    ], st.snapshot()


async def finish(f, st):
    f.dec("K3CPK KB8U RR73")
    f.en = False
    f.tx = True
    f.msg = "KB8U K3CPK 73"
    f.status()
    f.logwin = False
    f.raw(12, fake.t("<call:4>KB8U <EOR>"))
    await S(0.4)
    assert f.dx == "KB8U", "dropped before 73 ended"
    f.tx = False
    f.status()


async def lined_up():
    f, st = await rig()
    await contact(f, st)
    n = f.got.count(4)
    print(await st.act("answer", "AC9HP"))
    assert f.got.count(4) == n and st.snapshot()["next"] == "AC9HP" and f.dx == "KB8U"
    print(await st.act("answer", "AC9HP"))
    assert st.next_call == ""
    await st.act("answer", "AC9HP")
    await finish(f, st)
    await S(1.5)
    assert (
        f.dx == "AC9HP" and f.en and st.next_call == "" and st.phone_started_tx and st.stage in ("answered",)
    ), (f.dx, f.en, st.stage)


async def not_lined_up():
    f, st = await rig()
    await contact(f, st)
    await finish(f, st)
    await S(1)
    assert f.dx == "KB8U" and not f.en and st.alert["kind"] == "waiting" and st.alert["call"] == "AC9HP"
    f.stubborn = True
    print(await st.act("answer", "AC9HP"))
    assert f.dx == "AC9HP" and f.en and f.cqsel == 1


async def left():
    f, st = await rig()
    await contact(f, st)
    await st.act("answer", "AC9HP")
    f.dec("W9US AC9HP EM69")
    await S(0.5)
    assert st.next_call == "" and "no longer" in st.notice and f.dx == "KB8U" and f.en


async def stopped():
    f, st = await rig()
    await contact(f, st)
    await st.act("answer", "AC9HP")
    await st.act("halt", "")
    await S(1.5)
    assert f.dx == "KB8U" and not f.en


async def nophone():
    f, st = await rig()
    await contact(f, st)
    await st.act("answer", "AC9HP")
    st.phone_left()
    await finish(f, st)
    await S(1.5)
    assert f.dx == "KB8U" and not f.en


async def chasing():
    f, st = await rig()
    f.dec("CQ KB8U EN71")
    f.dec("K3CPK AC9HP EM69")
    await S(0.1)
    await st.act("answer", "KB8U")
    await S(0.1)
    print(await st.act("answer", "AC9HP"))
    assert f.dx == "AC9HP" and f.en and 8 in f.got


async def cq_again():
    f, st = await rig()
    await contact(f, st)
    await finish(f, st)
    await S(0.2)
    await st.act("cq", "")
    await S(0.2)
    assert st.stage == "calling", st.stage
    f.dec("K3CPK W9US EN52")
    await S(0.1)
    print(await st.act("answer", "W9US"))
    assert f.dx == "W9US" and f.en and st.next_call == ""


async def rr73():
    f, st = await rig()
    f.dec("K1ABC 3Y0J RR73", -15)
    f.dec("<...> V5/HB9SHD RR73", -9)
    f.dec("K1ABC W9XYZ R-05")
    f.dec("W9XYZ K1ABC 73")
    f.dec("K3CPK N4DX RR73")
    await S(1.2)
    assert [d["call"] for d in st.snapshot()["stations"]] == ["V5/HB9SHD", "3Y0J"], st.snapshot()["stations"]
    print(await st.act("answer", "3Y0J"))
    assert f.dx == "3Y0J" and f.en and 8 not in f.got
    f.dec("W1AW 3Y0J -10")
    await S(1.1)
    assert "is working W1AW" in st.snapshot()["notice"]
    f.dec("W1AW 3Y0J RR73")
    await S(1.1)
    assert st.snapshot()["notice"] == "" and "3Y0J" not in str(st.snapshot()["stations"])
    f.en = f.tx = False
    f.status()
    await S(0.2)
    assert "3Y0J" in [d["call"] for d in st.snapshot()["stations"]]


async def rr73_next():
    f, st = await rig()
    await contact(f, st)
    f.dec("W1AW 3Y0J RR73")
    await S(0.1)
    print(await st.act("answer", "3Y0J"))
    await finish(f, st)
    await S(1.2)
    assert f.dx == "3Y0J" and f.en


async def main():
    r = await asyncio.gather(
        *(x() for x in (lined_up, not_lined_up, left, stopped, nophone, chasing, cq_again, rr73, rr73_next)),
        return_exceptions=True
    )
    import traceback

    for x in r:
        if x:
            traceback.print_exception(x)
    assert not any(r), "NEXT FAILED"
    print("NEXT OK")


asyncio.run(main())
