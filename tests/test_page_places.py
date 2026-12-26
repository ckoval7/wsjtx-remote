# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import asyncio
import tempfile
import pathlib

import helper
from aiohttp import web
from playwright.async_api import async_playwright


async def main():
    s = fake.sock(0)
    f = fake.Fake(s.getsockname()[1])
    app = helper.make_app(s, lambda: f, pathlib.Path(tempfile.mkdtemp()) / "p.json")
    r = web.AppRunner(app)
    await r.setup()
    await web.TCPSite(r, "127.0.0.1", 18081).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 800})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        await pg.goto("http://127.0.0.1:18081/")
        await pg.wait_for_selector("#pair:not([hidden])")
        await pg.screenshot(path=fake.OUT + "/p.png")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        f.status()
        await asyncio.sleep(0.3)
        nap = asyncio.sleep
        for m, n in (
            ("CQ KF8CNK EN81", -1),
            ("CQ W1AW/9IN", -2),
            ("CQ JA1XYZ PM95", -12),
            ("W1ABC VP8LP RR73", -14),
            ("K1ABC DL9XX JO31", -9),
            ("CQ NF3R FN20", -4),
            ("W4ABC NF3R RR73", -4),
            ("K1ABC DL9XX RR73", -9),
            ("W1ABC VP2V/K3TRM RR73", -17),
            ("CQ TA7KB KN91", 3),
        ):
            f.dec(m, n)
        await nap(0.3)
        f.dec("K3CPK AC9HP EM69", -20)
        await nap(1.5)
        await pg.screenshot(path=fake.OUT + "/q1.png")
        rows = await pg.evaluate(
            "[...document.querySelectorAll('.stations button:not(.pounce)')].map(b=>[b.innerText,b.offsetHeight,b.querySelector('.place').scrollWidth<=b.querySelector('.place').clientWidth])"
        )
        for x in rows:
            print(x)
        assert all(h == 74 or h == 56 for _, h, _ in rows)
        T = " ".join(x[0] for x in rows)
        assert "Germany" in T and "Zambia" not in T and "PA/NJ/NY" in T
        await pg.locator("#cqs button", has_text="KF8CNK").click()
        await nap(1.2)
        await pg.screenshot(path=fake.OUT + "/q2.png")
        w = await pg.inner_text("#where")
        print(w)
        assert w == "OH/MI \u00b7 554 km \u00b7 296\u00b0"
        h = await pg.evaluate("document.querySelector('#card').offsetHeight")
        await pg.set_viewport_size({"width": 340, "height": 800})
        await nap(0.4)
        await pg.screenshot(path=fake.OUT + "/q3.png")
        await pg.set_viewport_size({"width": 390, "height": 800})
        f.dx = ""
        f.msg = "CQ K3CPK FM19"
        f.tx = True
        f.status()
        await nap(0.6)
        assert await pg.inner_text("#where") == "" and h == await pg.evaluate(
            "document.querySelector('#card').offsetHeight"
        )
        print("page errors", errs)
        assert not errs
        print("PLACES UI OK")
        await b.close()
    await r.cleanup()


asyncio.run(main())
