"""
Builds Eyetek's installer for the system it runs on: a Velopack Setup.exe
(Windows), .pkg (macOS) or AppImage (Linux), in installers/out/Releases.

    python installers/build.py [--wheels DIR]

What's in it: the launcher (installers/launcher, the app's executable) and
PyApp's executable, which embeds one wheel merged from the four packages'
(merge_wheels.py). On first run, PyApp installs Python and the packages'
dependencies into a hidden folder, with the PyTorch build for the
machine's GPU, if any (uv's --torch-backend auto).

It needs uv, cargo (Rust), vpk (Velopack: `dotnet tool install -g vpk`)
and, unless --wheels has them, the web app built (`just webui-build`).
"""

import argparse
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")

PYAPP_VERSION = "0.31.0"
PYTHON_VERSION = "3.12"
# Velopack's pack id. It names the install's folder, on Windows
# %LOCALAPPDATA%\<id>: there "eyetek" would be Eyetek's own data folder
# (%LOCALAPPDATA%\Eyetek, as Windows ignores case), which uninstalling
# empties. Elsewhere it's eyetek_app.autostart.PACK_ID.
PACK_ID = "eyetek-app" if sys.platform == "win32" else "eyetek"
BUNDLE_ID = "com.humaticlabs.eyetek"  # eyetek_app.autostart.APP_ID
TITLE = "Eyetek"
# What the app is made of (merge_wheels.PACKAGES): not the demo
PACKAGES = ("eyetek", "eyetek-client", "eyetek-mouse", "eyetek-app")
ICONS = os.path.join(ROOT, "webui", "public")

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
EXE = ".exe" if WINDOWS else ""


def run(*command, **kwargs):
    print("+", " ".join(str(c) for c in command), flush=True)
    return subprocess.run(command, check=True, **kwargs)


def build_wheels():
    wheels = os.path.join(OUT, "wheels")
    shutil.rmtree(wheels, ignore_errors=True)
    if not os.path.exists(
        os.path.join(
            ROOT, "packages", "eyetek", "src", "eyetek", "webui", "index.html"
        )
    ):
        sys.exit("Build the web app first: just webui-build")
    for package in PACKAGES:
        run(
            "uv",
            "build",
            "--package",
            package,
            "--wheel",
            "-o",
            wheels,
            cwd=ROOT,
        )
    return wheels


def merge(wheels):
    merged = os.path.join(OUT, "merged")
    shutil.rmtree(merged, ignore_errors=True)
    out = run(
        sys.executable,
        os.path.join(HERE, "merge_wheels.py"),
        wheels,
        merged,
        capture_output=True,
        text=True,
        cwd=ROOT,
    ).stdout.strip()
    return out


def velopack_version(version):
    """PEP 440 to SemVer 2: 0.10.1.dev26+g1cc8ef2 -> 0.10.1-dev.26."""
    version = version.split("+")[0]
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:\.?(dev|a|b|rc)(\d+))?", version)
    if not match:
        sys.exit(f"Can't make a SemVer version of {version}")
    base, tag, number = match.groups()
    return f"{base}-{tag}.{number}" if tag else base


def pyapp_source():
    source = os.path.join(OUT, f"pyapp-{PYAPP_VERSION}")
    if not os.path.isdir(source):
        url = (
            "https://github.com/ofek/pyapp/releases/download/"
            f"v{PYAPP_VERSION}/source.tar.gz"
        )
        archive = source + ".tar.gz"
        print("+ download", url, flush=True)
        urllib.request.urlretrieve(url, archive)
        with tarfile.open(archive) as tar:
            top = tar.getnames()[0].split("/")[0]
            tar.extractall(OUT, filter="data")
        os.replace(os.path.join(OUT, top), source)
        os.remove(archive)
    return source


def build_pyapp(wheel, version):
    env = dict(
        os.environ,
        PYAPP_PROJECT_NAME="eyetek-app",
        PYAPP_PROJECT_VERSION=version,
        PYAPP_PROJECT_PATH=os.path.abspath(wheel),
        PYAPP_EXEC_SPEC="eyetek_app.cli:main",
        PYAPP_PYTHON_VERSION=PYTHON_VERSION,
        PYAPP_UV_ENABLED="1",
        # The PyTorch build for the machine's GPU (CUDA), else for its CPU
        PYAPP_PIP_EXTRA_ARGS="--torch-backend auto",
    )
    source = pyapp_source()
    run("cargo", "build", "--release", "--locked", cwd=source, env=env)
    return os.path.join(source, "target", "release", "pyapp" + EXE)


def build_launcher():
    launcher = os.path.join(HERE, "launcher")
    run("cargo", "build", "--release", "--locked", cwd=launcher)
    return os.path.join(launcher, "target", "release", "eyetek" + EXE)


def info_plist(version):
    """The .app's Info.plist (see docs/development.md, Packaging)."""
    return {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": TITLE,
        "CFBundleDisplayName": TITLE,
        "CFBundleExecutable": "eyetek",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version.split("-")[0],
        "CFBundleVersion": version,
        "CFBundleIconFile": "eyetek",
        "LSMinimumSystemVersion": "12.0",
        "LSUIElement": True,  # a menu bar app: no Dock icon
        "NSHighResolutionCapable": True,
        "NSCameraUsageDescription": (
            "Eyetek tracks your eyes, head and gestures with the camera."
        ),
    }


def mac_icon():
    """An .icns from the web app's 512 px icon (sips and iconutil)."""
    iconset = os.path.join(OUT, "eyetek.iconset")
    shutil.rmtree(iconset, ignore_errors=True)
    os.makedirs(iconset)
    source = os.path.join(ICONS, "icon-512.png")
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            pixels = size * scale
            if pixels > 512:
                continue
            name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
            run(
                "sips",
                "-z",
                str(pixels),
                str(pixels),
                source,
                "--out",
                os.path.join(iconset, name),
                capture_output=True,
            )
    icns = os.path.join(OUT, "eyetek.icns")
    run("iconutil", "-c", "icns", iconset, "-o", icns)
    return icns


def pack(launcher, pyapp, version):
    app = os.path.join(OUT, "app")
    shutil.rmtree(app, ignore_errors=True)
    os.makedirs(app)
    shutil.copy2(launcher, os.path.join(app, "eyetek" + EXE))
    shutil.copy2(pyapp, os.path.join(app, "eyetek-pyapp" + EXE))
    releases = os.path.join(OUT, "Releases")
    command = [
        "vpk",
        "pack",
        "--packId",
        PACK_ID,
        "--packVersion",
        version,
        "--packDir",
        app,
        "--mainExe",
        "eyetek" + EXE,
        "--packTitle",
        TITLE,
        "--packAuthors",
        "Humatic Labs",
        "--outputDir",
        releases,
    ]
    if WINDOWS:
        command += ["--icon", os.path.join(ICONS, "favicon.ico")]
    elif MACOS:
        plist = os.path.join(OUT, "Info.plist")
        with open(plist, "wb") as f:
            plistlib.dump(info_plist(version), f)
        command += [
            "--icon",
            mac_icon(),
            # With the bundle id (vpk takes it or a plist, not both)
            "--plist",
            plist,
        ]
    else:
        command += [
            "--icon",
            os.path.join(ICONS, "icon-512.png"),
            "--categories",
            "Utility;Accessibility",
        ]
    run(*command)
    return releases


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--wheels", help="the four wheels, already built")
    args = parser.parse_args()
    os.makedirs(OUT, exist_ok=True)
    wheel = merge(args.wheels or build_wheels())
    version = os.path.basename(wheel).split("-")[1]
    pyapp = build_pyapp(wheel, version)
    launcher = build_launcher()
    releases = pack(launcher, pyapp, velopack_version(version))
    for name in sorted(os.listdir(releases)):
        size = os.path.getsize(os.path.join(releases, name))
        print(f"{name}  {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
