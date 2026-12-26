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
    await web.TCPSite(r, "127.0.0.1", 18079).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 800})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        await pg.goto("http://127.0.0.1:18079/")
        await pg.wait_for_selector("#pair:not([hidden])")
        await pg.screenshot(path=fake.OUT + "/p.png")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        f.status()
        await asyncio.sleep(0.3)
        nap = asyncio.sleep
        f.dec("CQ N8DBS EN90", -9)
        f.dec("CQ W1AW/9IN", -3)
        await nap(0.6)
        await pg.locator("#cqs button", has_text="N8DBS").click()
        await nap(0.5)
        f.dec("K3CPK N8DBS R-09", -9)
        f.tx = True
        f.msg = "N8DBS K3CPK RR73"
        f.status()
        f.raw(12, fake.t("<call:5>N8DBS <band:3>40m <mode:3>FT8 <EOR>"))
        await nap(0.2)
        f.en = f.tx = False
        f.prog = 0
        f.status()
        await nap(1.5)
        await pg.locator("#cqs button", has_text="W1AW").click()
        await nap(0.5)
        f.dec("K3CPK N8DBS R-09", -9)
        await nap(1.5)
        await pg.screenshot(path=fake.OUT + "/r1.png")
        await pg.locator("#me button", has_text="N8DBS").click()
        await nap(0.8)
        await pg.screenshot(path=fake.OUT + "/r2.png")
        assert f.next == "RR73"
        f.tx = True
        f.msg = "N8DBS K3CPK RR73"
        f.logwin = True
        f.logdx = "N8DBS"
        f.status()
        await nap(1.9)
        await pg.screenshot(path=fake.OUT + "/r3.png")
        assert f.cancelled == 1
        print("page errors", errs)
        assert not errs
        print("RESEND UI OK")
        await b.close()
    await r.cleanup()


asyncio.run(main())
