# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Reads WSJT-X's own settings file. Never writes to it."""
import os
import re
from pathlib import Path


def is_wsjtx(client_id):
    """Is this WSJT-X's name for itself? That is "WSJT-X" or "WSJT-X - name"."""
    return bool(re.fullmatch(r"WSJT-X( - [\w .-]+)?", client_id))


def folder(client_id):
    """Where WSJT-X keeps its settings and log. Raises OSError if that can't be right."""
    if not is_wsjtx(client_id):  # it came off the network
        raise OSError(f"'{client_id}' is not a WSJT-X name")
    return Path(os.environ.get("LOCALAPPDATA", "")) / client_id


def read(client_id):
    """Return the [Configuration] section as a dictionary of raw values."""
    text = (folder(client_id) / f"{client_id}.ini").read_text(encoding="utf-8", errors="replace")
    section = re.search(r"^\[Configuration\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    return dict(re.findall(r"^([^=\n]+)=(.*)$", section[1], re.M)) if section else {}


def texts(raw):
    """Decode a Qt string or list of strings. Items may be quoted to protect commas."""
    if raw.strip().startswith("@"):  # Qt's mark for an empty or binary value
        return []
    items = re.findall(r'\s*("(?:\\.|[^"\\])*"|[^,]+)\s*(?:,|$)', raw)
    return [item for item in map(plain, items) if item]


def plain(value):
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] == '"':
        value = value[1:-1]
    value = re.sub(r"\\x([0-9a-fA-F]{1,4})", lambda m: chr(int(m[1], 16)), value)
    return re.sub(r"\\(.)", r"\1", value)
