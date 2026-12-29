# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake
import asyncio

import station
import helper

S = asyncio.sleep


async def rig():
    s = fake.sock(0)
    f = fake.Fake(s.getsockname()[1])
    st = station.Station(s, lambda: f)
    st.LOG_GRACE = 0.6
    st.TX_GAP = 0.6
    loop = asyncio.get_running_loop()
    helper.threading.Thread(
        target=helper.listen,
        args=(s, lambda *got: loop.call_soon_threadsafe(st.on_datagram, *got)),
        daemon=True,
    ).start()
    st.tasks = [asyncio.create_task(x) for x in (st.keep_list(), st.keep_going(), st.accept_logs())]
    st.phone_joined()
    f.status()
    await S(0.1)
    return f, st
