# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Run every test_*.py side by side. Each one is a script that fails by raising."""
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def run(test):
    started = time.time()
    try:
        done = subprocess.run([sys.executable, test.name], cwd=test.parent, capture_output=True, text=True,
                              timeout=120, check=False)
        failed, output = done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired as error:
        failed, output = True, f"Timed out\n{error.stdout}"
    print(f"{'FAILED' if failed else 'ok':7}{test.name}  {time.time() - started:.0f} s", flush=True)
    return output if failed else ""


tests = sorted(Path(__file__).resolve().parent.glob("test_*.py"))
with ThreadPoolExecutor(4) as pool:  # they check timing, so don't crowd the machine
    problems = [problem for problem in pool.map(run, tests) if problem]
print("\n\n".join(problems))
sys.exit(bool(problems))
