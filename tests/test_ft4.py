# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Callsigns age by the period of the mode in use: 15 s in FT8, 7.5 s in FT4."""
import asyncio
import pathlib
import tempfile
import time
import types

import fake
import helper
import station
from aiohttp import web
from playwright.async_api import async_playwright


def how_long_listed(mode, message):
    """Seconds a station stays on the list after it is heard once, while the band stays busy."""
    clock = [1_800_000_000.0]
    station.time = types.SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[0])
    st = station.Station(None, None)
    st.status = {"mode": mode, "my_call": "K3CPK", "dx_call": "", "tx_enabled": False, "transmitting": False}
    period = station.wsjtx.period_seconds(mode)

    def dec(text):
        st.on_decode({"new": True, "message": text, "snr": 0, "time_ms": 0, "offset": 900, "raw": b""})

    clock[0] += 0.8 * period
    heard = clock[0]
    dec(message)
    while True:
        clock[0] += 0.5
        st.refresh_list()
        if not any(d["call"] == "K8KK" for d in st.listed) and clock[0] - heard > 1:
            station.time = time
            return clock[0] - heard
        if (clock[0] - heard) % period == 0:
            dec("CQ N8SY EN80")


async def turns():
    """The page must dim a station while it sends, in either FT4 period."""
    s = fake.sock(0)
    f = fake.Fake(s.getsockname()[1])
    f.mode = "FT4"
    app = helper.make_app(s, lambda: f, pathlib.Path(tempfile.mkdtemp()) / "p.json")
    r = web.AppRunner(app)
    await r.setup()
    port = fake.free_port()
    await web.TCPSite(r, "127.0.0.1", port).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 800})
        await pg.goto(f"http://127.0.0.1:{port}/")
        await pg.wait_for_selector("#pair:not([hidden])")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        f.status()
        await asyncio.sleep(0.3)
        f.now = time.time()
        f.dec("CQ K8KK EN81", ago=0)
        f.dec("CQ KZ7Y EL95", ago=7.5)
        f.dec("K3CPK AC9HP EM69", ago=7.5)
        for row in ("#cqs [data-call=K8KK]", "#cqs [data-call=KZ7Y]", "#me [data-call=AC9HP]"):
            await pg.wait_for_selector(row)
        for after in range(3):
            # Look in the middle of a period. The page works a second ahead.
            start = (f.now // 7.5 + after) * 7.5 + 3
            # The clock only matters for the turn, so move the page's rather than wait.
            waiting = await pg.evaluate(
                """(at) => { const real = Date.now; Date.now = () => (at - clockSkew) * 1000;
                    showTurns(); Date.now = real;
                    return ["K8KK", "KZ7Y"].map((call) => document.querySelector(
                        `#cqs [data-call="${call}"] button`).classList.contains("waiting")); }""", start)
            assert waiting == ([True, False] if after % 2 == 0 else [False, True]), (after, waiting)
        # A caller's age shows after 10 s in FT4, in steps of 5.
        for age, text in ((9, "Tap to answer"), (17, "Tap to answer \u00b7 15 s ago")):
            shown = await pg.evaluate(
                """(age) => { const real = Date.now, me = state.stations.find((d) => d.to_me);
                    Date.now = () => (me.at + age - clockSkew) * 1000;
                    const text = invite(me); Date.now = real; return text; }""", age)
            assert shown == text, shown
        await b.close()
    await r.cleanup()


for message in ("CQ K8KK EN81", "K3CPK K8KK EN81"):
    ft8, ft4 = how_long_listed("FT8", message), how_long_listed("FT4", message)
    print(message, ft8, ft4)
    assert abs(ft8 - 2 * ft4) <= 1.5, (message, ft8, ft4)
asyncio.run(turns())
print("FT4 OK")
