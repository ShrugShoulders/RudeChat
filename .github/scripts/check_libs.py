#!/usr/bin/env python3
"""List the system libraries a bundle needs and the machine does not have.

Usage: check_libs.py <bundle folder> [--optional <file name>]...

A file named with --optional (a plugin Qt skips when it can't load, such as the GTK theme) is listed but
not counted.

Run it on a machine that has only the libraries the package declares (its ``Requires:``). Every program and
library in the bundle is given to ``ldd``, with the bundle's own library folders on the search path, the way
PyInstaller sets them at start-up. Anything ``ldd`` reports as "not found" is a library the package would need
to require and doesn't. The offscreen smoke test cannot see these, because it never loads the X11 plugin.
"""
import os
import subprocess
import sys


def is_elf(path):
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == b"\x7fELF"
    except OSError:
        return False


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = os.path.abspath(sys.argv[1])
    optional = {sys.argv[i + 1] for i, arg in enumerate(sys.argv) if arg == "--optional" and i + 1 < len(sys.argv)}
    if not os.path.isdir(root):
        print(f"FAIL: {root} is not a folder")
        return 1

    files, folders = [], set()
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.islink(path) or not is_elf(path):
                continue
            files.append(path)
            if ".so" in name:
                folders.add(folder)
    env = dict(os.environ, LD_LIBRARY_PATH=os.pathsep.join(sorted(folders)))

    missing = {}
    skipped = {}
    for path in sorted(files):
        result = subprocess.run(["ldd", path], capture_output=True, text=True, env=env, check=False)
        for line in result.stdout.splitlines():
            if "not found" in line:
                library = line.split("=>")[0].strip()
                target = skipped if os.path.basename(path) in optional else missing
                target.setdefault(library, []).append(os.path.relpath(path, root))

    print(f"Checked {len(files)} files.")
    for library, users in sorted(skipped.items()):
        print(f"  (optional) {library} is missing for {', '.join(users)}")
    if not missing:
        print("PASS: every library the bundle links to was found.")
        return 0
    print("FAIL: libraries the bundle needs, that this machine does not have:")
    for library, users in sorted(missing.items()):
        shown = ", ".join(users[:3]) + (f" and {len(users) - 3} more" if len(users) > 3 else "")
        print(f"  {library}  (needed by {shown})")
    print("Add the package that provides each one to Requires: in the .rpm, or to the Debian Depends:.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
