# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Works out where a station is from its callsign and grid square.

The country comes from AD1C's cty.dat, the file WSJT-X uses too. The US state comes from
us_states.txt. Both are in the data folder.
"""
import logging
import math
import re
from pathlib import Path

import settings

log = logging.getLogger("places")

SHIPPED = Path(__file__).parent / "data"
GRID = re.compile(r"[A-R]{2}\d{2}([A-X]{2})?", re.I)
# Endings that say how a station is operating, not where.
OPERATING = re.compile(r"[0-9AMPQR]|QRP|F[DF]|[AM]M|L[HT]|LGT")
STATE_ACTIVATION = re.compile(r"W1AW/\d([A-Z]{2})")  # the ARRL's station visiting a state, as in W1AW/9IN
# Too big for the middle of the country to say much about where a station is.
VAST = {"K", "VE", "UA", "UA9", "BY", "PY", "VK", "LU", "UN", "VU", "CE9"}
SHORTER = (("Islands", "Is."), ("Island", "Is."), ("United States", "USA"), ("Fed. Rep. of ", ""),
           ("Asiatic Turkey", "Turkey"), ("Republic", "Rep."), ("European ", "EU "),
           ("Asiatic ", "AS "), (" and ", " & "))


def read_countries(text):
    """Return ({prefix: country}, {callsign: country}) from cty.dat."""
    prefixes, calls = {}, {}
    for block in text.split(";"):
        fields = block.split(":", 8)
        if len(fields) < 9 or fields[7].strip().startswith("*"):  # * is not a DXCC entity
            continue
        name = fields[0].strip()
        for long, short in SHORTER:
            name = name.replace(long, short)
        try:
            country = {"name": name, "prefix": fields[7].strip(),
                       "at": (float(fields[4]), -float(fields[5]))}  # the file counts west as positive
        except ValueError:
            continue
        for alias in fields[8].split(","):
            match = re.match(r"\s*(=?)([A-Z0-9/]+)", alias)
            if match:
                (calls if match[1] else prefixes).setdefault(match[2], country)
    return prefixes, calls


def read_states(text):
    """Return {grid square: 'OH/PA/WV'} from us_states.txt."""
    return dict(re.findall(r"^([A-R]{2}\d\d) (\S+)$", text, re.M))


def grid_in(message):
    """Return the grid square a message ends with, or ''."""
    word = message.split()[-1] if message.strip() else ""
    return word if len(word) == 4 and GRID.fullmatch(word) and word != "RR73" else ""


def middle(grid):
    """Return the latitude and longitude of the middle of a grid square."""
    grid = grid.upper()
    north = (ord(grid[1]) - 65) * 10 - 90 + int(grid[3])
    east = (ord(grid[0]) - 65) * 20 - 180 + int(grid[2]) * 2
    if len(grid) == 6:
        return north + (ord(grid[5]) - 64.5) / 24, east + (ord(grid[4]) - 64.5) / 12
    return north + 0.5, east + 1


def path_between(here, there):
    """Return (kilometres, degrees from north) along the shortest path."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*here, *there))
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    y = math.cos(lat2) * math.sin(lon2 - lon1)
    z = math.sin(lat1) * math.sin(lat2) + math.cos(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return 6371 * math.atan2(math.hypot(x, y), z), math.degrees(math.atan2(y, x)) % 360


class Places:
    def __init__(self):
        self.miles = False
        self.stamp = None
        self.prefixes, self.calls = {}, {}
        self.states = read_states(self.read(SHIPPED / "us_states.txt"))
        self.load(SHIPPED / "cty.dat")

    @staticmethod
    def read(path):
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            log.warning("Can't read %s (%s)", path.name, error.strerror)
            return ""

    def load(self, path):
        prefixes, calls = read_countries(self.read(path))
        if prefixes:
            self.prefixes, self.calls = prefixes, calls

    def refresh(self, client_id):
        """Follow WSJT-X's choice of miles, and any newer cty.dat it has downloaded."""
        try:
            self.miles = settings.read(client_id).get("Miles", "").strip().lower() == "true"
            newer = settings.folder(client_id) / "cty.dat"
            stamp = newer.stat().st_mtime_ns
        except OSError:
            return
        if stamp != self.stamp:
            self.stamp = stamp
            self.load(newer)
            log.info("Using WSJT-X's own cty.dat")

    def country(self, call):
        """Return the country of a callsign, or None."""
        call = call.upper()
        if STATE_ACTIVATION.fullmatch(call):
            call = "W1AW"  # or 9IN would read as Zambia
        while True:
            if call.endswith(("/MM", "/AM")):  # at sea or in the air
                return None
            if call in self.calls:
                return self.calls[call]
            rest, slash, ending = call.rpartition("/")
            if not slash or not OPERATING.fullmatch(ending):
                break
            call = rest
        first, slash, second = call.partition("/")
        prefix = (first if len(second) >= len(first) else second) if slash else call
        for end in range(len(prefix), 0, -1):
            found = self.prefixes.get(prefix[:end])
            if found:
                if found["prefix"] == "KG4" and len(prefix) not in (3, 5):
                    return self.prefixes.get("K")  # only KG4xx calls are at Guantanamo Bay
                return found
        return None

    def describe(self, call, grid, my_grid):
        """Return {'place': 'OH/PA/WV', 'path': '1,234 km · 298°'}. Either may be ''."""
        country = self.country(call)
        place = country["name"] if country else ""
        grid = grid.upper() if GRID.fullmatch(grid or "") else ""
        if country and country["prefix"] == "K":
            visiting = STATE_ACTIVATION.fullmatch(call.upper())
            place = visiting[1] if visiting else self.states.get(grid[:4], place)
        there, about = (middle(grid), "") if grid else (None, "~")
        if not grid and country and country["prefix"] not in VAST:
            there = country["at"]
        if not there or not GRID.fullmatch(my_grid or ""):
            return {"place": place, "path": ""}
        distance, bearing = path_between(middle(my_grid), there)
        if self.miles:
            distance /= 1.609344
        distance = round(distance, -2) if about else round(distance)
        return {"place": place, "path": f"{about}{distance:,.0f} {'mi' if self.miles else 'km'}"
                                        f" \u00b7 {round(bearing) % 360}\u00b0"}
