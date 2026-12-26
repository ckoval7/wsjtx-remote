# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Knows who has been worked before, by the rule WSJT-X uses.

WSJT-X's "worked before" means the same full callsign on the same band. The mode counts
only when "Highlight by Mode" is ticked in its settings. It looks in its own log and in
any extra history files chosen there, and so does this. Nothing here writes to a log.
"""
import logging
import re

import settings

log = logging.getLogger("worked")

BANDS = (("160M", 1.8, 2), ("80M", 3.5, 4), ("60M", 5.06, 5.45), ("40M", 7, 7.3),
         ("30M", 10.1, 10.15), ("20M", 14, 14.35), ("17M", 18.068, 18.168), ("15M", 21, 21.45),
         ("12M", 24.89, 24.99), ("10M", 28, 29.7), ("6M", 50, 54), ("4M", 70, 71),
         ("2M", 144, 148), ("1.25M", 222, 225), ("70CM", 420, 450))
FIELD = re.compile(r"<(CALL|BAND|MODE|SUBMODE):(\d+)(?::[^>]*)?>", re.I)


def band_of(hertz):
    """Return the ADIF band name, or '' outside the bands above."""
    return next((name for name, low, high in BANDS if low <= hertz / 1e6 <= high), "")


def contacts(text):
    """Return the (call, band, mode) of every contact in an ADIF text."""
    found = set()
    body = re.split(r"<eoh>", text, maxsplit=1, flags=re.I)[-1]
    for record in re.split(r"<eor>", body, flags=re.I):
        fields = {}
        for match in FIELD.finditer(record):
            value = record[match.end():match.end() + int(match[2])]
            fields.setdefault(match[1].upper(), value.strip().upper())
        if fields.get("CALL"):
            found.add(contact(fields))
    return found


def contact(fields):
    mode = fields.get("MODE", "")
    if mode in ("", "MFSK"):  # FT4 is logged as a kind of MFSK
        mode = fields.get("SUBMODE", "")
    return fields["CALL"], fields.get("BAND", ""), mode


class WorkedBefore:
    def __init__(self):
        self.by_mode = False
        self.problem = ""
        self.files = {}  # path -> (time and size when read, contacts)
        self.contacts = set()
        self.added = frozenset()  # logged while running, in case a log file can't be read again
        self.index = frozenset()

    def add(self, record):
        """Count a contact WSJT-X has just logged. Takes the fields of an ADIF record."""
        fields = {name.upper(): value.strip().upper() for name, value in record.items()}
        if fields.get("CALL"):
            self.added = self.added | {contact(fields)}  # never changed in place, as a thread may read it
            self.rebuild()

    def refresh(self, client_id):
        """Read whatever has changed on disk. Slow with a long log, so run it on a thread."""
        try:
            chosen = settings.read(client_id)
            primary, extra = self.sources(client_id, chosen)
        except OSError as error:
            self.report(f"Can't read WSJT-X's settings, so worked stations are still listed ({error})")
            return
        problem = ""
        files = {}
        for path in [primary, *extra]:
            before = self.files.get(path)
            try:
                about = path.stat()
                stamp = about.st_mtime_ns, about.st_size
                files[path] = before if before and before[0] == stamp else (
                    stamp, contacts(path.read_text(encoding="utf-8", errors="replace")))
            except FileNotFoundError:
                if path != primary:  # a new station has no log yet
                    problem = f"Can't find {path.name}"
            except OSError as error:
                problem = f"Can't read {path.name} ({error.strerror})"
                if before:
                    files[path] = before
        by_mode = chosen.get("HighlightByMode", "").strip().lower() == "true"
        if files != self.files or by_mode != self.by_mode:
            self.files, self.by_mode = files, by_mode
            self.contacts = set().union(*(found for _, found in files.values()))
            self.rebuild()
            log.info("Worked before: %d stations in %d log file(s)",
                     len({call for call, _, _ in self.contacts}), len(files))
        self.report(problem)

    @staticmethod
    def sources(client_id, chosen):
        """Return WSJT-X's log, and the other logs it was told to look in."""
        home = settings.folder(client_id)
        name = settings.plain(chosen.get("AdifLogFile", "")) or "wsjtx_log.adi"
        extra = [home / path for path in settings.texts(chosen.get("SupplementalHistoryFiles", ""))]
        for key, raw in chosen.items():
            match = re.fullmatch(r"SupplementalHistoryFolders\\(\d+)\\Path", key)
            for path in settings.texts(raw) if match else ():
                deep = chosen.get(f"SupplementalHistoryFolders\\{match[1]}\\IncludeSubfolders", "")
                found = (home / path).glob("**/*" if deep.strip() == "true" else "*")
                extra += [file for file in found if file.suffix.lower() in (".adi", ".adif")]
        return home / name, sorted(set(extra))

    def report(self, problem):
        if problem and problem != self.problem:
            log.warning("%s", problem)
        self.problem = problem

    def rebuild(self):
        self.index = frozenset((call, band, mode if self.by_mode else "")
                               for call, band, mode in self.contacts | self.added)

    def __call__(self, call, hertz, mode):
        """Has this station been worked on this band?"""
        return (call.upper(), band_of(hertz), mode.upper() if self.by_mode else "") in self.index
