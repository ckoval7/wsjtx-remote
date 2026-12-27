# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import os
import asyncio
import tempfile
import pathlib
import time

D = pathlib.Path(tempfile.mkdtemp())
os.environ["LOCALAPPDATA"] = str(D)
H = D / "WSJT-X"
H.mkdir()
(D / "old logs").mkdir()
import settings
import worked
import helper
import wsjtx
from aiohttp import web
from playwright.async_api import async_playwright


def rec(c, b="40m", m="FT8", sub=""):
    f = lambda k, v: f"<{k}:{len(v)}>{v} "
    return (
        f("call", c)
        + f("gridsquare", "EN52")
        + f("mode", m)
        + (f("submode", sub) if sub else "")
        + f("band", b)
        + f("comment", "<band:3>6m x")
        + "<eor>\n"
    )


ini = '[Common]\nHighlightByMode=true\n[Configuration]\nMyCall=X\nHighlightByMode=%s\nAdifLogFile=\nSoundInName="Line (2- USB, CODEC \\xe9)"\nSupplementalHistoryFiles="../old logs/a, b.adi", ../old logs/c.adi\nSupplementalHistoryFolders\\1\\Path=../more\nSupplementalHistoryFolders\\1\\IncludeSubfolders=true\nSupplementalHistoryFolders\\size=1\n[MultiSettings]\nAdifLogFile=bad\n'


def unit():
    (H / "WSJT-X.ini").write_text(ini % "false")
    L = H / "wsjtx_log.adi"
    c = settings.read("WSJT-X")
    assert (
        settings.plain(c["SoundInName"]) == "Line (2- USB, CODEC é)"
        and settings.texts("@Invalid()") == []
        and settings.texts("") == []
    )
    w = worked.WorkedBefore()
    w.refresh("WSJT-X")
    assert "Can't find" in w.problem and not w("N9EP", 7074000, "FT8")
    L.write_text(
        "WSJT-X ADIF Export<eoh>\n" + rec("N9EP") + rec("KO1U", "20m") + rec("K1FT", "40m", "MFSK", "FT4")
    )
    (D / "old logs/a, b.adi").write_text("<EOH>" + rec("W1OLD").upper())
    (D / "old logs/c.adi").write_text(rec("W2OLD"))
    (D / "more/x").mkdir(parents=True)
    (D / "more/x/z.ADI").write_text(rec("W3OLD", "70cm"))
    w.refresh("WSJT-X")
    assert w.problem == "", w.problem
    for call, hz, mode, want in [
        ("N9EP", 7074000, "FT8", 1),
        ("N9EP", 7047500, "FT4", 1),
        ("N9EP", 14074000, "FT8", 0),
        ("N9EP/P", 7074000, "FT8", 0),
        ("KO1U", 14074000, "FT8", 1),
        ("KO1U", 7074000, "FT8", 0),
        ("W1OLD", 7074000, "FT8", 1),
        ("W2OLD", 7074000, "FT8", 1),
        ("W3OLD", 432174000, "FT8", 1),
        ("N9EP", 5000, "FT8", 0),
    ]:
        assert w(call, hz, mode) == bool(want), (call, hz, mode)
    (H / "WSJT-X.ini").write_text(ini % "true")
    w.refresh("WSJT-X")
    assert (
        w("N9EP", 7074000, "FT8")
        and not w("N9EP", 7074000, "FT4")
        and w("K1FT", 7047500, "FT4")
        and not w("K1FT", 7074000, "FT8")
    )
    w.add(wsjtx.read_adif("<call:5>AA1AA <mode:4>MFSK <submode:3>FT4 <band:3>40m <EOR>"))
    assert w("AA1AA", 7047500, "FT4")
    with L.open("a") as f:
        f.write(rec("NEW1"))
    w.refresh("WSJT-X")
    assert w("NEW1", 7074000, "FT8") and w("AA1AA", 7047500, "FT4")
    for bad in ("../x", "WSJT-X - ../../y"):
        w.refresh(bad)
        assert "still listed" in w.problem and w("NEW1", 7074000, "FT8")
    big = "".join(rec(f"K{i%10}A{chr(65+i%26)}{i}") for i in range(60000))
    t = time.time()
    n = len(worked.contacts(big))
    print(n, "contacts in", round(time.time() - t, 2), "s")
    (H / "WSJT-X.ini").write_text(ini % "false")


S = asyncio.sleep


async def page():
    s = fake.sock(0)
    f = fake.Fake(s.getsockname()[1])
    app = helper.make_app(s, lambda: f, pathlib.Path(tempfile.mkdtemp()) / "p.json")
    r = web.AppRunner(app)
    await r.setup()
    await web.TCPSite(r, "127.0.0.1", 18075).start()
    st = app[helper.STATION]
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 390, "height": 700}, device_scale_factor=2)
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        await pg.goto("http://127.0.0.1:18075/")
        await pg.fill("#code", app[helper.PAIRING].code)
        await pg.click("#pair button")
        await pg.wait_for_selector("#main:not([hidden])")
        f.status()
        await S(1.5)
        for m, n in (
            ("CQ N9EP EN52", 9),
            ("CQ K8KK EN81", 3),
            ("K1ABC W1OLD RR73", -3),
            ("CQ KO1U FN42", -7),
            ("K3CPK W2OLD FN31", -12),
        ):
            f.dec(m, n)
        await S(1.2)
        calls = lambda i: pg.eval_on_selector_all(f"#{i} b", "x=>x.map(e=>e.textContent)")
        assert await calls("cqs") == ["K8KK", "KO1U"] and await calls("me") == ["W2OLD"]
        assert "worked before" in await pg.text_content("#me small")
        assert await pg.text_content("#show-worked") == "2 worked hidden"
        await pg.screenshot(path=fake.OUT + "/k1.png")
        await pg.click("#show-worked")
        await S(0.4)
        assert await calls("cqs") == ["N9EP", "K8KK", "W1OLD", "KO1U"]
        await pg.screenshot(path=fake.OUT + "/k2.png")
        await pg.click("#show-worked")
        await S(0.4)
        f.raw(12, fake.t("<call:4>K8KK <mode:3>FT8 <band:3>40m <EOR>"))
        await S(0.3)
        f.dec("CQ K8KK EN81", 3)
        await S(1)
        assert await calls("cqs") == ["KO1U"], await calls("cqs")
        f.freq = 14074000
        f.status()
        await S(0.2)
        f.dec("CQ K8KK EN81", 3)
        f.dec("CQ KO1U FN42", -7)
        await S(1)
        assert await calls("cqs") == ["K8KK"], await calls("cqs")
        assert not errs, errs
        await b.close()
    await r.cleanup()
    print("WORKED OK")


unit()
asyncio.run(page())
