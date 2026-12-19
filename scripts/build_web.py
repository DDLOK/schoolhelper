"""Packages the maths engine for the browser:  python scripts/build_web.py

Writes web/mathpkg.json = {"version": ..., "files": {"app/math_engine/x.py": "<source>", ...}}.
The web page unpacks these files into Pyodide's virtual file system, so the website runs the SAME code as the
desktop app (single source of truth: app/math_engine). service.py is left out: it uses multiprocessing, which does
not exist in the browser; the web worker enforces the timeout instead.

`python scripts/build_web.py --check` exits with 1 if web/mathpkg.json is out of date (used by the test-suite).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "app" / "math_engine"
OUT = ROOT / "web" / "mathpkg.json"
EXCLUDE = {"service.py"}


def build() -> str:
    files: dict[str, str] = {"app/__init__.py": ""}
    for path in sorted(SRC.glob("*.py")):
        if path.name in EXCLUDE:
            continue
        files[f"app/math_engine/{path.name}"] = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    files["web_bridge.py"] = (ROOT / "scripts" / "web_bridge.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    return json.dumps({"files": files}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def main() -> int:
    text = build()
    if "--check" in sys.argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print("web/mathpkg.json is out of date: run  python scripts/build_web.py")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(text) // 1024} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
