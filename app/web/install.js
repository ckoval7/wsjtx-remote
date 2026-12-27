// SPDX-FileCopyrightText: 2026 Corey Koval
// SPDX-License-Identifier: MIT
"use strict";
// The helper puts the secure page one port above this one.
document.getElementById("secure").href = `https://${location.hostname}:${Number(location.port) + 1}/`;
