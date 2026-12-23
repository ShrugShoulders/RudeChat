#!/usr/bin/env python3
"""Print the newest glibc version a bundle needs, and fail when it is newer than a ceiling.

Usage: glibc_floor.py <bundle folder> [ceiling]      (for example: glibc_floor.py dist/rudechat 2.36)

Every file in the bundle is searched for the version names the dynamic linker checks (``GLIBC_2.34`` and so
on). The newest one is the oldest glibc the bundle runs on: a distribution with an older glibc answers
"version GLIBC_x not found". The result goes to the job summary, so the minimum is on record for each release,
and a change that quietly raises it can be seen, or stopped by the ceiling.
"""
import os
import re
import sys

VERSION = re.compile(rb"GLIBC_(\d+)\.(\d+)(?:\.(\d+))?(?![\w.])")  # GLIBC_PRIVATE and GLIBC_ABI_* have no number


def parse(text):
    return tuple(int(part) for part in text.split("."))


def newest_in(path):
    """The newest (version, file) pair named in ``path``, or None."""
    best = None
    try:
        with open(path, "rb") as handle:
            if handle.read(4) != b"\x7fELF":
                return None
            handle.seek(0)
            data = handle.read()
    except OSError:
        return None
    for match in VERSION.finditer(data):
        version = tuple(int(part) for part in match.groups() if part is not None)
        if best is None or version > best:
            best = version
    return best


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = sys.argv[1]
    ceiling = parse(sys.argv[2]) if len(sys.argv) > 2 else None
    if not os.path.isdir(root):
        print(f"FAIL: {root} is not a folder")
        return 1

    found = {}
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                continue
            version = newest_in(path)
            if version:
                found[path] = version
    if not found:
        print("FAIL: no GLIBC_ versions found. Is this a Linux bundle?")
        return 1

    top = max(found.values())
    needing = sorted(path for path, version in found.items() if version == top)
    top_text = ".".join(str(part) for part in top)
    lines = [f"The bundle needs glibc {top_text} or newer.", "Files that need it:"]
    lines += [f"  {os.path.relpath(path, root)}" for path in needing[:15]]
    if len(needing) > 15:
        lines.append(f"  ... and {len(needing) - 15} more")
    report = "\n".join(lines)
    print(report)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"### Minimum glibc\n\nThe bundle needs **glibc {top_text}** or newer.\n")

    if ceiling is not None and top > ceiling:
        print(f"FAIL: glibc {top_text} is newer than the ceiling {sys.argv[2]}. Older distributions could not run it.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
