# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import subprocess
import sys
import time
import signal
import os
import asyncio
import aiohttp
import re
import shutil
import tempfile

d = tempfile.mkdtemp()
shutil.copytree(fake.APP, d + "/app")


async def main():
    p = subprocess.Popen(
        [sys.executable, "-u", d + "/app/helper.py", "--port", "18099", "--wsjtx-port", "22999"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    await asyncio.sleep(1.5)
    f = fake.Fake(22999)
    f.status()
    os.set_blocking(p.stdout.fileno(), False)
    out = p.stdout.read()
    code = re.search(r"code: (\d+)", out)[1]
    o = "http://127.0.0.1:18099"
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        assert (await s.post(o + "/pair", json={"code": code}, headers={"Origin": o})).status == 200
        w = await s.ws_connect(o + "/ws", headers={"Origin": o})  # never reads: like a sleeping phone
        await asyncio.sleep(1)
        t = time.time()
        p.send_signal(signal.SIGINT)
        while p.poll() is None and time.time() - t < 20:
            await asyncio.sleep(0.05)
        print("exit", p.poll(), round(time.time() - t, 1), "s")
        stopped = p.poll() == 0
        p.kill()
        assert stopped
        m = await asyncio.wait_for(w.receive(), 2)
        while m.type == aiohttp.WSMsgType.TEXT:
            m = await w.receive()
        print("ws", m.type, m.data)
    print(p.stdout.read())


asyncio.run(main())
