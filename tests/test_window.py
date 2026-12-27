# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""What the helper prints in its window, and what happens when it can't start."""

import fake
import atexit
import subprocess
import sys
import time
import signal
import shutil
import tempfile
import re
import pathlib
import screen

for name, ours in (
    ("WSJT-X™   v3.3.0-beta14 ", 1),
    ("WSJT-X   v3.3.0-beta14  - Log QSO", 1),
    ("WSJT-X - 2nd™   v3.3.0", 1),
    ("WSJT-X Remote", 0),
    ("Phone remote for WSJT-X", 0),
    ("WSJT-X Remote - Google Chrome", 0),
    ("WSJT-X - Wide Graph", 0),
):
    assert bool(screen.WSJTX_TITLE.match(name)) == bool(ours), name
d = tempfile.mkdtemp()
shutil.copytree(fake.APP, d + "/app")
go = lambda *a: subprocess.Popen(
    [sys.executable, "-u", d + "/app/helper.py", "--port", "18299", "--wsjtx-port", "22899", *a],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
p = go()
atexit.register(p.kill)
time.sleep(2.5)
f = fake.Fake(22899)
f.status()
time.sleep(0.3)
f.logwin = True
f.close_log_window(())
time.sleep(0.3)
q = go()
out, _ = q.communicate(timeout=8)
assert "already running" in out and q.returncode == 1, out
f.raw(6, b"")
time.sleep(0.3)
p.send_signal(signal.SIGINT)
out, _ = p.communicate(timeout=8)
print(out)
assert p.returncode == 0, out
assert (
    "Traceback" not in out
    and "QSO logged: KF8CNK" in out
    and "WSJT-X was closed" in out
    and re.search(r"Pairing code: \d{6}", out)
)
text = pathlib.Path(d + "/app/helper.log").read_text()
assert re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", text), text[:80]
print("WINDOW OK")
