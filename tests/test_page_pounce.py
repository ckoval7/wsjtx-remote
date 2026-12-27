# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""The phone page while following a hard-to-get station."""
import asyncio
import pathlib
import tempfile

import fake
import helper
from aiohttp import web
from playwright.async_api import async_playwright

nap = asyncio.sleep


async def main():
    s = fake.sock(0)
    f = fake.Fake(s.getsockname()[1])
    app = helper.make_app(s, lambda: f, pathlib.Path(tempfile.mkdtemp()) / "p.json")
    r = web.AppRunner(app)
    await r.setup()
    port = fake.free_port()
    await web.TCPSite(r, "127.0.0.1", port).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 800})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(f"http://127.0.0.1:{port}/")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        f.status()
        for message, snr in (("CQ VP8LP GD18", -14), ("CQ KB8U EN71", 2), ("K1ABC V5/HB9SHD RR73", -9)):
            f.dec(message, snr)
        await nap(1.2)
        await pg.screenshot(path=fake.OUT + "/list.png")
        height = lambda: pg.evaluate("document.querySelector('#hunt').getBoundingClientRect().height")

        # A station we called that went to someone else.
        await pg.click("#cqs button:has-text('VP8LP')")
        f.dec("W1AW VP8LP -10", -14, ago=0)
        await pg.click("#keep-after")
        await pg.wait_for_selector('#hunt-title:text-is("Waiting for VP8LP")')
        await nap(0.8)
        assert not f.en and not await pg.is_visible("#card")
        await pg.click("#unhunt")
        await nap(0.5)
        assert not await pg.is_visible("#card")

        # By callsign, for a station that isn't on the list.
        await pg.fill("#hunt-call", "3y0j")
        await pg.press("#hunt-call", "Enter")
        await pg.wait_for_selector('#hunt-title:text-is("Waiting for 3Y0J")')
        assert "Not heard yet" in await pg.inner_text("#hunt-status")
        assert not await pg.is_visible("#hunt-form")
        heights = [await height()]
        f.dec("KT4GH 3Y0J JD15", -15, ago=30)
        await pg.wait_for_selector("""#hunt-status:text-is("It's calling KT4GH \u00b7 -15 dB")""")
        f.dec("W6NJB 3Y0J JD15", -15, ago=15)
        await pg.wait_for_selector("""#hunt-status:text-is("It's calling W6NJB, no answer")""")
        await pg.wait_for_selector('#hunt-title:text-is("Calling 3Y0J")')
        await pg.evaluate("document.body.style.fontFamily = 'DejaVu Sans'")  # wide, as on GitHub's machines
        assert await pg.evaluate("(p => p.scrollWidth <= p.clientWidth)(document.querySelector('#hunt-status'))")
        await pg.evaluate("document.body.style.fontFamily = ''")
        await pg.screenshot(path=fake.OUT + "/trying.png")
        f.dec("W1AW 3Y0J -10", -17)
        await pg.wait_for_selector('#hunt-status:has-text("Working W1AW")')
        await pg.screenshot(path=fake.OUT + "/waiting.png")
        heights.append(await height())
        f.dec("W1AW 3Y0J RRR", -16, ago=-15)
        await pg.wait_for_selector('#hunt-title:text-is("Calling 3Y0J")')
        f.tx, f.msg = True, "3Y0J K3CPK FM19"
        f.status()
        await pg.wait_for_selector('#hunt-lines .sent:has-text("FM19")')
        await pg.screenshot(path=fake.OUT + "/calling.png")
        assert not await pg.is_visible("#card")
        heights.append(await height())
        assert len(set(heights)) == 1, heights
        f.tx = False
        f.status()
        f.dec("K3CPK 3Y0J -19", -16, ago=-45)
        await pg.wait_for_selector('#card-title:text-is("3Y0J answered you")')
        assert not await pg.is_visible("#hunt") and f.en
        await pg.screenshot(path=fake.OUT + "/answered.png")
        await pg.click("#halt")
        await pg.wait_for_selector("#hunt-form", state="visible")

        # From the list, and giving up.
        f.dec("CQ KB8U EN71", 2)
        await nap(1.5)
        await pg.click('[data-call="KB8U"] .pounce')
        await pg.wait_for_selector('#hunt-title:text-is("Calling KB8U")')
        assert f.en and f.dx == "KB8U" and not await pg.locator('#cqs [data-call="KB8U"]').count()
        await pg.click("#unhunt")
        await pg.wait_for_selector("#hunt", state="hidden")
        await nap(0.3)
        assert not f.en
        assert not errs, errs
        print("POUNCE PAGE OK", fake.OUT)
        await b.close()
    await r.cleanup()


asyncio.run(main())
