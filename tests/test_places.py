# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
import fake  # noqa: F401, puts the app folder on the path
import time
import places

t = time.time()
p = places.Places()
print("loaded in %.2f s" % (time.time() - t), len(p.prefixes), len(p.calls), len(p.states))
D = lambda c, g="": p.describe(c, g, "FM19RC")
for c, g in [
    ("KF8CNK", "EN81"),
    ("KC5RCT", "EM34"),
    ("N8DBS", "EN90"),
    ("W1AW/9IN", ""),
    ("VP8LP", ""),
    ("3Y0J", ""),
    ("NF3R", ""),
    ("V5/HB9SHD", ""),
    ("VE3OUO", "FN25"),
    ("KH6ABC", "BL11"),
    ("KL7AA", "BP51"),
    ("G4ABC/P", "IO91"),
    ("EA8/DL1ABC", ""),
    ("W1AW/KP4", ""),
    ("JA1XYZ", "PM95"),
    ("K1ABC/MM", ""),
]:
    print(c, g, D(c, g))
# WSJT-X's own figures, read from its window on Corey's PC
assert D("KF8CNK", "EN81") == {"place": "OH/MI", "path": "609 km · 298°"}  # it says 608
assert D("KC5RCT", "EM34")["path"] == "1,550 km · 256°"  # it says 1548
C = lambda c: (p.country(c) or {"name": None})["name"]
assert (
    C("KG4AB") == "Guantanamo Bay"
    and C("KG4ABC") == "USA"
    and C("K1ABC/MM") is None
    and C("QQ") is None
    and C("F/K3CPK") == "France"
    and C("K3CPK/4") == "USA"
)
assert (
    D("W1AW/9IN") == {"place": "IN", "path": ""}
    and D("NF3R") == {"place": "USA", "path": ""}
    and D("VP8LP")["path"].startswith("~")
)
assert (
    places.grid_in("K1ABC VP8LP RR73") == ""
    and places.grid_in("CQ K1ABC FN42") == "FN42"
    and places.grid_in("K3CPK N8DBS R-09") == ""
)
assert p.describe("VP8LP", "GD18", "")["path"] == ""
p.miles = True
assert D("KF8CNK", "EN81")["path"] == "378 mi · 298°", D("KF8CNK", "EN81")
print("PLACES OK")
