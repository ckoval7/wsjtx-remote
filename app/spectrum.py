# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Listens to the radio's audio for the waterfall, and finds a clear place to transmit.

WSJT-X doesn't share its waterfall, so this opens the same sound input alongside it. It
only ever records: nothing here opens a sound output or touches the radio.
"""
import collections
import logging
import queue
import re
import threading

import settings

try:
    import numpy as np
except ImportError:  # the phone page works without a waterfall
    np = None

log = logging.getLogger("spectrum")

LOW, HIGH = 200, 3000  # Hz shown, and allowed for Tx and Rx
BIN = 6.25  # Hz, the FT8 tone spacing
FIRST, WIDTH = int(LOW / BIN), int((HIGH - LOW) / BIN)
SIGNAL = {"FT4": 83}  # Hz a transmission takes up above its Tx frequency
ROWS_KEPT = 120  # about 38 seconds


class SoundError(Exception):
    """Why there is no waterfall. The text is shown on the phone."""


def signal_width(mode):
    return SIGNAL.get(mode, 50)


def cost(frequency, signals, levels, width):
    """How bad a Tx frequency is. 0 is clear; 60 or more is on top of someone."""
    gap = min((abs(other - frequency) - width for other in signals), default=1000)
    crowding = max(0, 60 - gap)
    if levels is None:
        return crowding
    first = max(0, int((frequency - 25 - LOW) / BIN))
    near = levels[first:int((frequency + width + 25 - LOW) / BIN) + 1]
    # Far below the usual noise means the receiver filter cuts off here, so nobody
    # listening to a similar radio would hear it well either.
    return crowding + 3 * max(0, float(near.max()) - 6) + 6 * max(0, -5 - float(near.min()))


def clear_spot(signals, levels, width):
    """Return (frequency, cost) of the best place to transmit."""
    choices = range(300, 2700 - width, 10)
    # Between equally clear places, take the one nearest the middle of the passband.
    best = min(choices, key=lambda f: (cost(f, signals, levels, width) + abs(f - 1500) / 200, f))
    return best, cost(best, signals, levels, width)


class Spectrum:
    """Turns sound into waterfall rows, one byte per 6.25 Hz."""

    HOPS = 4  # half-overlapped transforms averaged into each row

    def __init__(self, rate):
        self.size = round(rate / BIN)
        self.window = np.hanning(self.size)
        self.samples = np.zeros(0)
        self.total, self.hops = 0.0, 0

    def feed(self, samples):
        """Yield each finished row, in dB above the noise."""
        self.samples = np.concatenate([self.samples, samples])
        while len(self.samples) >= self.size:
            bins = np.fft.rfft(self.samples[:self.size] * self.window)[FIRST:FIRST + WIDTH]
            self.samples = self.samples[self.size // 2:]
            self.total = self.total + np.abs(bins) ** 2
            self.hops += 1
            if self.hops == self.HOPS:
                level = 10 * np.log10(self.total / self.HOPS + 1e-12)
                self.total, self.hops = 0.0, 0
                yield level - np.median(level)


class Waterfall:
    """Keeps the last few rows and passes new ones on."""

    def __init__(self, on_row=lambda row: None):
        self.on_row = on_row
        self.recent = collections.deque(maxlen=ROWS_KEPT)  # what the phone draws
        self.heard = collections.deque(maxlen=ROWS_KEPT)  # levels, without our own transmissions
        self.lock = threading.Lock()

    def add(self, level, transmitting):
        if transmitting:  # the receiver is off, so there is nothing to see
            row = bytes(WIDTH)
        else:
            row = np.clip((level + 4) * 8, 1, 255).astype(np.uint8).tobytes()
        with self.lock:
            self.recent.append(row)
            if not transmitting:
                self.heard.append(level)
        self.on_row(row)

    def clear(self):
        with self.lock:
            self.heard.clear()

    def history(self):
        with self.lock:
            return b"".join(self.recent)

    def levels(self):
        """The strongest regular level in each bin lately, or None if not listening."""
        with self.lock:
            if len(self.heard) < 40:  # wait for most of a period
                return None
            return np.percentile(np.array(self.heard), 90, axis=0)


def sound_input(client_id):
    """Return (device name, channel) of the sound input chosen in WSJT-X's settings."""
    try:
        chosen = settings.read(client_id)
    except OSError as error:
        raise SoundError("No waterfall: can't read WSJT-X's settings") from error
    return settings.plain(chosen.get("SoundInName", "")), chosen.get("AudioInputChannel", "")


def pick_device(devices, name):
    """Find WSJT-X's input among sounddevice's WASAPI inputs. Returns its index."""
    def plain(text):
        return re.sub(r"\s+", " ", text).strip().lower()

    wanted = plain(name)
    if not wanted:
        raise SoundError("No waterfall: no sound input is chosen in WSJT-X")
    for same in (lambda found: found == wanted,
                 # Some versions of Windows sound cut names off at 31 characters.
                 lambda found: len(wanted) > 10 and (found.startswith(wanted) or wanted.startswith(found))):
        for index, found in devices:
            if found and same(plain(found)):
                return index
    raise SoundError(f"No waterfall: can't find the sound input '{name}'")


class Listener:
    """Records from WSJT-X's sound input on its own thread and fills the waterfall."""

    RETRY = 20  # seconds

    def __init__(self, waterfall, client_id, transmitting, on_problem):
        self.waterfall = waterfall
        self.client_id = client_id  # functions, because both change
        self.transmitting = transmitting
        self.on_problem = on_problem
        self.stopping = threading.Event()
        self.blocks = queue.Queue(maxsize=50)
        self.problem = None

    def stop(self):
        self.stopping.set()
        try:
            self.blocks.put_nowait(None)  # wakes record()
        except queue.Full:
            pass

    def report(self, problem):
        if problem != self.problem and problem:
            log.warning("%s", problem)
        self.problem = problem
        self.on_problem(problem)

    def run(self):
        while not self.stopping.wait(1):
            if not self.client_id():
                continue
            try:
                self.record()
            except SoundError as error:
                self.report(str(error))
            except Exception as error:
                self.report(f"No waterfall: could not open the sound input ({error})")
            self.stopping.wait(self.RETRY)

    def record(self):
        if np is None:
            raise SoundError("No waterfall: numpy is not installed on the PC")
        try:
            import sounddevice
        except (ImportError, OSError) as error:
            raise SoundError("No waterfall: sounddevice is not installed on the PC") from error
        name, channel = sound_input(self.client_id())
        # The device list is only read when PortAudio starts, so start it afresh.
        sounddevice._terminate()
        sounddevice._initialize()
        wasapi = next((i for i, api in enumerate(sounddevice.query_hostapis())
                       if "WASAPI" in api["name"]), None)
        devices = [(i, d["name"]) for i, d in enumerate(sounddevice.query_devices())
                   if d["hostapi"] == wasapi and d["max_input_channels"]]
        index = pick_device(devices, name)
        info = sounddevice.query_devices(index)
        rate, channels = info["default_samplerate"], min(2, info["max_input_channels"])
        self.blocks = blocks = queue.Queue(maxsize=50)

        def on_sound(samples, _frames, _time, _status):
            try:
                blocks.put_nowait(samples.copy())
            except queue.Full:
                pass  # the PC is busy; a gap in the waterfall does no harm

        spectrum = Spectrum(rate)
        # Shared mode, at the rate Windows already uses, leaves WSJT-X's own recording alone.
        with sounddevice.InputStream(device=index, samplerate=rate, channels=channels,
                                     callback=on_sound):
            log.info("Listening to '%s' for the waterfall", info["name"])
            self.report("")
            while not self.stopping.is_set() and self.client_id():
                try:
                    samples = blocks.get(timeout=5)
                except queue.Empty:
                    raise SoundError("No waterfall: the sound input went quiet") from None
                if samples is not None:
                    self.hear(spectrum, samples, channel)

    def hear(self, spectrum, samples, channel):
        side = 1 if channel == "Right" and samples.shape[1] > 1 else 0
        for level in spectrum.feed(samples[:, side].astype(float)):
            self.waterfall.add(level, self.transmitting())
