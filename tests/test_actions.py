# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import asyncio
import tempfile
import pathlib

import helper
from aiohttp.test_utils import TestClient, TestServer


async def main():
    s = fake.sock(0)
    port = s.getsockname()[1]
    f = fake.Fake(port)
    tok = pathlib.Path(tempfile.mkdtemp()) / "p.json"
    app = helper.make_app(s, lambda: f, tok)
    srv = TestServer(app)
    c = TestClient(srv)
    await c.start_server()
    O = {"Origin": f"http://127.0.0.1:{srv.port}"}
    st = app[helper.STATION]
    P = app[helper.PAIRING]

    async def ws():
        return await c.ws_connect("/ws", headers=O)

    # auth
    w = await ws()
    m = await w.receive()
    assert w.close_code == 4401, m
    assert (await c.post("/pair", json={"code": P.code})).status == 403
    assert (await c.post("/pair", json={"code": P.code}, headers={"Origin": "http://evil"})).status == 403
    old = P.code
    for _ in range(5):
        assert (await c.post("/pair", json={"code": "x"}, headers=O)).status == 403
    assert P.code != old
    assert (await c.post("/pair", data="[]", headers=O)).status == 400
    r = await c.post("/pair", json={"code": P.code}, headers=O)
    assert r.status == 200
    c.session.cookie_jar.update_cookies({"wsjtx_remote": r.cookies["wsjtx_remote"].value}, srv.make_url("/"))
    assert r.cookies["wsjtx_remote"]["httponly"]
    for u in ("/static/../helper.py", "/static/%2e%2e/helper.py"):
        assert (await c.get(u)).status in (403, 404)
    w = await ws()

    async def do(a, arg=""):
        await w.send_json({"action": a, "argument": arg})
        while True:
            m = await w.receive_json(timeout=9)
            if m["type"] == "result":
                return m["ok"], m["text"]

    assert (await w.receive_json())["connected"] is False
    print(await do("cq"))
    f.status()
    await asyncio.sleep(0.2)
    s.close  # noqa
    f.raw(2, b"\1")
    f.sock.sendto(b"junk", f.to)
    f.dec("CQ POTA K4CAE EM94                    ? a1", -1)
    f.dec("K3CPK AC9HP EM69", -20)
    f.dec("<W1AW/8OH> W4GGJ EL87")
    f.dec("CQ K8KK EN81", 3)
    await asyncio.sleep(1.3)
    snap = st.snapshot()
    assert [x["call"] for x in snap["stations"]] == ["K8KK", "K4CAE", "AC9HP"], snap["stations"]
    assert snap["stations"][1]["message"] == "CQ POTA K4CAE EM94"
    r = await do("answer", "K4CAE")
    assert r[0] and st.phone_started_tx and f.en, r
    f.dec("AC2BI K4CAE R+08")
    await asyncio.sleep(0.2)
    assert st.notice == "K4CAE is working AC2BI"
    r = await do("band", "20m")
    assert not r[0]
    r = await do("halt")
    assert r == (True, "Transmit is off") and not f.en
    await asyncio.sleep(0.1)
    assert not st.phone_started_tx
    r = await do("answer", "AC9HP")
    assert r[0] and f.en, r  # caller: needs button press
    f.dec("K3CPK AC9HP R-05")
    await asyncio.sleep(0.2)
    assert st.qso[-1]["text"].endswith("R-05")
    await do("halt")
    r = await do("cq")
    assert r[0] and f.en
    await do("halt")
    r = await do("band", "20m")
    assert r[0]
    r = await do("answer", "K8KK")
    assert not r[0]
    r = await do("band", "20m")
    print(r)
    assert not r[0]
    # replies
    f.dx = ""
    f.msg = ""
    f.status()
    st.alerted.clear()
    f.dec("CQ KB8U EN71")
    await asyncio.sleep(0.1)
    await do("answer", "KB8U")
    assert st.snapshot()["stage"] == "calling"
    f.dec("K3CPK KB8U +01")
    await asyncio.sleep(1.2)
    sn = st.snapshot()
    assert (
        sn["stage"] == "answered"
        and st.alert["kind"] == "answered"
        and all(x["call"] != "KB8U" for x in sn["stations"])
    )
    f.dec("K3CPK KB8U RR73")
    await asyncio.sleep(1.2)
    assert "KB8U" not in st.heard and len(st.qso) == 2
    f.raw(12, fake.t("<call:4>KB8U <band:3>40m <EOR>"))
    await asyncio.sleep(0.2)
    assert st.snapshot()["stage"] == "logged" and st.alert["kind"] == "logged"
    await do("halt")
    # CQ answered, decode arriving before the status that names the station
    r = await do("cq")
    f.tx = True
    f.status()
    await asyncio.sleep(0.1)
    assert st.stage == "calling"
    f.tx = False
    f.dec("K3CPK KB2ELA -09")
    await asyncio.sleep(0.1)
    a = st.alert
    assert a["call"] == "KB2ELA"
    f.dx = "KB2ELA"
    f.status()
    await asyncio.sleep(0.2)
    assert st.stage == "answered" and st.qso[-1]["text"] == "K3CPK KB2ELA -09" and st.alert is a
    await do("halt")
    f.msg = ""
    f.dx = ""
    f.status()
    # stop during a slow action must win
    f.slow = 0.8
    await w.send_json({"action": "cq"})
    await asyncio.sleep(1)
    await w.send_json({"action": "halt"})
    await asyncio.sleep(3)
    assert not f.en, "halt lost the race"
    f.slow = 0
    while True:
        try:
            m = await w.receive_json(timeout=0.5)
        except asyncio.TimeoutError:
            break
    # bad input
    for b in (
        "x",
        "[]",
        '{"action":"rm"}',
        '{"action":"band","argument":"9m"}',
        '{"action":"answer","argument":5}',
    ):
        await w.send_str(b)
    f.logwin = True
    await asyncio.sleep(2)
    assert f.accepted == 1 and st.logged[0]["call"] == "KF8CNK"
    # abandoned
    st.ABANDONED_AFTER = 1
    r = await do("cq")
    assert f.en
    await w.close()
    await asyncio.sleep(2.6)
    assert not f.en, "not stopped"
    # desktop-started tx is left alone
    f.en = True
    f.status()
    await asyncio.sleep(2.5)
    assert f.en
    # shutdown stops phone tx
    f.en = False
    f.status()
    w = await ws()
    await asyncio.sleep(0.1)
    r = await do("cq")
    assert f.en, r
    await c.close()
    await asyncio.sleep(0.2)
    assert not f.en
    print("ALL OK")


asyncio.run(main())
