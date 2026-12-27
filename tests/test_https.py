# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import subprocess
import sys
import time
import signal
import os
import asyncio
import re
import shutil
import tempfile
import pathlib

import certificate as C
from playwright.async_api import async_playwright

d = tempfile.mkdtemp()
shutil.copytree(fake.APP, d + "/app")
app = pathlib.Path(d + "/app")


def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def constraints():
    f = pathlib.Path(d) / "u"
    C.server_context(f, "192.168.1.5")
    ca = f / "authority.crt"
    before, server = ca.read_bytes(), (f / "server.pem").read_bytes()
    C.server_context(f, "192.168.1.5")
    assert (f / "server.pem").read_bytes() == server, "a restart made a new certificate"
    assert sh("openssl", "verify", "-CAfile", ca, f / "server.pem").stdout.strip().endswith("OK")
    assert (
        sh("openssl", "verify", "-verify_ip", "192.168.1.5", "-CAfile", ca, f / "server.pem").returncode == 0
    )
    C.server_context(f, "10.0.0.9")
    assert ca.read_bytes() == before
    assert sh("openssl", "verify", "-verify_ip", "10.0.0.9", "-CAfile", ca, f / "server.pem").returncode == 0
    a, k = C.load_authority(f)
    assert C.still_good(f / "server.pem", a, "10.0.0.9")
    assert not C.still_good(f / "server.pem", a, "10.0.0.8")
    C.server_context(pathlib.Path(d) / "other", "10.0.0.9")
    assert not C.still_good(pathlib.Path(d) / "other/server.pem", a, "10.0.0.9")
    (f / "cut.pem").write_bytes((f / "server.pem").read_bytes()[:300])
    assert not C.still_good(f / "cut.pem", a, "10.0.0.9")
    real, C.start = C.start, lambda *b, days: real(*b, days=20)
    (f / "old.pem").write_bytes(C.make_server(a, k, "10.0.0.9"))
    C.start = real
    assert not C.still_good(f / "old.pem", a, "10.0.0.9"), "about to run out"
    (f / "bad.pem").write_bytes(C.make_server(a, k, "8.8.8.8"))
    r = sh("openssl", "verify", "-CAfile", ca, f / "bad.pem")
    assert r.returncode and "permitted subtree" in r.stderr, r
    assert (
        oct((f / "authority-key.pem").stat().st_mode)[-3:] == "600"
        and oct((f / "server.pem").stat().st_mode)[-3:] == "600"
    )
    print("certificates ok; public address refused")


async def main():
    ip = "10.99.0.9"
    (app / "run.py").write_text(
        "import helper;helper.lan_address=lambda:'10.99.0.9';helper.install_missing=lambda:None;helper.main()"
    )
    lg = open(d + "/out", "w")
    read = lambda: open(d + "/out").read()
    try:
        C.server_context(pathlib.Path(d) / "x", "8.8.8.8")
        assert 0
    except ValueError as e:
        print(e)
    p = subprocess.Popen(
        [sys.executable, "-u", str(app / "run.py"), "--port", "18199", "--wsjtx-port", "22998"],
        stdout=lg,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        out = ""
        while "press Ctrl" not in out and p.poll() is None:
            await asyncio.sleep(0.2)
            out = read()
        print(out)
        code = re.search(r"code: (\d+)", out)[1]
        f = fake.Fake(22998)
        f.status()
        home = d + "/home"
        db = home + "/.pki/nssdb"
        os.makedirs(db)
        sh("certutil", "-N", "-d", "sql:" + db, "--empty-password")
        H = f"http://{ip}:18199"
        S = f"https://{ip}:18200"
        async with async_playwright() as pw:
            env = {**os.environ, "HOME": home}
            args = ["--no-proxy-server", "--host-rules=MAP 10.99.0.9 127.0.0.1"]
            b = await pw.chromium.launch(executable_path="/usr/bin/google-chrome", env=env, args=args)
            # In its own tab: Chrome's error page loads late and would interrupt the next goto.
            probe = await b.new_page()
            try:
                await probe.goto(S)
                assert 0, "untrusted page opened"
            except Exception as e:
                assert "ERR_CERT_AUTHORITY_INVALID" in str(e), e
            await probe.close()
            pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            await pg.goto(H + "/install")
            href = await pg.get_attribute("#secure", "href")
            assert href == S + "/", href
            await pg.screenshot(path=fake.OUT + "/h1.png")
            async with pg.expect_download() as dl:
                await pg.click("a[download]")
            q = await dl.value
            assert q.suggested_filename == "wsjtx-remote.crt"
            await q.save_as(d + "/got.crt")
            assert b"PRIVATE" not in open(d + "/got.crt", "rb").read()
            for bad in (
                "/static/../https/authority-key.pem",
                "/https/authority-key.pem",
                "/static/%2e%2e/https/authority-key.pem",
            ):
                r = await pg.request.get("http://127.0.0.1:18199" + bad)
                assert r.status in (403, 404), (bad, r.status)
            await b.close()
            print(
                sh(
                    "certutil", "-A", "-d", "sql:" + db, "-t", "C,,", "-n", "wsjtx", "-i", d + "/got.crt"
                ).stderr
            )
            ctx = await pw.chromium.launch_persistent_context(
                d + "/prof",
                executable_path="/usr/bin/google-chrome",
                env=env,
                args=args,
                viewport={"width": 390, "height": 844},
                device_scale_factor=2,
            )
            pg = await ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
            await pg.goto(S)
            await pg.fill("#code", code)
            await pg.click("#pair button")
            await pg.wait_for_selector("#main:not([hidden])")
            assert await pg.evaluate("isSecureContext && 'wakeLock' in navigator")
            ck = await ctx.cookies()
            assert ck[0]["secure"] and ck[0]["name"] == "wsjtx_remote_secure"
            f.status()
            await pg.click("#tune-toggle")
            await pg.click("#cq")
            await asyncio.sleep(1)
            assert await pg.is_hidden("#install-help")
            cdp = await ctx.new_cdp_session(pg)
            e = await cdp.send("Page.getInstallabilityErrors")
            print("installability errors", e)
            await asyncio.sleep(1)
            print("install button shown", await pg.is_visible("#install-app"))
            await pg.locator("#app-setup").scroll_into_view_if_needed()
            await pg.screenshot(path=fake.OUT + "/h2.png")
            # the plain page can still pair by itself afterwards
            out = read()
            code = re.findall(r"code: (\d+)", out)[-1]
            p2 = await ctx.new_page()
            await p2.goto(H)
            await p2.wait_for_selector("#pair:not([hidden])")
            await p2.fill("#code", code)
            await p2.click("#pair button")
            await p2.wait_for_selector("#main:not([hidden])")
            assert await p2.is_visible("#install-help")
            assert not [x for x in errs if "favicon" not in x], errs
            t = time.time()
            p.send_signal(signal.SIGINT)
            while p.poll() is None and time.time() - t < 15:
                await asyncio.sleep(0.05)
            print("exit", p.poll(), round(time.time() - t, 1), "s")
            assert p.poll() == 0
            await ctx.close()
        print(read()[-900:])
        print("HTTPS OK")
    finally:
        if p.poll() is None:
            p.kill()


constraints()
asyncio.run(main())
