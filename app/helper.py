# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Runs on the WSJT-X PC and serves the phone page.

tray.py runs this from the system tray. To run it in a console window instead: python helper.py
"""
import argparse
import asyncio
import ctypes
import hashlib
import hmac
import importlib.util
import json
import logging
import logging.handlers
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

import certificate
import folders
import relay
import spectrum
from screen import Screen
from station import SHOW, Refused, Station

COOKIE = "wsjtx_remote"
SECURE_COOKIE = "wsjtx_remote_secure"  # apart, as an HTTP page can't replace an HTTPS cookie
LOG_NAME = "helper.log"
log = logging.getLogger("helper")


class Pairing:
    """Lets in phones that were given the code shown on the PC."""

    def __init__(self, path):
        self.path = path
        self.hashes = set(json.loads(path.read_text())) if path.exists() else set()
        self.new_code()

    def new_code(self):
        self.code = f"{secrets.randbelow(10**6):06d}"
        self.failures = 0

    def replace_code(self):
        self.new_code()
        print(f"  New pairing code: {self.code}", flush=True)

    def pair(self, code):
        """Return a new phone's token, or None if the code is wrong."""
        if not hmac.compare_digest(code.encode(), self.code.encode()):
            self.failures += 1
            if self.failures >= 5:  # stops guessing
                self.replace_code()
            return None
        token = secrets.token_urlsafe(32)
        self.hashes.add(self.digest(token))
        self.path.write_text(json.dumps(sorted(self.hashes)))
        self.replace_code()  # each code works once
        return token

    def knows(self, token):
        return bool(token) and self.digest(token) in self.hashes

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()


STATION = web.AppKey("station", Station)
PAIRING = web.AppKey("pairing", Pairing)
PHONES = web.AppKey("phones", dict)
WATCHERS = web.AppKey("watchers", set)  # phones showing the waterfall
HTTPS_FOLDER = web.AppKey("https_folder", object)


def same_origin(request):
    origin = request.headers.get("Origin")
    return bool(origin) and urlsplit(origin).netloc == request.host


def page(name):
    async def show(_request):
        return web.FileResponse(folders.CODE / "web" / name, headers={
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"})
    return show


async def authority(request):
    """The certificate a phone has to trust. It is public; the key never leaves the PC."""
    path = request.app[HTTPS_FOLDER] / certificate.AUTHORITY_CERTIFICATE
    if not path.exists():
        raise web.HTTPNotFound(text="HTTPS isn't running. The log on the PC says why.")
    return web.Response(body=path.read_bytes(), content_type="application/x-x509-ca-cert", headers={
        "Content-Disposition": 'attachment; filename="wsjtx-remote.crt"'})


async def manifest(_request):
    """Lets Android install the page as an app, once it is served over HTTPS."""
    return web.json_response({
        "name": "WSJT-X Remote", "short_name": "WSJT-X", "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#11161c", "theme_color": "#11161c",
        "icons": [{"src": f"/static/icon-{size}.png", "sizes": f"{size}x{size}",
                   "type": "image/png", "purpose": purpose}
                  for size in (192, 512) for purpose in ("any", "maskable")],
    }, content_type="application/manifest+json")


async def pair(request):
    if not same_origin(request):
        raise web.HTTPForbidden()
    try:
        code = str((await request.json())["code"])
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest() from None
    await asyncio.sleep(0.5)
    token = request.app[PAIRING].pair(code)
    if token is None:
        raise web.HTTPForbidden()
    log.info("Paired a phone at %s", request.remote, extra=SHOW)
    response = web.json_response({})
    # Judged by the page's address, as HTTPS may end at a proxy on this PC, such as Tailscale.
    secure = request.headers["Origin"].startswith("https:")
    response.set_cookie(SECURE_COOKIE if secure else COOKIE, token, max_age=365 * 86400,
                        httponly=True, samesite="Strict", secure=secure)
    return response


async def phone(request):
    """The live connection to one phone."""
    if not same_origin(request):
        raise web.HTTPForbidden()
    # Ends a connection that has been silent for 15 s and then leaves a ping unanswered for 7.5 s.
    socket_ = web.WebSocketResponse(heartbeat=15, max_msg_size=4096, timeout=1, compress=False)
    await socket_.prepare(request)
    if not any(request.app[PAIRING].knows(request.cookies.get(name))
               for name in (SECURE_COOKIE, COOKIE)):
        await socket_.close(code=4401, message=b"pair first")
        return socket_
    station = request.app[STATION]
    phones = request.app[PHONES]
    actions = set()
    phones[socket_] = request.transport
    station.phone_joined()
    started = time.monotonic()
    log.info("Phone %s connected (%d now)", request.remote, len(phones))
    try:
        await socket_.send_json(station.snapshot())
        async for message in socket_:
            if message.type == WSMsgType.TEXT and message.data in ("waterfall on", "waterfall off"):
                request.app[WATCHERS].discard(socket_)
                if message.data == "waterfall on":
                    await socket_.send_bytes(station.waterfall.history())
                    request.app[WATCHERS].add(socket_)
            elif message.type == WSMsgType.TEXT and message.data.startswith("back "):
                log.info("Phone %s is back. It says: %r", request.remote, message.data[5:200])
            elif message.type == WSMsgType.TEXT:
                # Runs alongside this loop, so Stop is read even during a slow action.
                task = asyncio.create_task(act(station, socket_, message.data))
                actions.add(task)
                task.add_done_callback(actions.discard)
    except ConnectionError:
        pass  # it left during the first messages
    finally:
        phones.pop(socket_, None)
        request.app[WATCHERS].discard(socket_)
        station.phone_left()
        log.info("Phone %s disconnected after %d s: %s", request.remote,
                 time.monotonic() - started, why_closed(socket_))
    return socket_


def why_closed(socket_):
    """Say in words why a phone's connection ended."""
    problem = socket_.exception()
    if isinstance(problem, asyncio.TimeoutError):
        return "it stopped answering"
    if isinstance(problem, ConnectionError):
        return "the network connection broke"
    if problem:
        return f"{type(problem).__name__} {problem}".strip()
    return {1000: "closed by the phone", 1001: "the page was closed or reloaded", 4000: "the helper stopped",
            None: "the network connection broke", 1006: "the network connection broke",
            }.get(socket_.close_code, f"code {socket_.close_code}")


async def act(station, socket_, text):
    try:
        request = json.loads(text)
        name, argument = request["action"], request.get("argument", "")
        if name not in ("halt", "answer", "cq", "band", "tx", "rx", "clear", "hold", "hunt", "unhunt"):
            raise ValueError
        if not isinstance(argument, str):
            raise ValueError
        if name in ("tx", "rx") and not (argument.isascii() and argument.isdigit()):
            raise ValueError
        if name == "band" and argument not in Screen.BANDS:
            raise ValueError
        station.auto_clear = request.get("auto_clear") is True
    except (ValueError, KeyError, TypeError, AttributeError):
        return
    try:
        result = {"type": "result", "action": name, "ok": True, "text": await station.act(name, argument)}
    except Refused as error:
        result = {"type": "result", "action": name, "ok": False, "text": str(error)}
    log.info("%s %s: %s", name, argument, result["text"])
    try:
        await socket_.send_json(result)
    except ConnectionError:
        pass  # the phone left before the answer


async def keep_running(work, *args):
    """Run a job that never ends, and start it again if a fault stops it.

    Otherwise the phone would stay connected but show old news from then on.
    """
    while True:
        try:
            await work(*args)
        except Exception:
            log.exception("%s failed, so starting it again", work.__name__)
        await asyncio.sleep(1)


async def broadcast(app):
    """Send the state to every phone shortly after it changes, and at least every 5 s.

    The page takes a longer silence to mean the connection is dead.
    """
    station = app[STATION]
    while True:
        try:
            await asyncio.wait_for(station.changed.wait(), 5)
        except asyncio.TimeoutError:
            pass  # refresh anyway, so stations that stopped calling drop off
        await asyncio.sleep(0.15)  # decodes arrive in bursts
        station.changed.clear()
        state = json.dumps(station.snapshot())
        await asyncio.gather(*(send_state(*phone, state) for phone in list(app[PHONES].items())))


async def send_state(socket_, transport, state):
    try:
        await asyncio.wait_for(socket_.send_str(state), 3)
    except asyncio.TimeoutError:
        log.info("A phone isn't taking updates, so dropping its connection. It will connect again")
        transport.abort()
    except ConnectionError:
        pass  # phone() sees it too, and tidies up


async def show_waterfall(app, rows):
    """Pass each new waterfall row to the phones that are showing it."""
    while True:
        row = await rows.get()
        for socket_ in list(app[WATCHERS]):
            try:
                await asyncio.wait_for(socket_.send_bytes(row), 1)
            except asyncio.TimeoutError:
                pass  # slow for now; it misses nothing but time
            except ConnectionError:
                app[WATCHERS].discard(socket_)


def start_listening(station, rows):
    """Listen to the radio's audio on a thread. Returns the Listener."""
    loop = asyncio.get_running_loop()

    def pass_on(work, *args):
        try:
            loop.call_soon_threadsafe(work, *args)
        except RuntimeError:
            pass  # shutting down

    def on_problem(text):
        station.sound_problem = text
        station.changed.set()

    station.waterfall.on_row = lambda row: pass_on(rows.put_nowait, row)
    listener = spectrum.Listener(
        station.waterfall, client_id=lambda: station.client_id if station.addr else "",
        transmitting=lambda: bool(station.status.get("transmitting")),
        on_problem=lambda text: pass_on(on_problem, text))
    threading.Thread(target=listener.run, daemon=True).start()
    return listener


def listen(sock, on_datagram):
    """Read datagrams until the socket closes. Runs on its own thread."""
    while True:
        try:
            data, addr = sock.recvfrom(65535)
        except ConnectionResetError:  # Windows: an earlier send found no listener
            continue
        except OSError:
            return
        try:
            on_datagram(data, addr)
        except RuntimeError:
            return  # the event loop is shutting down


def make_app(sock, make_screen, token_file):
    app = web.Application(client_max_size=4096)
    app[HTTPS_FOLDER] = token_file.parent / "https"

    async def lifetime(app):
        station = app[STATION] = Station(sock, make_screen)
        app[PAIRING] = Pairing(token_file)
        app[PHONES] = {}  # each phone's websocket and the transport under it
        app[WATCHERS] = set()
        rows = asyncio.Queue()
        listener = start_listening(station, rows)
        others = relay.Relay(sock.getsockname()[1])
        loop = asyncio.get_running_loop()

        def on_datagram(data, addr):
            if others.pass_on(data, addr):
                loop.call_soon_threadsafe(station.on_datagram, data, addr)

        threading.Thread(target=listen, args=(sock, on_datagram), daemon=True).start()
        threading.Thread(target=listen, args=(others.sock, others.pass_back), daemon=True).start()
        tasks = [asyncio.create_task(keep_running(work, *args)) for work, *args in
                 ((broadcast, app), (station.watch,), (station.keep_list,), (station.keep_going,),
                  (station.keep_worked,), (station.accept_logs,), (show_waterfall, app, rows))]
        yield
        listener.stop()
        if station.phone_started_tx:
            try:
                await station.halt()
            except Refused as error:
                log.error("%s", error)
        for task in tasks:
            task.cancel()
        sock.close()
        others.close()

    async def close_phones(app):
        await asyncio.gather(*(socket_.close(code=4000, message=b"helper stopped")
                               for socket_ in list(app[PHONES])), return_exceptions=True)

    async def always_recheck(_request, response):
        response.headers["Cache-Control"] = "no-cache"  # so phones pick up a new version

    app.on_response_prepare.append(always_recheck)
    app.cleanup_ctx.append(lifetime)
    app.on_shutdown.append(close_phones)
    app.add_routes([
        web.get("/", page("index.html")), web.get("/install", page("install.html")),
        web.get("/certificate", authority), web.get("/manifest.webmanifest", manifest),
        web.post("/pair", pair), web.get("/ws", phone),
        web.static("/static", folders.CODE / "web")])
    return app


def install_missing():
    """The waterfall and HTTPS need a few more packages. Install them the first time."""
    if folders.PACKAGED or all(importlib.util.find_spec(name) for name in ("numpy", "sounddevice", "cryptography")):
        return
    print("\n  Installing what the waterfall and HTTPS need. This happens once and can take a minute.", flush=True)
    result = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                             "-q", "-r", str(folders.CODE / "requirements.txt")], check=False)
    if result.returncode:
        print("  That didn't work. The rest will still run.", flush=True)
    importlib.invalidate_caches()
    importlib.reload(spectrum)  # finds numpy this time


def lan_address():
    """This PC's address on the home network. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def stop_tx_if_window_closes(station):
    """Closing the console window kills this program at once, so stop transmitting first."""
    if sys.platform != "win32":
        return None

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def on_console_event(event):
        if event in (2, 5, 6) and station.phone_started_tx:  # close, log off, shut down
            try:
                station.send_halt()
            except Refused:
                pass
        return 0  # let Windows carry on

    ctypes.windll.kernel32.SetConsoleCtrlHandler(on_console_event, 1)
    return on_console_event


async def serve_https(runner, address, port):
    """Also serve the page over HTTPS. Returns False, with the reason logged, if that fails."""
    try:
        context = certificate.server_context(runner.app[HTTPS_FOLDER], address)
        await web.TCPSite(runner, "0.0.0.0", port, ssl_context=context).start()
        return True
    except ImportError:
        log.warning("No HTTPS: the cryptography package is not installed")
    except (OSError, ValueError) as error:
        log.warning("No HTTPS: %s", error)
    return False


async def serve(app, port, on_ready):
    """Serve until cancelled. Calls on_ready(app, addresses) once phones can connect."""
    # The phone page reconnects by itself, so don't linger over open connections.
    runner = web.AppRunner(app, shutdown_timeout=1)
    try:
        await runner.setup()
        address = lan_address()
        await web.TCPSite(runner, "0.0.0.0", port).start()
        addresses = {"page": f"http://{address}:{port}"}
        if await serve_https(runner, address, port + 1):
            addresses["app"] = f"https://{address}:{port + 1}"
            addresses["install"] = f"http://{address}:{port}/install"
        on_ready(app, addresses)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def run(args, on_ready):
    """Serve until told to stop. Returns what went wrong, or None."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", args.wsjtx_port))
    except OSError as error:
        log.info("Could not listen on UDP port %d: %s", args.wsjtx_port, error)
        return ("The remote is already running, or another program is listening to WSJT-X"
                f" (UDP port {args.wsjtx_port}). Close that one first.")
    try:
        app = make_app(sock, Screen, folders.private() / "paired_phones.json")
        # Not Windows' default loop: it stops accepting connections for good if a phone drops off
        # the network at the moment it connects.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(serve(app, args.port, on_ready))
    except (KeyboardInterrupt, asyncio.CancelledError):
        log.info("Stopped")
    except OSError as error:
        log.info("Could not serve on port %d: %s", args.port, error)
        return f"Could not serve the phone page on port {args.port}: {error}"
    except Exception:
        log.exception("The helper stopped because of a fault")
        return f"The remote stopped because of a fault. The details are in {folders.private() / LOG_NAME}"
    return None


# --- Running in a console window ---

def set_up_window():
    """Name the console window, and stop a stray click in it from freezing the helper."""
    if sys.platform != "win32":
        return
    kernel32 = ctypes.windll.kernel32
    kernel32.SetConsoleTitleW("Phone remote for WSJT-X")
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    keyboard, mode = ctypes.c_void_p(kernel32.GetStdHandle(-10)), ctypes.c_uint()
    if kernel32.GetConsoleMode(keyboard, ctypes.byref(mode)):
        # With Quick Edit on, a click selects text and Windows holds up every program that
        # prints until the selection ends. Stop Tx from the phone would wait too.
        kernel32.SetConsoleMode(keyboard, (mode.value & ~0x40) | 0x80)


class WindowLines(logging.Formatter):
    """Short lines for the window. The log file has the dates and the details of errors."""

    def format(self, record):
        return f"  {self.formatTime(record, '%H:%M')}  {record.getMessage()}"


def start_logging(*handlers):
    """Log to a file, and to any handlers given."""
    file = logging.handlers.RotatingFileHandler(
        folders.private() / LOG_NAME, maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    logging.basicConfig(level=logging.INFO, handlers=[file, *handlers])
    for noisy in ("aiohttp.access", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def window_handler():
    window = logging.StreamHandler(sys.stdout)
    window.setFormatter(WindowLines())
    window.addFilter(lambda record: record.levelno >= logging.WARNING or hasattr(record, "show"))
    return window


def parse_arguments(parser):
    parser.add_argument("--port", type=int, default=8073, help="port for the phone page")
    parser.add_argument("--wsjtx-port", type=int, default=2237, help="WSJT-X's UDP Server port")
    return parser.parse_args()


def main():
    args = parse_arguments(argparse.ArgumentParser(description="WSJT-X phone remote"))
    set_up_window()
    start_logging(window_handler())
    install_missing()
    handlers = []

    def on_ready(app, addresses):
        handlers.append(stop_tx_if_window_closes(app[STATION]))  # must be kept, or Windows calls freed memory
        print("\n  Phone remote for WSJT-X\n")
        if "app" in addresses:
            print(f"  App on your phone    {addresses['app']}")
            print(f"  Set up the app       {addresses['install']}")
        print(f"  In a phone browser   {addresses['page']}")
        print(f"  Pairing code: {app[PAIRING].code}  (only a new phone needs it)")
        print("\n  Leave this window open. To stop, press Ctrl+C or close it.\n", flush=True)

    problem = run(args, on_ready)
    if problem:
        sys.exit(f"\n  {problem}")
    print("\n  Stopped. Transmit is off if the phone had turned it on.", flush=True)


if __name__ == "__main__":
    main()
