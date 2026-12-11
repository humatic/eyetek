"""Fetch the release tags, then check the version they give this checkout.

The packages take their version from the newest v* tag this clone has
(hatch-vcs, through `git describe`). A clone missing the newer tags
quietly builds an old version: 0.7.1.dev3 instead of 0.10.1.dev3.
CHANGELOG.md is committed, so it always knows the latest release; this
compares the two, and fails when the tags are behind it.

Run by `just build` and `just check` (and so by CI's build job). A failed
fetch, e.g. offline, is only a warning: the check still runs on the tags
this clone has.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FETCH_TIMEOUT = 30  # seconds


def warn(message):
    print(f"warning: {message}", file=sys.stderr)


def fetch_tags():
    try:
        result = subprocess.run(
            ["git", "fetch", "--tags", "--quiet", "origin"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=FETCH_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        warn(f"couldn't fetch tags from origin ({e})")
        return
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        reason = lines[0].removeprefix("fatal: ") if lines else ""
        reason = reason or f"exit {result.returncode}"
        warn(f"couldn't fetch tags from origin ({reason})")


def parse(version):
    return tuple(int(part) for part in version.split("."))


def changelog_releases():
    """The changelog's released versions, newest first."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    return [parse(v) for v in re.findall(r"^## (\d+\.\d+\.\d+)", text, re.M)]


def nearest_tag():
    """The version of the newest v* tag behind HEAD, or None."""
    result = subprocess.run(
        ["git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    match = re.fullmatch(r"v(\d+\.\d+\.\d+)", result.stdout.strip())
    return parse(match[1]) if match else None


def show(version):
    return ".".join(map(str, version))


def main():
    fetch_tags()
    releases = changelog_releases()
    if not releases:
        return 0
    newest = releases[0]
    # While a release is being prepared, the changelog has its heading
    # before the tag exists, so the previous release's tag is fine too
    previous = releases[1] if len(releases) > 1 else None
    tag = nearest_tag()
    if tag is not None and (tag >= newest or tag == previous):
        return 0
    found = f"v{show(tag)}" if tag else "none"
    print(
        f"error: the newest release tag behind this commit is {found},"
        f" but CHANGELOG.md has {show(newest)}, so the"
        " packages would get the wrong version. This clone is missing"
        " tags: run `git fetch --tags origin` (and, in a shallow clone,"
        " `git fetch --unshallow`).",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
