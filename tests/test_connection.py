# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""A phone on bad Wi-Fi: it has to recover by itself, never look live when it isn't, and Stop has to work."""

import asyncio
import logging
import pathlib
import tempfile
import time

import fake
import helper
import relay
import wsjtx
from aiohttp import web
from playwright.async_api import async_playwright

lines = []


class Lines(logging.Handler):
    def emit(self, record):
        lines.append(record.getMessage())


logging.basicConfig(level=logging.INFO, handlers=[Lines()])


class WiFi:
    """Sits between the phone and the helper, and can lose everything without closing anything."""

    def __init__(self, port, to):
        self.port, self.to, self.links, self.blocked = port, to, [], False

    async def start(self):
        self.server = await asyncio.start_server(self.link, "127.0.0.1", self.port)

    async def link(self, phone_in, phone_out):
        if self.blocked:
            phone_out.transport.abort()
            return
        pc_in, pc_out = await asyncio.open_connection("127.0.0.1", self.to)
        link = {"dead": False, "ends": (phone_out, pc_out)}
        self.links.append(link)

        async def carry(source, target):
            try:
                while data := await source.read(65536):
                    if not link["dead"]:
                        target.write(data)
                if not link["dead"]:
                    target.close()
            except ConnectionError:
                target.transport.abort()

        await asyncio.gather(carry(phone_in, pc_out), carry(pc_in, phone_out))

    def go_dead(self):
        for link in self.links:
            link["dead"] = True

    def cut(self):
        for link in self.links:
            for end in link["ends"]:
                end.transport.abort()


async def until(test, seconds, what):
    start = time.monotonic()
    while not await test():
        assert time.monotonic() - start < seconds, f"{what}: not within {seconds} s"
        await asyncio.sleep(0.05)
    print(f"{what}: {time.monotonic() - start:.1f} s")


async def page_recovers():
    port, front = fake.free_port(), fake.free_port()
    sock = fake.sock(0)
    rig = fake.Fake(sock.getsockname()[1])
    app = helper.make_app(sock, lambda: rig, pathlib.Path(tempfile.mkdtemp()) / "p.json")
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    wifi = WiFi(front, port)
    await wifi.start()
    station = app[helper.STATION]
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        page = await browser.new_page(viewport={"width": 390, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"http://127.0.0.1:{front}/")
        await page.fill("#code", app[helper.PAIRING].code)
        await page.click("#pair button")
        await page.wait_for_selector("#main:not([hidden])")
        rig.status()
        radio = lambda: page.inner_text("#radio")
        frequency = lambda: page.inner_text("#freq")

        async def receiving():
            return await radio() == "Receiving"

        await until(receiving, 3, "first connection")

        # A short drop: the controls go dead, the list stays, and it is back within a moment
        wifi.blocked = True
        wifi.cut()

        async def reconnecting():
            return await radio() == "Reconnecting"

        await until(reconnecting, 1, "a cut shows")
        assert await page.is_disabled("#cq") and await page.is_hidden("#banner")
        assert await frequency() == "7.074"
        wifi.blocked = False
        await until(receiving, 2, "back after a cut")
        assert not await page.is_disabled("#cq")

        # A longer one says so
        wifi.blocked = True
        wifi.cut()
        await until(lambda: page.is_visible("#banner"), 4, "a longer cut is announced")
        wifi.blocked = False
        await until(receiving, 3, "back after a longer cut")

        # The Wi-Fi swallows everything, and nobody is told
        wifi.go_dead()
        rig.freq = 14074000
        rig.status()

        async def moved():
            return await frequency() == "14.074"

        await until(moved, 16, "back after a silent loss")

        # Stop, pressed just as that happens
        rig.en = True
        rig.status()

        async def armed():
            return await radio() == "Tx ready"

        await until(armed, 2, "Tx on")
        wifi.go_dead()
        await page.click("#halt")

        async def halted():
            return not rig.en

        await until(halted, 8, "Stop got through")

        async def told():
            return await page.inner_text("#result") == "Transmit is off"

        await until(told, 3, "Stop confirmed")

        # Stop, pressed while there is no connection at all
        rig.en = True
        rig.status()
        await until(armed, 2, "Tx on again")
        wifi.blocked = True
        wifi.cut()
        await until(reconnecting, 1, "cut")
        await page.click("#halt")
        await asyncio.sleep(1)
        assert rig.en
        wifi.blocked = False
        await until(halted, 4, "Stop got through after the cut")

        # A fault while working out what to show must not leave the page showing old news
        good, station.snapshot = station.snapshot, lambda: 1 / 0
        station.changed.set()
        await asyncio.sleep(0.5)
        station.snapshot = good
        rig.freq = 21074000
        rig.status()

        async def moved_again():
            return await frequency() == "21.074"

        await until(moved_again, 3, "updates go on after a fault")
        assert not errors, errors
        await browser.close()
    wifi.server.close()
    await runner.cleanup()
    text = "\n".join(lines)
    print(*[x for x in lines if "Mozilla" not in x], sep="\n")
    for part in ("connected (1 now)", "It says: 'closed with code 1006, page showing'",
                 "It says: 'heard nothing for 12 s, page showing'", "It says: 'no answer to Stop, page showing'",
                 "broadcast failed", "disconnected after"):
        assert part in text, part


async def frozen_windows():
    """Another program has frozen, so Windows doesn't answer. Nothing may be pressed later on."""
    import screen
    from rig import rig as make_rig

    rig, station = await make_rig()
    for task in station.tasks:
        task.cancel()
    pressed = []

    class Slow(screen.Screen):
        def __init__(self):
            self.controls = {}

        def find_controls(self):
            time.sleep(1.5)
            self.controls = {"autoButton": 1, "txb6": 1}

        def invoke(self, control):
            pressed.append(control)

    station.make_screen, station.screen, station.SCREEN_LIMIT = Slow, None, 0.5
    try:
        await station.act("cq", "")
        raise AssertionError("it didn't give up")
    except helper.Refused as error:
        print(error)
    start = time.monotonic()
    assert await station.act("halt", "") == "Transmit is off"
    assert time.monotonic() - start < 0.5
    await asyncio.sleep(2)
    assert not pressed and not station.action_lock.locked()


def echoes():
    """GridTracker set to forward everything to this very port."""
    r = relay.Relay(fake.free_port())
    sent = []
    r.send = lambda data, addr: sent.append(addr)
    status = wsjtx.build(2, wsjtx.STATUS, "WSJT-X")
    real, tracker = ("127.0.0.1", 5000), ("127.0.0.1", 6000)
    assert r.pass_on(status, real)
    assert not r.pass_on(status, tracker) and len(sent) == 1
    r.pass_back(wsjtx.build(2, wsjtx.HALT_TX, "WSJT-X"), tracker)
    assert sent[-1] == real
    assert r.pass_on(wsjtx.build(2, wsjtx.CLOSE, "WSJT-X"), real)
    restarted = ("127.0.0.1", 5001)
    assert r.pass_on(status, restarted)
    r.heard["WSJT-X"] -= relay.SILENT  # it crashed, so it never said goodbye
    assert r.pass_on(status, real)
    r.close()


echoes()
asyncio.run(frozen_windows())
asyncio.run(page_recovers())
print("CONNECTION OK")
