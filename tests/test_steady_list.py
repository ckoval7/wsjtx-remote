# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake  # noqa: F401, puts the app folder on the path
import types

import station

clock = [1_800_000_000.0 // 15 * 15]
T0 = clock[0]
station.time = types.SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[0])
import asyncio


async def main():
    st = station.Station(None, None)
    st.status = {"mode": "FT8", "my_call": "K3CPK", "dx_call": "", "tx_enabled": False, "transmitting": False}
    moves = []
    old = []

    def run(until):
        nonlocal old
        while clock[0] < until:
            st.refresh_list()
            new = [d["call"] for d in st.listed]
            if new != old:
                moves.append((round((clock[0] - T0) % 15, 1), int((clock[0] - T0) // 15), new))
                old = new
            clock[0] += 0.1

    def dec(m, snr):
        st.on_decode({"new": True, "message": m, "snr": snr, "time_ms": 0, "offset": 900, "raw": b""})

    run(T0 + 14.4)
    dec("CQ K8KK EN81", 3)
    dec("CQ KZ7Y EL95", -11)
    dec("CQ K8OD EN74", 0)
    run(T0 + 16.5)
    dec("CQ N8SY EN80", 9)
    run(T0 + 29.4)  # late decode goes underneath
    dec("CQ W9US EN52", -5)
    dec("K1ABC K8OD RR73", 4)
    run(T0 + 44.4)  # re-sorted; small SNR change keeps place
    dec("CQ K8KK EN81", -2)
    dec("CQ N8SY EN80", 9)
    run(T0 + 59.4)
    dec("CQ KE0AA EN34", -20)
    run(T0 + 74.4)
    dec("CQ KE0BB EN34", -21)
    run(T0 + 200)
    for m in moves:
        print(m)
    assert [m[2] for m in moves[:4]] == [
        ["K8KK", "K8OD", "KZ7Y"],
        ["K8KK", "K8OD", "KZ7Y", "N8SY"],
        ["N8SY", "K8KK", "K8OD", "W9US", "KZ7Y"],
        ["N8SY", "K8KK", "K8OD", "W9US", "KE0AA"],
    ], moves
    bad = [m for m in moves if 2.5 < m[0] < 14 and m[1] < 6]
    assert not bad, bad
    assert moves[-1][2] == []
    print("STEADY OK")


asyncio.run(main())
