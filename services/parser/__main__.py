"""CLI for the standalone demo parser.

Usage (from repo root, with the venv active or via .venv/Scripts/python):

    python -m services.parser summary path/to/match.dem
    python -m services.parser summary path/to/match.dem --json out.json
    python -m services.parser inspect path/to/match.dem
    python -m services.parser inspect path/to/match.dem --json raw.json

`summary`  -> normalized rounds/util/kills/bomb, printed readably (+ optional JSON).
`inspect`  -> raw header, event list, and sample rows exactly as demoparser2 returns them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from services.parser.inspect_demo import inspect_demo
from services.parser.parse_demo import (
    DemoResult,
    DemoSummary,
    find_demo_files,
    parse_demos,
)


def _json_default(obj: Any) -> Any:
    # pandas / numpy scalars -> plain python
    if hasattr(obj, "item"):
        try:
            return obj.item()
        except Exception:  # noqa: BLE001
            pass
    return str(obj)


def _dump_json(data: Any, out: str | None) -> None:
    text = json.dumps(data, indent=2, default=_json_default)
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"\nWrote JSON -> {out}")
    else:
        print(text)


def _defuse_txt(d: dict) -> str:
    """'defuse pZ_ 57s kit x11 DONE' for one (folded) defuse attempt."""
    txt = f"defuse {d['name']} {d['time']:.0f}s"
    if d["kit"]:
        txt += " kit"
    if d["taps"] > 1:
        txt += f" x{d['taps']}"
    return txt + (" DONE" if d["done"] else "")


def _print_summary(summary: DemoSummary, show_rounds: bool = True) -> None:
    c = summary.counts()
    print("=" * 70)
    print(f"Demo:      {summary.path}")
    print(f"Map:       {summary.map_name}")
    print(f"Tickrate:  {summary.tickrate}")
    print(f"Events in demo: {len(summary.available_events)}")
    if summary.teams:
        for clan, players in summary.teams.items():
            print(f"Team: {clan}  ({', '.join(players)})")
    print(
        f"Totals: {c['rounds']} rounds "
        f"({c['pistol_rounds']} pistol) | "
        f"{c['util_events']} util | {c['kills']} kills | {c['bomb_plants']} plants"
    )
    print("=" * 70)

    if not show_rounds:
        return

    for r in summary.rounds:
        tag = " [PISTOL]" if r.is_pistol else ""
        won = r.winner_team or r.winner_side
        winner = f"win:{won}" if won else "win:?"
        bomb = ""
        if r.bomb is not None:
            t = r.bomb.time_in_round
            bomb = f" | plant@{t}s site={r.bomb.site}"
        print(
            f"\nRound {r.round_no:>2}{tag} (raw {r.raw_round_no})  {winner}  reason={r.reason}"
            f"  (freeze_tick={r.freeze_end_tick}, end_tick={r.end_tick}){bomb}"
        )
        if r.economy:
            print("  buy: " + " | ".join(
                f"{side} {e['buy']} (${e['equip']} gear/player, spent {round(100 * e['share'])}%)"
                for side, e in sorted(r.economy.items())))
        for st in r.ct_stacks:
            print(f"  CT stack {st.area} {st.start_time:.0f}-{st.end_time:.0f}s ({st.duration:.0f}s), "
                  f"{st.size} CTs, {st.phase}: "
                  + ", ".join(f"{p['name']} ({p['weapon'] or '?'})" for p in st.players))
        rt = r.retake
        if rt is not None:
            went = [c for c in rt.cts if c["joined"]]
            if rt.kind == "retake":
                print(f"  CT retake {rt.site} from {rt.start_time:.0f}s ({rt.time_left:.0f}s on the bomb), "
                      f"{rt.ct_alive}v{rt.t_alive}, {rt.outcome}, {rt.kills} kills / {rt.deaths} deaths: "
                      + ", ".join(f"{c['name']} (from {c['entry'] or '?'})" for c in went)
                      + "".join(" | " + _defuse_txt(d) for d in rt.defuses))
            elif rt.kind == "stack":
                print(f"  CT {rt.stack_area} stack after the {rt.site} plant, no retake: "
                      f"{rt.ct_alive} alive, {rt.outcome}")
            else:
                print(f"  CT save after the {rt.site} plant: {rt.ct_alive} alive, {rt.outcome}")
        if r.util:
            print(f"  utility ({len(r.util)}):")
            for u in r.util:
                pos = (
                    f"({u.x:.0f},{u.y:.0f},{u.z:.0f})"
                    if None not in (u.x, u.y, u.z)
                    else "(pos?)"
                )
                who = u.thrower or "?"
                print(f"    {u.time_in_round:>6}s  {u.type:<7} by {who:<16} @ {pos}")
        if r.kills:
            print(f"  kills ({len(r.kills)}):")
            for k in r.kills:
                hs = " (HS)" if k.headshot else ""
                print(
                    f"    {k.time_in_round:>6}s  {str(k.attacker):<16}"
                    f" [{k.attacker_side}] -> {str(k.victim):<16} [{k.victim_side}]"
                    f"  {k.weapon}{hs}"
                )


def _print_batch(results: list[DemoResult], show_rounds: bool) -> None:
    ok = [r for r in results if r.summary is not None]
    failed = [r for r in results if r.error is not None]

    for r in results:
        if r.summary is not None:
            _print_summary(r.summary, show_rounds=show_rounds)
        else:
            print("=" * 70)
            print(f"Demo:  {r.path}")
            print(f"  FAILED: {r.error}")
            print("=" * 70)

    # Aggregate across all successfully parsed demos.
    print("\n" + "#" * 70)
    print(f"# Parsed {len(ok)}/{len(results)} demo(s) successfully"
          + (f", {len(failed)} failed" if failed else ""))
    agg = {"rounds": 0, "pistol_rounds": 0, "util_events": 0, "kills": 0, "bomb_plants": 0}
    for r in ok:
        for k, v in r.summary.counts().items():
            agg[k] += v
    print(
        f"# Totals: {agg['rounds']} rounds ({agg['pistol_rounds']} pistol) | "
        f"{agg['util_events']} util | {agg['kills']} kills | {agg['bomb_plants']} plants"
    )
    if failed:
        print("# Failed demos:")
        for r in failed:
            print(f"#   {r.path}: {r.error}")
    print("#" * 70)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="services.parser", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp_sum = sub.add_parser("summary", help="Normalized rounds/events summary.")
    sp_sum.add_argument("demo", help="Path to a .dem file OR a directory of .dem files")
    sp_sum.add_argument("-r", "--recursive", action="store_true",
                        help="When given a directory, search subfolders too")
    sp_sum.add_argument("--skip", type=int, default=2,
                        help="Warmup rounds to drop before numbering (Faceit: 2 = knife + restart)")
    sp_sum.add_argument("--rounds", dest="show_rounds", action="store_true",
                        help="Print full per-round detail (off by default in batch mode)")
    sp_sum.add_argument("--json", dest="json_out", nargs="?", const="-",
                        help="Dump full summary as JSON (path, or stdout if no path given)")

    sp_ins = sub.add_parser("inspect", help="Raw header/events/columns as the library returns them.")
    sp_ins.add_argument("demo", help="Path to a .dem file")
    sp_ins.add_argument("--rows", type=int, default=3, help="Sample rows per event (default 3)")
    sp_ins.add_argument("--json", dest="json_out", nargs="?", const="-",
                        help="Dump raw inspection as JSON (path, or stdout if no path given)")

    args = ap.parse_args(argv)

    try:
        if args.cmd == "summary":
            files = find_demo_files(args.demo, recursive=args.recursive)
            if not files:
                print(f"No .dem files found under {args.demo}", file=sys.stderr)
                return 1
            results = parse_demos(files, skip_warmup=args.skip)
            # In batch mode (more than one demo) per-round detail is off unless asked.
            show_rounds = args.show_rounds or len(files) == 1
            if args.json_out:
                payload = {
                    "count": len(results),
                    "demos": [r.to_dict() for r in results],
                }
                _dump_json(payload, None if args.json_out == "-" else args.json_out)
            else:
                _print_batch(results, show_rounds=show_rounds)
        elif args.cmd == "inspect":
            data = inspect_demo(args.demo, sample_rows=args.rows)
            if args.json_out:
                _dump_json(data, None if args.json_out == "-" else args.json_out)
            else:
                _print_inspect(data)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _print_inspect(data: dict[str, Any]) -> None:
    print("=" * 70)
    print(f"Demo: {data['path']}")
    print("\n--- header ---")
    for k, v in data["header"].items():
        print(f"  {k}: {v}")
    print(f"\n--- available game events ({len(data['available_events'])}) ---")
    print("  " + ", ".join(data["available_events"]))
    print("\n--- sampled events ---")
    for name, info in data["event_samples"].items():
        if "error" in info:
            print(f"\n  {name}: ERROR {info['error']}")
            continue
        print(f"\n  {name}: {info['rows']} rows")
        print(f"    columns: {info['columns']}")
        for row in info.get("sample", []):
            print(f"    {row}")
    g = data["grenades"]
    print("\n--- parse_grenades() ---")
    if "error" in g:
        print(f"  ERROR {g['error']}")
    else:
        print(f"  {g['rows']} rows; columns: {g.get('columns')}")
        for row in g.get("sample", []):
            print(f"    {row}")


if __name__ == "__main__":
    raise SystemExit(main())
