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
    await web.TCPSite(r, "127.0.0.1", 18073).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 800})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        await pg.goto("http://127.0.0.1:18073/")
        await pg.wait_for_selector("#pair:not([hidden])")
        await pg.screenshot(path=fake.OUT + "/p.png")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        f.status()
        await asyncio.sleep(0.3)
        for m, n in (
            ("CQ POTA K4CAE EM94", -1),
            ("CQ W1AW/8OH", -2),
            ("CQ KC5RCT EM34", -12),
            ("CQ <img src=x>", -3),
        ):
            f.dec(m, n)
        f.dec("CQ K8KK EN81", 3, ago=0)
        f.dec("W1ABC VP8LP RR73", -14, ago=0)
        f.dec("CQ KZ7Y EL95", -11, ago=0)
        f.dec("K3CPK AC9HP EM69", -20)
        await asyncio.sleep(1.5)
        await pg.screenshot(path=fake.OUT + "/2.png")
        bx = await pg.locator("text=W1AW/8OH").first.bounding_box()
        L = pg.locator("#cqs li")
        n = await L.count()
        await pg.mouse.move(bx["x"] + 5, bx["y"] + 5)
        await pg.mouse.down()
        f.dec("CQ N8SY EN80", 9)
        await asyncio.sleep(1.4)
        assert await L.count() == n
        await pg.mouse.move(5, 300)
        await pg.mouse.up()
        await asyncio.sleep(0.6)
        assert await L.count() == n + 1
        await pg.click("text=K4CAE")
        await pg.wait_for_selector('#result:has-text("Calling")')
        await asyncio.sleep(0.6)
        Y = []
        top = lambda: pg.evaluate("document.querySelector('#card').getBoundingClientRect().height")
        Y.append(await top())
        f.tx = True
        f.msg = "K4CAE K3CPK FM19"
        f.status()
        await asyncio.sleep(0.1)
        f.tx = False
        f.status()
        await asyncio.sleep(0.1)
        f.dec("W1AW K4CAE -10")
        await asyncio.sleep(0.5)
        Y.append(await top())
        await pg.screenshot(path=fake.OUT + "/4.png")
        f.dec("K3CPK K4CAE -07")
        await asyncio.sleep(2.3)
        Y.append(await top())
        print("card heights", Y)
        assert max(Y) - min(Y) < 1
        await pg.locator("#me button").click()
        await asyncio.sleep(0.5)
        await pg.screenshot(path=fake.OUT + "/1.png")
        await pg.locator("#me button").click()
        await asyncio.sleep(0.3)
        f.logwin = True
        f.tx = True
        f.msg = "K4CAE K3CPK R-01"
        f.status()
        await asyncio.sleep(2)
        await pg.screenshot(path=fake.OUT + "/3.png")
        f.en = f.tx = False
        f.status()
        f.raw(
            12,
            fake.t(
                "<call:5>K4CAE <band:3>40m <mode:3>FT8 <rst_sent:3>-01 <rst_rcvd:3>-07 <time_off:6>031500 <EOR>"
            ),
        )
        await asyncio.sleep(2.2)
        await pg.screenshot(path=fake.OUT + "/3.png")
        await pg.click("#halt")
        await asyncio.sleep(0.5)
        print(await pg.text_content("#result"), f.en)
        await pg.select_option("#band", "20m")
        await asyncio.sleep(0.6)
        print(await pg.text_content("#freq"), await pg.text_content("#result"))
        assert not errs, errs
        await b.close()
    await r.cleanup()


asyncio.run(main())
