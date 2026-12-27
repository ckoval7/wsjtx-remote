# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake  # noqa: F401, puts the app folder on the path
import types
import helper
import spectrum
import importlib.util

spectrum.np = None
real = importlib.util.find_spec
calls = []
helper.importlib.util.find_spec = lambda n: None if n == "sounddevice" else real(n)


def run(cmd, check):
    calls.append(cmd)
    return types.SimpleNamespace(returncode=rc)


helper.subprocess = types.SimpleNamespace(run=run)
rc = 1
helper.install_missing()
rc = 0
helper.install_missing()
assert spectrum.np
assert calls[0][1:4] == ["-m", "pip", "install"]
print("INSTALL OK")
