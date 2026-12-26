# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""How PyInstaller packs the program into one exe. Build it with: pyinstaller wsjtx-remote.spec"""
import sys

sys.path.insert(0, "app")
from version import VERSION

name = "WSJT-X Remote"
version_info = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

    numbers = tuple(int(part) for part in VERSION.split(".")) + (0,)
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("ProductName", name),
                StringStruct("FileDescription", "Phone remote for WSJT-X"),
                StringStruct("FileVersion", VERSION),
                StringStruct("ProductVersion", VERSION),
                StringStruct("LegalCopyright", "Copyright (c) 2026 Corey Koval"),
                StringStruct("OriginalFilename", f"{name}.exe")])]),
            VarFileInfo([VarStruct("Translation", [0x409, 1200])])])

code = Analysis(
    ["app/tray.py"],
    pathex=["app"],
    datas=[("app/web", "web"), ("app/data", "data")],
    excludes=["tkinter"])
EXE(
    PYZ(code.pure), code.scripts, code.binaries, code.datas,
    name=name,
    icon="app/web/icon.ico",
    version=version_info,
    console=False,
    upx=False)
