# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Where the program finds its own files, and where it keeps what is private to this PC."""
import os
import shutil
import sys
from pathlib import Path

PACKAGED = getattr(sys, "frozen", False)  # running as the exe that PyInstaller makes
CODE = Path(__file__).resolve().parent
KEPT = ("https", "paired_phones.json")  # what a phone has to be set up again without


def private():
    """Return the folder for the log, the paired phones and the certificate key.

    Run from source, that is the source folder. The exe unpacks itself somewhere temporary,
    so it uses its own folder in the user's AppData.
    """
    if not PACKAGED:
        return CODE
    folder = Path(os.environ["LOCALAPPDATA"]) / "WSJT-X Remote"
    folder.mkdir(parents=True, exist_ok=True)
    if not any((folder / name).exists() for name in KEPT):
        bring_over(Path(sys.executable).resolve().parent / "app", folder)
    return folder


def bring_over(old, new):
    """Copy what a source version beside the exe has kept, so phones stay paired."""
    for name in KEPT:
        if (old / name).is_dir():
            shutil.copytree(old / name, new / name)
        elif (old / name).exists():
            shutil.copy2(old / name, new / name)
