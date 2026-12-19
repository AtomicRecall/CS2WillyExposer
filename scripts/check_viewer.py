"""Acceptance check for viewer edits: JS syntax + a real viewer build.

Usage (repo root):
  .venv\\Scripts\\python scripts\\check_viewer.py [--expect "css or js text" ...]

Exits 0 only if the template JS parses (node --check), the viewer builds from
demos/ into a temp folder, and every --expect string appears in the built page.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", action="append", default=[], help="text that must be in the built page")
    args = ap.parse_args()
    env = dict(os.environ, PYTHONIOENCODING="utf-8")

    src = (ROOT / "services" / "viewer" / "build.py").read_text(encoding="utf-8")
    js = src.split("<script>")[1].split("</script>")[0].replace("__DATA__", "{}")
    with tempfile.TemporaryDirectory() as tmp:
        jsf = Path(tmp) / "v.js"
        jsf.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(jsf)], capture_output=True, text=True)
        if r.returncode:
            print("JS SYNTAX ERROR:\n" + r.stderr)
            return 1
        out = Path(tmp) / "viewer.html"
        r = subprocess.run(
            [sys.executable, "-m", "services.viewer", "demos", "--image", "assets/nuke.png", "--out", str(out)],
            cwd=ROOT, capture_output=True, text=True, env=env,
        )
        if r.returncode or not out.exists():
            print("BUILD FAILED:\n" + (r.stdout + r.stderr)[-1500:])
            return 1
        page = out.read_text(encoding="utf-8")
    missing = [e for e in args.expect if e not in page]
    if missing:
        print("MISSING in built page:", *missing, sep="\n  ")
        return 1
    print("CHECK OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
