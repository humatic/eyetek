"""
Merges the wheels of eyetek, eyetek-client, eyetek-mouse and eyetek-app
into one eyetek-app wheel, for PyApp to embed (it embeds one file, and
these aren't on PyPI). The merged wheel's dependencies are theirs, but on
each other, pinned to the versions in uv.lock: an installer installs what
the tests ran with, not whatever PyPI has that day. The three others keep
an .egg-info of their own, with only their names and versions, for
importlib.metadata to find.

    python installers/merge_wheels.py DIST_DIR OUT_DIR [--pins PINS]

DIST_DIR has the four wheels (`just build`), of one version. PINS is
`uv export --frozen --no-hashes --no-emit-workspace --all-packages
--no-dev` (default: run it). Prints the merged wheel's path.
"""

import argparse
import base64
import csv
import glob
import hashlib
import io
import os
import re
import subprocess
import sys
import zipfile


PACKAGES = ("eyetek", "eyetek_client", "eyetek_mouse", "eyetek_app")
NAME = "eyetek-app"
SUMMARY = (
    "Eyetek as one desktop app: its server, Eyetek Mouse and a tray icon, "
    "for the installers"
)


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement):
    return normalize(re.match(r"[A-Za-z0-9._-]+", requirement).group())


def find_wheels(dist_dir):
    """The four wheels, by package; they must share one version."""
    wheels, versions = {}, set()
    for package in PACKAGES:
        found = glob.glob(
            os.path.join(dist_dir, f"{package}-*-py3-none-any.whl")
        )
        if len(found) != 1:
            sys.exit(f"Expected one {package} wheel in {dist_dir}: {found}")
        wheels[package] = found[0]
        versions.add(os.path.basename(found[0]).split("-")[1])
    if len(versions) != 1:
        sys.exit(f"The wheels' versions differ: {sorted(versions)}")
    return wheels, versions.pop()


def read_pins(path=None):
    """{normalized name: (version, marker)} from uv export's output."""
    if path:
        with open(path) as f:
            text = f.read()
    else:
        text = subprocess.run(
            [
                "uv",
                "export",
                "--frozen",
                "--no-hashes",
                "--no-emit-workspace",
                "--all-packages",
                "--no-dev",
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    pins = {}
    for line in text.splitlines():
        match = re.match(r"([A-Za-z0-9._-]+)==([^\s;]+)", line)
        if match:
            pins[normalize(match[1])] = match[2]
    return pins


def metadata_field(metadata, field):
    return [
        line.split(": ", 1)[1]
        for line in metadata.splitlines()
        if line.startswith(f"{field}: ")
    ]


def pinned(requirement, pins):
    """The requirement at its locked version, keeping its marker."""
    spec, _, marker = requirement.partition(";")
    name = requirement_name(spec)
    if name not in pins:
        sys.exit(f"{name} isn't in uv.lock's export")
    # The extras, if any, stay (e.g. "pkg[extra]")
    extras = re.match(r"[A-Za-z0-9._-]+(\[[^\]]*\])?", spec.strip())[1] or ""
    line = f"{name}{extras}=={pins[name]}"
    return f"{line}; {marker.strip()}" if marker else line


def stub_metadata(package, version):
    return (
        "Metadata-Version: 2.4\n"
        f"Name: {normalize(package)}\n"
        f"Version: {version}\n"
        f"Summary: Part of {NAME}\n"
    ).encode()


def record_line(path, data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
    return [path, f"sha256={digest.rstrip(b'=').decode()}", str(len(data))]


def merge(dist_dir, out_dir, pins):
    wheels, version = find_wheels(dist_dir)
    internal = {normalize(p) for p in PACKAGES}
    files = {}  # path in the wheel -> bytes
    requirements, entry_points, licenses = [], [], {}
    for package, path in wheels.items():
        with zipfile.ZipFile(path) as wheel:
            info = f"{package}-{version}.dist-info/"
            for name in wheel.namelist():
                if name.startswith(info + "licenses/"):
                    licenses[name[len(info) :]] = wheel.read(name)
                elif not name.startswith(info):
                    if name in files:
                        sys.exit(f"{name} is in two wheels")
                    files[name] = wheel.read(name)
            metadata = wheel.read(info + "METADATA").decode()
            if package != "eyetek_app":
                # Its name and version, where importlib.metadata finds
                # them: in an .egg-info, as a wheel has one .dist-info
                egg = f"{package}-{version}.egg-info/PKG-INFO"
                files[egg] = stub_metadata(package, version)
            for requirement in metadata_field(metadata, "Requires-Dist"):
                if requirement_name(requirement) not in internal:
                    requirements.append(pinned(requirement, pins))
            if info + "entry_points.txt" in wheel.namelist():
                entry_points.append(
                    wheel.read(info + "entry_points.txt").decode()
                )

    info = f"eyetek_app-{version}.dist-info/"
    lines = [
        "Metadata-Version: 2.4",
        f"Name: {NAME}",
        f"Version: {version}",
        f"Summary: {SUMMARY}",
        "License-Expression: Apache-2.0",
        *(f"License-File: {name[len('licenses/') :]}" for name in licenses),
        "Requires-Python: >=3.12",
        *(f"Requires-Dist: {r}" for r in sorted(set(requirements))),
    ]
    files[info + "METADATA"] = ("\n".join(lines) + "\n").encode()
    files[info + "WHEEL"] = (
        "Wheel-Version: 1.0\n"
        "Generator: eyetek installers/merge_wheels.py\n"
        "Root-Is-Purelib: true\n"
        "Tag: py3-none-any\n"
    ).encode()
    files[info + "entry_points.txt"] = merge_entry_points(entry_points)
    for name, data in licenses.items():
        files[info + name] = data

    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"eyetek_app-{version}-py3-none-any.whl")
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as wheel:
        for name in sorted(files):
            wheel.writestr(name, files[name])
            writer.writerow(record_line(name, files[name]))
        writer.writerow([info + "RECORD", "", ""])
        wheel.writestr(info + "RECORD", record.getvalue())
    return out


def merge_entry_points(texts):
    """Their [console_scripts] (and any other groups), in one file."""
    groups = {}
    group = None
    for text in texts:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                group = groups.setdefault(line, [])
            elif line and group is not None and line not in group:
                group.append(line)
    out = []
    for name, lines in groups.items():
        out += [name, *lines, ""]
    return "\n".join(out).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dist_dir")
    parser.add_argument("out_dir")
    parser.add_argument("--pins", help="uv export's output (default: run it)")
    args = parser.parse_args()
    print(merge(args.dist_dir, args.out_dir, read_pins(args.pins)))


if __name__ == "__main__":
    main()
