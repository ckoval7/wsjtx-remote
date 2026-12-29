# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""WSJT-X's UDP protocol: reading what it reports and building requests to it.

The message layouts are documented in Network/NetworkMessage.hpp in the WSJT-X source.
"""
import re
import struct

MAGIC = 0xADBCCBDA
HEARTBEAT, STATUS, DECODE, CLEAR, REPLY, CLOSE, HALT_TX, FREE_TEXT, LOGGED_ADIF = 0, 1, 2, 3, 4, 6, 8, 9, 12

# A callsign that fits a normal FT8 message. Any other one is sent whole, or as a hash.
STANDARD_CALL = re.compile(r"([A-Z]{0,2}|[A-Z]\d|\d[A-Z])\d[A-Z]{0,3}(/[RP])?")


class Reader:
    """Reads the Qt QDataStream fields WSJT-X uses."""

    def __init__(self, data):
        self.data, self.pos = data, 0

    def take(self, fmt):
        value = struct.unpack_from(">" + fmt, self.data, self.pos)[0]
        self.pos += struct.calcsize(">" + fmt)
        return value

    def text(self):
        size = self.take("I")
        if size == 0xFFFFFFFF:
            return ""
        if self.pos + size > len(self.data):
            raise struct.error("string runs past the datagram")
        raw = self.data[self.pos:self.pos + size]
        self.pos += size
        return raw.decode("utf-8", "replace")


def pack_text(text):
    raw = text.encode()
    return struct.pack(">I", len(raw)) + raw


def build(schema, kind, client_id, body=b""):
    return struct.pack(">III", MAGIC, schema, kind) + pack_text(client_id) + body


def read_header(data):
    """Return (reader, schema, kind, client id), or None if this is not WSJT-X."""
    r = Reader(data)
    if r.take("I") != MAGIC:
        return None
    return r, r.take("I"), r.take("I"), r.text()


def read_status(r):
    s = {"freq": r.take("Q"), "mode": r.text(), "dx_call": r.text(), "report": r.text(),
         "tx_mode": r.text(), "tx_enabled": r.take("?"), "transmitting": r.take("?"),
         "decoding": r.take("?"), "rx_offset": r.take("I"), "tx_offset": r.take("I"),
         "my_call": r.text(), "my_grid": r.text(), "dx_grid": r.text(), "watchdog": False,
         "tx_message": ""}
    try:  # newer fields, missing from old versions
        s["watchdog"] = r.take("?")
        r.text(), r.take("?"), r.take("B"), r.take("I"), r.take("I"), r.text()
        s["tx_message"] = r.text().strip()
    except struct.error:
        pass
    return s


def read_decode(r):
    """Read a decode. 'raw' holds the exact fields a Reply has to repeat."""
    d = {"new": r.take("?")}
    start = r.pos
    d["time_ms"], d["snr"] = r.take("I"), r.take("i")
    r.take("d")  # delta time
    d["offset"] = r.take("I")
    r.text()  # mode marker
    # WSJT-X pads the message and may add decoder notes such as "a9" or "? a1".
    d["message"] = re.sub(r"\s{2,}.*$", "", r.text().strip())
    r.take("?")  # low confidence
    d["raw"] = r.data[start:r.pos]
    return d


def is_callsign(word):
    return bool(re.fullmatch(r"[A-Z0-9/]{3,}", word) and re.search(r"[A-Z]", word)
                and re.search(r"\d", word) and not re.fullmatch(r"[A-R]{2}\d{2}", word))


def parse_message(message):
    """Return (to, sender). 'to' is 'CQ' for a CQ or QRZ call; either may be ''."""
    words = message.replace("<", " ").replace(">", " ").split()
    if words and words[0] in ("CQ", "QRZ"):
        return "CQ", next((w for w in words[1:] if is_callsign(w)), "")
    # "..." is a callsign that WSJT-X could not work out from its hash.
    if len(words) > 1 and (is_callsign(words[0]) or words[0] == "...") and is_callsign(words[1]):
        return words[0], words[1]
    return (words[0] if words else ""), ""


def base_call(call):
    """The callsign without a prefix or suffix, by WSJT-X's rule: the longer part around the slash."""
    left, slash, right = call.partition("/")
    return right if slash and len(right) >= len(left) else left


def last_73(my_call, call):
    """The 73 that WSJT-X writes for a station in Tx 5. A non-standard callsign goes in full, and the
    other one in brackets. If both are non-standard, WSJT-X uses their base callsigns."""
    mine, theirs = (bool(STANDARD_CALL.fullmatch(c)) for c in (my_call, call))
    if mine and theirs:
        return f"{call} {my_call} 73"
    if mine:
        return f"{call} <{my_call}> 73"
    return f"<{call}> {my_call} 73" if theirs else f"{base_call(call)} {base_call(my_call)} 73"


def read_adif(text):
    """Return the first record of an ADIF text as a dictionary of lower-case names."""
    fields, pos = {}, 0
    for match in iter(lambda: re.compile(r"<(\w+)(?::(\d+)[^>]*)?>").search(text, pos), None):
        name, size = match[1].lower(), int(match[2] or 0)
        if name == "eor":
            break
        fields[name] = text[match.end():match.end() + size]
        pos = match.end() + size
    return fields


def period_seconds(mode):
    return 7.5 if mode == "FT4" else 15
