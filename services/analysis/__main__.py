"""CLI for cross-demo consistency analysis.

Usage (from repo root):

    python -m services.analysis demos
    python -m services.analysis demos --team "Beyond Limits"
    python -m services.analysis demos --min-util 3 --min-strat 2 --sim 0.5
    python -m services.analysis demos --json out.json

Point it at a folder of demos (ideally many matches of one team). It reports,
per team, the utility they throw into the same spot repeatedly and the recurring
round setups (strats) it finds. "No consistent pattern" is a valid result.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from services.analysis.consistency import analyze
from services.parser.parse_demo import find_demo_files


def _fmt_cell(cell: tuple[int, int, int], centroid: tuple[float, float, float] | None = None) -> str:
    if centroid is not None:
        return f"({centroid[0]:.0f},{centroid[1]:.0f},{centroid[2]:.0f})"
    return f"cell{cell}"


def _print_report(data: dict[str, Any], team_filter: str | None) -> None:
    results = data["results"]
    ok = [r for r in results if r.summary is not None]
    failed = [r for r in results if r.error is not None]

    print("=" * 72)
    print(f"Analyzed {len(ok)}/{len(results)} demo(s)"
          + (f", {len(failed)} failed" if failed else ""))
    print("Teams seen (demos appeared in):")
    for t, n in sorted(data["team_demos"].items(), key=lambda kv: kv[1], reverse=True):
        mark = "  <- recurs most (likely target)" if n == max(data["team_demos"].values()) else ""
        print(f"  {t}: {n}{mark}")
    if team_filter:
        print(f"Filtered to team: {team_filter}")
    print("=" * 72)

    # --- Consistent utility ---
    util = data["utility"]
    print(f"\n### Consistent utility  ({len(util)} patterns)")
    if not util:
        print("  (none above the support threshold)")
    # Group by (team, side) for readability.
    by_group: dict[tuple, list] = {}
    for p in util:
        by_group.setdefault((p.team, p.map_name, p.side), []).append(p)
    for (team, mp, side), pats in by_group.items():
        print(f"\n  {team}  [{mp} / {side or '?'}]")
        for p in pats:
            pistol = f", {p.pistol_support} on pistol" if p.pistol_support else ""
            t = f"@~{p.avg_time}s" if p.avg_time is not None else ""
            print(
                f"    {p.type:<7} x{p.support} (in {p.demos} demo(s)){pistol}"
                f"  near {_fmt_cell(p.cell, p.centroid)} {t}"
            )

    # --- Strats ---
    strats = data["strats"]
    print(f"\n### Recurring strats  ({len(strats)} clusters)")
    if not strats:
        print("  (no recurring utility fingerprints above threshold)")
    for i, s in enumerate(strats, 1):
        sites = ", ".join(f"{k}:{v}" for k, v in s.sites.items()) or "no plant"
        pistol = f", {s.pistol} pistol" if s.pistol else ""
        print(
            f"\n  [{i}] {s.team}  [{s.map_name} / {s.side or '?'}]"
            f"  x{s.support} rounds in {s.demos} demo(s){pistol}"
        )
        print(f"      sites: {sites}  ·  won {s.wins}/{s.support} ({round(100 * s.wins / s.support)}%)")
        print(f"      rounds: {', '.join(f'{d}#{rn}' for d, rn in s.rounds)}")
        print(f"      signature util cells ({len(s.signature_cells)}): {s.signature_cells}")

    # --- CT stacks (every one, no support threshold) ---
    stacks = data.get("stacks", [])
    print(f"\n### CT stacks  ({len(stacks)} areas)")
    if not stacks:
        print("  (no CT stacks: 4+ CTs in one area for 10s+)")
    for sp in stacks:
        buys = ", ".join(f"{k} x{v}" for k, v in sorted(sp.buys.items(), key=lambda kv: -kv[1]))
        print(
            f"\n  {sp.team}  [{sp.map_name}]  {sp.area} stack  x{sp.support} rounds in {sp.demos} demo(s)"
            f"  ·  won {sp.wins}/{sp.support}  ·  buys: {buys}"
        )
        for (demo, rn), ev in sp.instances:
            guns = ", ".join(f"{p['name']} ({p['weapon'] or '?'})" for p in ev.players)
            print(f"      {demo}#{rn}  {ev.start_time:.0f}-{ev.end_time:.0f}s ({ev.duration:.0f}s), "
                  f"{ev.size} CTs, {ev.phase}: {guns}")

    # --- T takes (every one, no support threshold) ---
    takes = data.get("takes", [])
    print(f"\n### T takes  ({len(takes)} areas)")
    if not takes:
        print("  (no takes: no zone with 2+ T grenades or T control in the first 45s)")
    for tp in takes:
        print(f"\n  {tp.team}  [{tp.map_name}]  {tp.area} take  x{tp.support} rounds in {tp.demos} demo(s)"
              f"  ·  won {tp.wins}/{tp.support}")
        for (demo, rn), ev in tp.instances:
            util_part = f"{ev.util} util ({', '.join(ev.types)})" if ev.util else "no util"
            held_part = (f", held {ev.hold_time:.0f}s from {ev.hold_start:.0f}s by {len(ev.holders)} T, "
                         f"{ev.ct_kills} CT killed in it") if ev.held else ""
            print(f"      {demo}#{rn}  {ev.time:.0f}s, {util_part}{held_part}")

    # --- CT retakes (every one, no support threshold) ---
    retakes = data.get("retakes", [])
    print(f"\n### CT retakes  ({len(retakes)} sites)")
    if not retakes:
        print("  (no planted rounds with a CT alive)")
    for rp in retakes:
        outs = ", ".join(f"{k} x{v}" for k, v in sorted(rp.outcomes.items(), key=lambda kv: -kv[1]))
        odds = ", ".join(f"{k} x{v}" for k, v in sorted(rp.odds.items(), key=lambda kv: -kv[1]))
        ents = ", ".join(f"{k} x{v}" for k, v in rp.entries.items())
        print(f"\n  {rp.team}  [{rp.map_name}]  retakes on {rp.site}: x{rp.support} in {rp.demos} demo(s), "
              f"defused {rp.wins}/{rp.support}, saved {len(rp.saves)} time(s), "
              f"held a stack instead {len(rp.stacked)} time(s)")
        if rp.support:
            print(f"      outcomes: {outs}  ·  odds: {odds}  ·  together {rp.together}/{rp.support}")
            print(f"      came from: {ents or '?'}")
            print(f"      repeated utility: {len(rp.utility)}")
        for (demo, rn), rt in rp.instances:
            went = ", ".join(f"{c['name']} ({c['entry'] or '?'})" for c in rt.cts if c["joined"])
            print(f"      {demo}#{rn}  from {rt.start_time:.0f}s, {rt.ct_alive}v{rt.t_alive}, {rt.outcome}: {went}")
        if rp.saves:
            print(f"      saves: {', '.join(f'{d}#{r}' for d, r in rp.saves)}")
        if rp.stacked:
            print(f"      stacked (no retake): {', '.join(f'{d}#{r}' for d, r in rp.stacked)}")

    if failed:
        print("\nFailed demos:")
        for r in failed:
            print(f"  {r.path}: {r.error}")


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "__dict__"):
        # 'items' (every raw throw behind a pattern) is drill-down data for the
        # viewer; the parser's own JSON already holds every throw in full.
        return {k: v for k, v in obj.__dict__.items() if k != "items"}
    if hasattr(obj, "item"):
        try:
            return obj.item()
        except Exception:  # noqa: BLE001
            pass
    return str(obj)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="services.analysis", description=__doc__)
    ap.add_argument("demos", help="Folder (or single .dem) to analyze")
    ap.add_argument("-r", "--recursive", action="store_true", help="Recurse into subfolders")
    ap.add_argument("--team", help="Only analyze this team (clan) name")
    ap.add_argument("--min-util", type=int, default=3,
                    help="Min distinct rounds for a utility pattern (default 3)")
    ap.add_argument("--min-strat", type=int, default=2,
                    help="Min rounds in a strat cluster (default 2)")
    ap.add_argument("--sim", type=float, default=0.4,
                    help="Fingerprint Jaccard similarity threshold for strats (default 0.4)")
    ap.add_argument("--cell", type=float, default=200.0, help="XY grid cell size (default 200)")
    ap.add_argument("--json", dest="json_out", nargs="?", const="-",
                    help="Dump findings as JSON (path, or stdout if no path)")
    args = ap.parse_args(argv)

    try:
        files = [str(f) for f in find_demo_files(args.demos, recursive=args.recursive)]
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not files:
        print(f"No .dem files found under {args.demos}", file=sys.stderr)
        return 1

    data = analyze(
        files,
        min_util_support=args.min_util,
        min_strat_support=args.min_strat,
        sim_threshold=args.sim,
        cell_size=args.cell,
        team=args.team,
    )

    if args.json_out:
        payload = {
            "team_demos": data["team_demos"],
            "utility": data["utility"],
            "strats": data["strats"],
            "stacks": data["stacks"],
            "retakes": data["retakes"],
            "takes": data["takes"],
        }
        text = json.dumps(payload, indent=2, default=_json_default)
        if args.json_out == "-":
            print(text)
        else:
            from pathlib import Path
            Path(args.json_out).write_text(text, encoding="utf-8")
            print(f"Wrote JSON -> {args.json_out}")
    else:
        _print_report(data, args.team)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
