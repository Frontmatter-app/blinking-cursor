"""Production build script for macOS (.app), Windows (.exe), and Linux bundles via PyInstaller.

Usage:
    uv run --extra build python scripts/build_release.py
"""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "Blinking Cursor"
BUNDLE_ID = "app.blinkingcursor.desktop"
VERSION = "1.0.0"


def _resolve_icon() -> Path | None:
    icons_dir = ROOT / "assets" / "icons"
    if sys.platform == "darwin":
        target = icons_dir / "blinking-cursor.icns"
    elif os.name == "nt":
        target = icons_dir / "blinking-cursor.ico"
    else:
        target = icons_dir / "blinking-cursor.png"

    if not target.is_file():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_icons.py")], check=True)
    return target if target.is_file() else None


def main() -> int:
    sep = ";" if os.name == "nt" else ":"
    locales_src = ROOT / "blinking_cursor" / "locales"
    sounds_src = ROOT / "blinking_cursor" / "features" / "sound_effects" / "assets"
    entry = ROOT / "blinking_cursor" / "__main__.py"
    icon_path = _resolve_icon()

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        APP_NAME,
        "--osx-bundle-identifier",
        BUNDLE_ID,
        "--add-data",
        f"{locales_src}{sep}blinking_cursor/locales",
        "--add-data",
        f"{sounds_src}{sep}blinking_cursor/features/sound_effects/assets",
        "--collect-submodules",
        "blinking_cursor.features",
    ]
    if icon_path is not None:
        cmd.extend(["--icon", str(icon_path)])
    cmd.append(str(entry))

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)

    if sys.platform == "darwin":
        plist_path = ROOT / "dist" / f"{APP_NAME}.app" / "Contents" / "Info.plist"
        if plist_path.is_file():
            with plist_path.open("rb") as fh:
                plist = plistlib.load(fh)
            plist["CFBundleName"] = APP_NAME
            plist["CFBundleDisplayName"] = APP_NAME
            plist["CFBundleIdentifier"] = BUNDLE_ID
            plist["CFBundleShortVersionString"] = VERSION
            plist["CFBundleVersion"] = VERSION
            plist["NSHighResolutionCapable"] = True
            with plist_path.open("wb") as fh:
                plistlib.dump(plist, fh)
            print(f"Updated macOS Info.plist at {plist_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
