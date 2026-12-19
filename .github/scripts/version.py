#!/usr/bin/env python3
"""Read RudeChat's version and hand it to the build workflow.

The version is typed in one place, src/rudechat4/__init__.py. It looks like 4.2.1, or 4.2.1-3 for
the third revision of 4.2.1. The release tag is the same with a "v" in front.

On a tag build, this fails if the tag and the version don't match.
"""
import os
import pathlib
import re
import sys

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "src" / "rudechat4" / "__init__.py"


def read_version():
    found = re.search(r'^__version__ = "(\d+\.\d+\.\d+)(?:-([1-9]\d*))?"$', SOURCE.read_text(encoding="utf-8"), re.M)
    if not found:
        sys.exit(f'{SOURCE} needs a line like __version__ = "4.2.1" or __version__ = "4.2.1-3"')
    return found.group(1), found.group(2)


def main():
    base, revision = read_version()
    version = f"{base}-{revision}" if revision else base

    if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ.get("GITHUB_REF_NAME") != f"v{version}":
        sys.exit(f"The tag is {os.environ.get('GITHUB_REF_NAME')}, but the code says {version}. "
                 f"The tag has to be v{version}.")

    values = {
        "VERSION": version,
        "VERSION_BASE": base,                  # For .rpm and Arch, which don't allow "-" in a version
        "VERSION_REVISION": revision or "1",   # Their separate release number
        "EBUILD_VERSION": f"{base}-r{revision}" if revision else base,
    }
    lines = "".join(f"{name}={value}\n" for name, value in values.items())
    print(lines, end="")
    if os.environ.get("GITHUB_ENV"):
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
            env.write(lines)


if __name__ == "__main__":
    main()
