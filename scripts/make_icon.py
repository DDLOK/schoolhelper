"""Regenerates assets/unbeatable.svg, assets/unbeatable.ico (used by PyInstaller) and web/favicon.svg
from the one definition in app/gui/icons.py.   Run:  python scripts/make_icon.py"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from app.gui.icons import APP_SVG, _render  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    _render(APP_SVG, size).scaled(size, size).save(buf, "PNG")
    return bytes(buf.data())


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication([])
    pngs = [png_bytes(s) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in zip(SIZES, pngs):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset + len(blobs))
        blobs += data
    (ROOT / "assets").mkdir(exist_ok=True)
    (ROOT / "assets" / "unbeatable.ico").write_bytes(header + entries + blobs)
    (ROOT / "assets" / "unbeatable.svg").write_text(APP_SVG, encoding="utf-8")
    (ROOT / "web" / "favicon.svg").write_text(APP_SVG, encoding="utf-8")
    print("wrote assets/unbeatable.ico, assets/unbeatable.svg, web/favicon.svg")


if __name__ == "__main__":
    main()
