"""Generate cross-platform app icons (.icns, .ico, .png) from build_app_icon()."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = ROOT / "assets" / "icons"


def _write_ico(path: Path, png_by_size: dict[int, bytes]) -> None:
    """Write a multi-resolution Windows .ico containing PNG frames (pure Python)."""
    sizes = sorted(png_by_size.keys())
    header = struct.pack("<HHH", 0, 1, len(sizes))
    entries = bytearray()
    data = bytearray()
    offset = 6 + 16 * len(sizes)
    for sz in sizes:
        payload = png_by_size[sz]
        dim = 0 if sz >= 256 else sz
        entries.extend(
            struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset)
        )
        data.extend(payload)
        offset += len(payload)
    path.write_bytes(header + bytes(entries) + bytes(data))


def generate_icons(out_dir: Path = ICONS_DIR) -> dict[str, Path]:
    """Render and save PNG, Windows ICO, and macOS ICNS icons."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QBuffer, QIODevice
    from PyQt6.QtWidgets import QApplication

    from blinking_cursor.core.platform_app import build_app_icon

    _app = QApplication.instance() or QApplication([])
    icon = build_app_icon()
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, Path] = {}

    png_by_size: dict[int, bytes] = {}
    for sz in (16, 32, 48, 64, 128, 256, 512):
        pm = icon.pixmap(sz, sz)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pm.save(buf, "PNG")
        raw = bytes(buf.data())
        if sz in (16, 32, 48, 64, 128, 256):
            png_by_size[sz] = raw
        if sz in (128, 256, 512):
            p = out_dir / (f"blinking-cursor-{sz}.png" if sz != 512 else "blinking-cursor.png")
            p.write_bytes(raw)
            outputs[f"png_{sz}"] = p

    ico_path = out_dir / "blinking-cursor.ico"
    _write_ico(ico_path, png_by_size)
    outputs["ico"] = ico_path

    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = out_dir / "BlinkingCursor.iconset"
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir(parents=True, exist_ok=True)
        for sz in (16, 32, 128, 256, 512):
            icon.pixmap(sz, sz).save(str(iconset / f"icon_{sz}x{sz}.png"), "PNG")
            icon.pixmap(sz * 2, sz * 2).save(str(iconset / f"icon_{sz}x{sz}@2x.png"), "PNG")
        icns_path = out_dir / "blinking-cursor.icns"
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
            check=True,
        )
        shutil.rmtree(iconset, ignore_errors=True)
        outputs["icns"] = icns_path

    return outputs


def main() -> int:
    generated = generate_icons()
    for kind, path in generated.items():
        print(f"Generated {kind}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
