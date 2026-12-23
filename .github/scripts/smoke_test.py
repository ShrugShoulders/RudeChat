#!/usr/bin/env python3
"""Start a bundled app and fail if it exits before the wait is over.

Usage: smoke_test.py <binary> [seconds]

A bundle built with --windowed has no console, so a missing module or data file at start-up
shows up only as an app that closes at once. The first-run window keeps a healthy app alive,
so a process that is still running after the wait counts as a pass. The app runs with Qt's
offscreen platform, so it needs no display. That checks imports, bundled data and the Python
side of start-up. It does not load the native window plugin.

Set SMOKE_QT_PLATFORM=xcb, and run under a virtual display (xvfb-run), to load the real X11 plugin
and the system libraries it needs.
"""
import os
import subprocess
import sys
import tempfile
import time


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    binary = sys.argv[1]
    wait = float(sys.argv[2]) if len(sys.argv) > 2 else 15

    if not os.path.exists(binary):
        print(f"FAIL: {binary} does not exist")
        return 1

    env = dict(os.environ, QT_QPA_PLATFORM=os.environ.get("SMOKE_QT_PLATFORM", "offscreen"))
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as output:
        process = subprocess.Popen([binary], stdout=output, stderr=subprocess.STDOUT, env=env)
        deadline = time.time() + wait
        exited_early = False
        while time.time() < deadline:
            if process.poll() is not None:
                exited_early = True
                break
            time.sleep(0.25)

        if not exited_early:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

        output.seek(0)
        text = output.read()

    if exited_early:
        print(f"FAIL: the app exited with code {process.returncode} before {wait:g} s had passed.")
        print("---- app output ----")
        print(text[-4000:] or "(no output)")
        return 1

    print(f"PASS: the app was still running after {wait:g} s.")
    if text.strip():
        print("---- app output ----")
        print(text[-1500:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
