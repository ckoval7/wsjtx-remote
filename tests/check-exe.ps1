# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT

# Runs a freshly built exe: its self-test first, then a real start that has to serve the phone page.
param([Parameter(Mandatory)] [string] $Exe)
$ErrorActionPreference = "Stop"
$log = Join-Path $env:LOCALAPPDATA "WSJT-X Remote\helper.log"

$test = Start-Process $Exe "--self-test" -PassThru -Wait
if ($test.ExitCode -ne 0) {
    if (Test-Path $log) { Get-Content $log }
    throw "The self-test failed with exit code $($test.ExitCode)"
}

$running = Start-Process $Exe -PassThru
try {
    $page = $null
    foreach ($attempt in 1..30) {
        try {
            $page = Invoke-WebRequest "http://127.0.0.1:8073/" -TimeoutSec 2
            break
        } catch { Start-Sleep 1 }
    }
    if (-not $page -or $page.Content -notmatch "WSJT-X") { throw "The phone page did not come up" }
    foreach ($path in "static/app.js", "certificate") {
        Invoke-WebRequest "http://127.0.0.1:8073/$path" -TimeoutSec 5 | Out-Null
    }
} finally {
    Get-Content $log
    # The exe starts a second copy of itself, so stop both.
    taskkill /PID $running.Id /T /F | Out-Null
}
Write-Output "The exe runs."
