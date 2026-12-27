# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""A new version of the exe, run from anywhere, has to keep the phone's certificate and pairing."""
import fake  # noqa: F401, puts the app folder on the path
import os
import sys
import tempfile
from pathlib import Path

import certificate
import folders

d = Path(tempfile.mkdtemp())
os.environ["LOCALAPPDATA"] = str(d / "appdata")
folders.PACKAGED = True


def start(place):
    sys.executable = str(d / place / "WSJT-X-Remote.exe")
    folder = folders.private()
    certificate.server_context(folder / "https", "192.168.1.5")
    return {name: (folder / "https" / name).read_bytes() for name in os.listdir(folder / "https")}


# A source version beside the first exe
old = d / "first/app"
old.mkdir(parents=True)
certificate.server_context(old / "https", "192.168.1.5")
(old / "paired_phones.json").write_text("[1]")
kept = {name: (old / "https" / name).read_bytes() for name in os.listdir(old / "https")}
# Something else may have made the folder already, such as a log from the self-test
(d / "appdata/WSJT-X Remote").mkdir(parents=True)

python = sys.executable
assert start("first") == kept and len(kept) == 3
assert (folders.private() / "paired_phones.json").read_text() == "[1]"
assert start("first") == kept, "a restart changed the certificate"
assert start("downloads") == kept, "an upgrade changed the certificate"

# A source version beside a later exe must not replace what is in use
(d / "later/app").mkdir(parents=True)
certificate.server_context(d / "later/app/https", "192.168.1.5")
assert start("later") == kept
sys.executable = python
print("UPGRADE OK")
