# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import sys
import asyncio
import types
import tempfile
import pathlib
import time

import numpy as np
import spectrum as sp
import helper
import station
from aiohttp import web
from playwright.async_api import async_playwright

rng = np.random.default_rng(1)


def sound(rate, secs, tones, cut=2800):
    n = int(rate * secs)
    np.arange(n) / rate
    f = np.fft.rfft(rng.normal(0, 0.01, n))
    fr = np.fft.rfftfreq(n, 1 / rate)
    f[(fr < 250) | (fr > cut)] *= 0.03
    x = np.fft.irfft(f, n)
    for hz, a in tones:
        sym = np.repeat(rng.integers(0, 8, int(secs / 0.16) + 1), int(rate * 0.16))[:n]
        x += a * np.sin(2 * np.pi * np.cumsum(hz + sym * 6.25) / rate)
    return x


def unit():
    for rate in (48000, 44100):
        w = sp.Waterfall()
        s = sp.Spectrum(rate)
        for blk in np.array_split(sound(rate, 20, [(700, 0.02), (1500, 0.02), (1560, 0.005)]), 400):
            for lv in s.feed(blk):
                w.add(lv, False)
        L = w.levels()
        assert L is not None and len(w.history()) == len(w.recent) * sp.WIDTH
        for hz in (700, 1500):
            assert L[int((hz + 20 - 200) / 6.25)] > 12, (rate, hz, L[int((hz + 20 - 200) / 6.25)])
        f, c = sp.clear_spot([], L, 50)
        assert c < 4 and all(abs(f - h) >= 60 for h in (700, 1500, 1560)) and 300 <= f < 2650, (f, c)
        assert sp.cost(1500, [], L, 50) > 15 and sp.cost(2850, [], L, 50) > 15, "edge " + str(
            sp.cost(2850, [], L, 50)
        )
        print(rate, "clear spot", f, round(c, 1), "rows", len(w.recent))
    assert sp.clear_spot([1500, 1400, 1600], None, 50)[1] == 0
    w = sp.Waterfall()
    w.add(np.zeros(sp.WIDTH), True)
    assert w.levels() is None and w.history() == bytes(sp.WIDTH)
    D = [(3, "Microphone (Webcam)"), (9, "Line (2- USB Audio CODEC )")]
    assert (
        sp.pick_device(D, "Line (2- USB Audio CODEC )") == 9 and sp.pick_device(D, "Line (2- USB Audio") == 9
    )
    for bad in ("", "TCI audio"):
        try:
            sp.pick_device(D, bad)
            assert 0
        except sp.SoundError as e:
            print(e)
    for bad in ("../../x", "WSJT-X - ../a/b"):
        try:
            sp.sound_input(bad)
            assert 0
        except sp.SoundError:
            pass


def device():
    """Run the Listener against a made-up sounddevice."""
    import os

    d = pathlib.Path(tempfile.mkdtemp())
    (d / "WSJT-X").mkdir()
    (d / "WSJT-X" / "WSJT-X.ini").write_text(
        "[Configuration]\nSoundInName=Line (USB Audio CODEC )\nAudioInputChannel=Mono\n"
    )
    os.environ["LOCALAPPDATA"] = str(d)
    calls = []

    class In:
        def __init__(s, **k):
            s.k = k
            calls.append(k)

        def __enter__(s):
            x = sound(48000, 3, [(1000, 0.05)])
            for b in np.array_split(x, 40):
                s.k["callback"](np.stack([b, b], 1), len(b), None, None)
            return s

        def __exit__(s, *a):
            calls.append("closed")

    devs = [
        dict(name="Line (USB Audio CODEC )", hostapi=0, max_input_channels=2, default_samplerate=44100.0),
        dict(name="Line (USB Audio CODEC )", hostapi=1, max_input_channels=2, default_samplerate=48000.0),
        dict(name="Speakers", hostapi=1, max_input_channels=0, default_samplerate=48000.0),
    ]
    sys.modules["sounddevice"] = types.SimpleNamespace(
        _terminate=lambda: 0,
        _initialize=lambda: 0,
        query_hostapis=lambda: [{"name": "MME"}, {"name": "Windows WASAPI"}],
        query_devices=lambda i=None: devs if i is None else devs[i],
        InputStream=In,
    )
    w = sp.Waterfall()
    said = []
    l = sp.Listener(w, lambda: "WSJT-X", lambda: False, said.append)
    import threading

    th = threading.Thread(target=l.run, daemon=True)
    th.start()
    time.sleep(2)
    t = time.time()
    l.stop()
    th.join(2)
    assert not th.is_alive() and time.time() - t < 0.5
    assert (
        calls[0]["device"] == 1
        and calls[0]["channels"] == 2
        and calls[1] == "closed"
        and said == [""]
        and len(w.recent) >= 7
    ), (calls, said, len(w.recent))
    del sys.modules["sounddevice"]
    del os.environ["LOCALAPPDATA"]


S = asyncio.sleep


async def backend():
    import tempfile

    s = fake.sock(0)
    f = fake.Fake(s.getsockname()[1])
    app = helper.make_app(s, lambda: f, pathlib.Path(tempfile.mkdtemp()) / "p.json")
    r = web.AppRunner(app)
    await r.setup()
    await web.TCPSite(r, "127.0.0.1", 18074).start()
    st = app[helper.STATION]
    st.phone_joined()  # or its transmissions count as abandoned

    async def no(*a):
        try:
            await st.act(*a)
            assert 0, a
        except station.Refused as e:
            print("  refused:", e)

    await no("tx", "1500")
    f.status()
    await S(0.1)
    await no("clear", "")
    print(await st.act("tx", "1800"))
    assert f.off["tx"] == 1800 and f.hold
    print(await st.act("rx", "777"))
    assert f.off == {"tx": 1800, "rx": 777}
    await no("tx", "100")
    await no("rx", "99999999")
    f.tx = True
    f.status()
    await S(0.1)
    await no("tx", "900")
    print(await st.act("rx", "800"))
    f.tx = False
    f.status()
    f.dec("CQ K8KK EN81", at=1800)
    f.dec("CQ KB8U EN71", at=1500)
    f.dec("W1AW 3Y0J RR73", at=1400)
    await S(0.7)
    st.auto_clear = True
    await st.act("answer", "K8KK")
    assert abs(f.off["tx"] - 1800) >= 110 and f.dx == "K8KK" and f.en, f.off
    print("auto-clear moved to", f.off)
    keep = f.off["tx"]
    await st.act("halt", "")
    await st.act("cq", "")
    assert f.off["tx"] == keep
    await st.act("halt", "")
    print(await st.act("hold", "off"))
    assert not f.hold and st.hold_tx is False
    f.hold = True
    await S(1.7)
    assert st.snapshot()["hold_tx"] is True

    def boom(*a):
        raise station.ScreenError("gone")

    real = f.hold_tx
    f.hold_tx = boom
    f.dec("CQ N8SY EN80", at=keep)
    await S(0.7)
    await st.act("answer", "N8SY")
    assert f.dx == "N8SY", "auto clear blocked the call"
    f.hold_tx = real
    await st.act("halt", "")
    # web
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        await pg.goto("http://127.0.0.1:18074/")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        await pg.click("#tune-toggle")
        await S(0.3)
        for i in range(3):
            f.dec(f"CQ K{i}AA EN80", at=[640, 1210, 2210][i])
        # a made-up band: transmissions come and go every 15 s
        A = sound(48000, 15, [(640, 0.02), (1210, 0.006), (1500, 0.03), (2210, 0.012)])
        B = sound(48000, 15, [(900, 0.01), (1500, 0.004), (1830, 0.02), (2500, 0.03)])
        spx = sp.Spectrum(48000)
        for x in (A, B, A):
            for blk in np.array_split(x, 60):
                for lv in spx.feed(blk):
                    st.waterfall.add(lv, False)
        st.sound_problem = ""
        st.changed.set()
        await S(1)
        await pg.screenshot(path=fake.OUT + "/w1.png")
        await pg.click("#clear")
        await S(0.8)
        print("clear ->", f.off["tx"], await pg.text_content("#result"))
        print("panel", await pg.evaluate("document.querySelector('#tune').offsetHeight"))
        await pg.click("#pick-rx")
        box = await pg.locator("#fall").bounding_box()
        await pg.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + 50)
        await S(0.6)
        assert 1550 <= f.off["rx"] <= 1600, f.off
        n = f.off["rx"]
        for _ in range(3):
            await pg.click('[data-step="10"]')
        await S(1)
        assert f.off["rx"] == n + 30, f.off
        await pg.fill("#hertz", "1234")
        await pg.press("#hertz", "Enter")
        await S(0.6)
        assert f.off["rx"] == 1234, f.off
        await pg.fill("#hertz", "50")
        await pg.press("#hertz", "Enter")
        await S(0.3)
        assert "Choose" in await pg.text_content("#result") and f.off["rx"] == 1234
        await pg.uncheck("#hold")
        await S(0.5)
        assert not f.hold
        await pg.check("#auto-clear")
        await pg.click("#cq")
        await S(0.8)
        assert st.auto_clear and f.en
        await pg.click("#halt")
        await S(0.5)
        await pg.screenshot(path=fake.OUT + "/w2.png")
        st.sound_problem = "No waterfall: can't find the sound input 'Line (USB Audio CODEC)'"
        st.changed.set()
        await S(0.5)
        await pg.evaluate("document.querySelector('#rows').getContext('2d').clearRect(0,0,448,120)")
        await pg.screenshot(path=fake.OUT + "/w3.png")
        m = await pg.evaluate("fetch('/manifest.webmanifest').then(r=>r.json())")
        assert m["display"] == "standalone"
        for ic in m["icons"]:
            assert await pg.evaluate("u=>fetch(u).then(r=>r.ok)", ic["src"])
        await pg.click("#tune-toggle")
        await S(0.3)
        assert not app[helper.WATCHERS]
        assert not errs, errs
        await b.close()
    await r.cleanup()
    print("TUNE OK")


unit()
device()
asyncio.run(backend())
