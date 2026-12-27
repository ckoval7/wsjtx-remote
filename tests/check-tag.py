# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Stops a release whose tag doesn't match app/version.py. Usage: check-tag.py v1.2.3"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from version import VERSION  # noqa: E402

if sys.argv[1] != f"v{VERSION}":
    sys.exit(f"The tag is {sys.argv[1]}, but app/version.py says {VERSION}. Change one to match.")
