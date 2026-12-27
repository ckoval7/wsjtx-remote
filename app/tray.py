# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""The WSJT-X Remote program: runs the helper behind an icon in the system tray."""
import argparse
import asyncio
import ctypes
import logging
import os
import sys
import threading

import pystray
from PIL import Image, ImageOps

import folders
import helper
from station import Refused
from version import VERSION

NAME = "WSJT-X Remote"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
log = logging.getLogger("tray")


def message(text, *, problem=False):
    """Show a message box and wait for OK."""
    log.info("Showing: %s", text.replace("\n", " "))
    warning_or_information, on_top = (0x30 if problem else 0x40), 0x50000
    ctypes.windll.user32.MessageBoxW(None, text, NAME, warning_or_information | on_top)


def in_background(work):
    """Return a menu action that runs work on a thread, so the icon keeps responding."""
    return lambda _icon, _item: threading.Thread(target=work, daemon=True).start()


class StartWithWindows:
    """The user's own list of programs to run at sign-in."""

    @staticmethod
    def command():
        return f'"{sys.executable}"'

    def __call__(self, _item=None):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return winreg.QueryValueEx(key, NAME)[0] == self.command()
        except OSError:
            return False

    def toggle(self, _icon, _item):
        import winreg
        turn_on = not self()
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if turn_on:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, self.command())
            else:
                winreg.DeleteValue(key, NAME)


class Tray:
    def __init__(self, args):
        self.args = args
        self.app = self.addresses = self.loop = self.serving = None
        self.state = "Starting"
        self.colour = Image.open(folders.CODE / "web" / "icon-192.png").convert("RGBA")
        self.grey = ImageOps.grayscale(self.colour).convert("RGBA")
        self.grey.putalpha(self.colour.getchannel("A"))
        starts = StartWithWindows()
        self.icon = pystray.Icon("wsjtx-remote", self.grey, NAME, pystray.Menu(
            pystray.MenuItem(lambda _: self.state, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Connect a phone...", in_background(self.show_pairing), default=True),
            pystray.MenuItem("Stop Tx", in_background(self.stop_tx)),
            pystray.MenuItem("Open the log", in_background(self.open_log)),
            # Python from the Microsoft Store can't change the real list, so only the exe offers this.
            pystray.MenuItem("Start with Windows", starts.toggle, checked=starts, visible=folders.PACKAGED),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self.quit)))

    def run(self):
        self.icon.run(self.start)

    def start(self, icon):
        """Called on its own thread once the icon is ready."""
        icon.visible = True
        problem = helper.run(self.args, self.on_ready)
        if problem:
            message(problem, problem=True)
        icon.stop()

    def on_ready(self, app, addresses):
        self.app, self.addresses = app, addresses
        self.loop, self.serving = asyncio.get_running_loop(), asyncio.current_task()
        self.following = asyncio.create_task(self.follow(app[helper.STATION]))
        if not app[helper.PAIRING].hashes:
            threading.Thread(target=self.show_pairing, daemon=True).start()

    async def follow(self, station):
        """Keep the icon and its text up to date."""
        while True:
            connected = bool(station.addr and station.status)
            state = "Connected to WSJT-X" if connected else "Waiting for WSJT-X"
            if state != self.state:
                self.state = state
                self.icon.icon = self.colour if connected else self.grey
                self.icon.title = f"{NAME}: {state[0].lower()}{state[1:]}"
                self.icon.update_menu()
            await asyncio.sleep(1)

    def show_pairing(self):
        if not self.app:
            message("Still starting. Try again in a moment.")
            return
        text = (f"On the phone's browser, open\n{self.addresses['page']}\n\n"
                f"and enter the code  {self.app[helper.PAIRING].code}\n\n"
                "The phone has to be on the same network as this PC.")
        if "app" in self.addresses:
            text += f"\n\nTo set it up as an app, open\n{self.addresses['install']}"
        message(text)

    def stop_tx(self):
        if not self.app:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.app[helper.STATION].act("halt", ""), self.loop).result()
        except Refused as error:
            message(str(error), problem=True)

    @staticmethod
    def open_log():
        os.startfile(folders.private() / helper.LOG_NAME)

    def quit(self, icon, _item):
        if self.serving:
            self.loop.call_soon_threadsafe(self.serving.cancel)  # start() then stops the icon
        else:
            icon.stop()


def self_test():
    """Check that everything the program needs came with it. Used on each build."""
    import cryptography.x509  # noqa: F401
    import sounddevice
    from places import Places
    from screen import Screen

    screen = Screen()
    list(screen.windows())
    sounddevice.query_devices()
    places = Places()
    assert places.country("K3CPK")["name"] == "USA" and places.states["FM19"]
    log.info("Self-test passed")


def main():
    parser = argparse.ArgumentParser(description=f"{NAME} {VERSION}")
    parser.add_argument("--self-test", action="store_true", help="check the program is complete, then exit")
    args = helper.parse_arguments(parser)
    helper.start_logging()
    log.info("%s %s", NAME, VERSION)
    if args.self_test:
        try:
            self_test()
        except Exception:
            log.exception("Self-test failed")
            sys.exit(1)
        return
    Tray(args).run()


if __name__ == "__main__":
    main()
