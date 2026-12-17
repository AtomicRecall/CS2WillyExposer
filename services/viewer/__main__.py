"""CLI: generate the 2D map viewer HTML from a folder of demos.

Usage (from repo root):

    python -m services.viewer demos --image assets/nuke.png
    python -m services.viewer demos --image assets/nuke.png --team "counterstrike Team"
    python -m services.viewer demos --image assets/nuke.png --out viewer.html

Writes a single self-contained HTML file (the radar image is embedded) that you
open in any browser. Defaults: the most common map, the team appearing in the
most demos, and support >= 3.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from services.parser.parse_demo import find_demo_files
from services.viewer.build import build_viewer


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="services.viewer", description=__doc__)
    ap.add_argument("demos", help="Folder (or single .dem) to analyze")
    ap.add_argument("--image", required=True, help="Radar image for the map (PNG/WebP)")
    ap.add_argument("-r", "--recursive", action="store_true", help="Recurse into subfolders")
    ap.add_argument("--team", help="Team (clan) name to show (default: most-seen team)")
    ap.add_argument("--map", dest="map_name", help="Map name, e.g. de_nuke (default: most common)")
    ap.add_argument("--min-support", type=int, default=2, help="Min distinct rounds (default 2)")
    ap.add_argument("--out", default="viewer.html", help="Output HTML path (default viewer.html)")
    ap.add_argument("--debug", action="store_true",
                    help="Overlay calibration reference markers (bomb sites, spawns)")
    ap.add_argument("--no-replay", action="store_true",
                    help="Leave out the 2D round replays (a much smaller page)")
    args = ap.parse_args(argv)

    if not Path(args.image).exists():
        print(f"error: image not found: {args.image}", file=sys.stderr)
        return 2
    try:
        files = [str(f) for f in find_demo_files(args.demos, recursive=args.recursive)]
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not files:
        print(f"No .dem files found under {args.demos}", file=sys.stderr)
        return 1

    html = build_viewer(
        files,
        args.image,
        team=args.team,
        min_support=args.min_support,
        map_name=args.map_name,
        debug=args.debug,
        replay=not args.no_replay,
    )
    out = Path(args.out)
    out.write_text(html, encoding="utf-8")
    print(f"Wrote viewer -> {out.resolve()}")
    print("Open it in a browser.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
