@echo off
rem SPDX-FileCopyrightText: 2026 Corey Koval
rem SPDX-License-Identifier: MIT

rem Runs the remote from source, in the system tray. The first start on a PC also sets it up.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo   Setting up. This happens once and takes a minute or two...
    python -m venv .venv || goto failed
)
if not exist ".venv\Lib\site-packages\pystray" (
    echo   Installing what the remote needs...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r app\requirements.txt || goto failed
)

start "" ".venv\Scripts\pythonw.exe" app\tray.py
exit /b

:failed
echo.
echo   Setup didn't finish. It needs Python 3.12 or newer and an internet connection.
pause
exit /b 1
