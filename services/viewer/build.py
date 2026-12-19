"""Build a self-contained HTML viewer from cross-demo consistencies."""

from __future__ import annotations

import base64
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional

from services.analysis.consistency import (
    DEFAULT_SIM,
    build_records,
    consistent_utility,
    find_defenses,
    find_retakes,
    find_stacks,
    find_strats,
    find_takes,
)
from services.parser.parse_demo import (
    MAP_AREAS, PISTOLS, STACK_MIN_PLAYERS, STACK_MIN_SECONDS, TAKE_WINDOW, parse_demos, take_zone_of,
)
from services.viewer.geo import level_of, units_to_pixels, world_to_pixel
from services.viewer.places import PlaceIndex, area_of, pretty_place

# In-game size of each utility, as a radius in Hammer units. Consistency mode
# draws every circle at this real size (converted to map pixels).
UTIL_RADIUS_UNITS: dict[str, float] = {
    "smoke": 144.0,    # smoke cloud
    "molotov": 150.0,  # max fire spread (inferno_max_range)
    "he": 350.0,       # HE damage radius (damage falls off to 0 at the edge)
    "flash": 40.0,     # no area: blinds by line of sight; drawn as a burst marker
    "decoy": 40.0,
}
UTIL_NAME = {"smoke": "smoke", "molotov": "molotov", "he": "HE", "flash": "flash", "decoy": "decoy"}


def _mmss(seconds: Optional[float]) -> Optional[str]:
    if seconds is None:
        return None
    s = max(0, int(round(seconds)))
    return f"{s // 60}:{s % 60:02d}"


def _path_px(map_name, trajectory, img_w, img_h) -> list[list[list[float]]]:
    """Flight path in pixels, split into segments wherever it changes map level
    (e.g. thrown from the upper floor down onto B), so each piece is drawn on
    the right part of the radar."""
    segments: list[list[list[float]]] = []
    cur: list[list[float]] = []
    prev = None
    for x, y, z in trajectory:
        lvl = level_of(map_name, z)
        px = world_to_pixel(map_name, x, y, z, img_w, img_h)
        if px is None:
            continue
        if prev is not None and lvl != prev and cur:
            segments.append(cur)
            cur = []
        cur.append([px[0], px[1]])
        prev = lvl
    if cur:
        segments.append(cur)
    return [s for s in segments if len(s) > 1]


def _short_demo(demo: str) -> str:
    stem = Path(demo).stem
    return stem if len(stem) <= 14 else stem[:12] + "…"


def _throw_list(items, round_meta, map_name, img_w, img_h) -> list[dict]:
    """Every individual throw behind a utility: when, who, from where, flight path."""
    out = []
    for it in sorted(items, key=lambda i: (i.demo, i.round_no, i.throw_time or i.time_in_round or 0)):
        m = round_meta.get((it.demo, it.round_no))
        opp = None
        if m is not None:
            opp = m.ct_team if it.team == m.t_team else (m.t_team if it.team == m.ct_team else None)
        frm = world_to_pixel(map_name, *it.throw_pos, img_w, img_h) if it.throw_pos else None
        land = world_to_pixel(map_name, it.x, it.y, it.z, img_w, img_h)
        out.append(
            {
                "key": f"{it.demo}#{it.round_no}",  # -> DATA.round_ctx
                "side": it.side,
                "tsec": it.throw_time if it.throw_time is not None else it.time_in_round,
                "psec": it.time_in_round,  # popped, seconds (for grouped utility's median time)
                "land": list(land) if land else None,
                "vs": opp,
                "demo": _short_demo(it.demo),
                "round": it.round_no,
                "pistol": it.is_pistol,
                "thrown": _mmss(it.throw_time),
                "pop": _mmss(it.time_in_round),
                "by": it.thrower,
                "won": (m.winner_team == it.team) if (m is not None and m.winner_team) else None,
                "from": list(frm) if frm else None,
                "path": _path_px(map_name, it.trajectory, img_w, img_h),
                "blinded": [
                    {"name": b["name"], "dur": b["duration"], "who": b["who"]} for b in it.blinded
                ] if it.type == "flash" else None,
            }
        )
    return out


def _round_context(round_meta, strats, map_name) -> dict[str, dict]:
    """Per round ("demo#round"): which strats / CT setups / CT defenses it is
    part of, and how the round went (T exec, bomb, winner). Lets the viewer say
    what situation any single throw was part of."""
    member: dict[str, list[dict]] = defaultdict(list)
    for s in strats:
        for key in s.get("rounds", []) + s.get("extra_rounds", []):
            plan = s.get("round_plan", {}).get(key, s["plan"])
            member[key].append({"id": s["id"], "plan": plan, "kind": s.get("kind", "strat"),
                                "side": s.get("side")})
    out = {}
    for (demo, rno), m in round_meta.items():
        if m.map_name != map_name:
            continue
        key = f"{demo}#{rno}"
        out[key] = {
            "in": member.get(key, []),
            "t": m.t_team, "ct": m.ct_team, "winner": m.winner_team,
            "site": m.site, "exec": _mmss(m.exec_time), "exec_sec": m.exec_time,
            "exec_kind": m.exec_kind, "exec_site": m.exec_site,
            "buy": {side: e.get("buy") for side, e in (m.economy or {}).items()},
        }
    return out


def _round_outcomes(rounds, round_meta, team):
    """Where the bomb went and how often `team` won, over the given rounds."""
    sites: dict[str, int] = defaultdict(int)
    wins = 0
    for key in rounds:
        m = round_meta.get(key)
        if m is None:
            continue
        sites[m.site or "none"] += 1
        if team and m.winner_team == team:
            wins += 1
    return dict(sites), wins


def _mode(values: list) -> Optional[object]:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    try:
        return statistics.mode(vals)
    except statistics.StatisticsError:
        return vals[0]


# Known world landmarks per map, for the --debug calibration overlay. These
# should land on the matching map features (bomb sites / spawns) if the geo
# transform is correct.
REFERENCE_POINTS: dict[str, dict[str, tuple[float, float, float]]] = {
    "de_nuke": {
        "A site": (578.0, -828.0, -410.0),
        "B site": (433.0, -940.0, -766.0),
        # median player position during freeze time (before anyone moves)
        "T spawn": (-1878.0, -1045.0, -416.0),
        "CT spawn": (2552.0, -424.0, -352.0),
    },
}


def _image_info(path: Path) -> tuple[int, int, str]:
    """Return (width, height, mime) for a PNG or WebP file (best effort)."""
    data = path.read_bytes()
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        fourcc = data[12:16]
        if fourcc == b"VP8X":
            w = int.from_bytes(data[24:27], "little") + 1
            h = int.from_bytes(data[27:30], "little") + 1
            return w, h, "image/webp"
        if fourcc == b"VP8 ":
            w = int.from_bytes(data[26:28], "little") & 0x3FFF
            h = int.from_bytes(data[28:30], "little") & 0x3FFF
            return w, h, "image/webp"
        return 1024, 1024, "image/webp"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        return w, h, "image/png"
    return 1024, 1024, "image/png"


def _team_side_round_counts(round_meta) -> dict[tuple[str, str], int]:
    """Distinct rounds each team played on each side (denominator for frequency)."""
    seen: dict[tuple[str, str], set] = defaultdict(set)
    for (demo, rno), m in round_meta.items():
        if m.t_team:
            seen[(m.t_team, "T")].add((demo, rno))
        if m.ct_team:
            seen[(m.ct_team, "CT")].add((demo, rno))
    return {k: len(v) for k, v in seen.items()}


def _points_for(
    records, round_meta, map_name, img_w, img_h, team, min_support, pistol_only, places
):
    recs = [r for r in records if (not pistol_only or r.is_pistol)]
    # On pistol rounds there are far fewer samples, so relax support a little.
    support = max(2, min_support - 1) if pistol_only else min_support
    patterns = consistent_utility(recs, min_support=support, team=team)
    counts = _team_side_round_counts(round_meta)

    points = []
    for p in patterns:
        if p.map_name != map_name:
            continue
        cx, cy, cz = p.centroid
        px = world_to_pixel(map_name, cx, cy, cz, img_w, img_h)
        if px is None:
            continue
        denom = counts.get((p.team, p.side or ""), 0)
        place = places.name(map_name, cx, cy, cz) if places else None
        sites, wins = _round_outcomes(p.rounds, round_meta, p.team)
        points.append(
            {
                "x": px[0],
                "y": px[1],
                "r": units_to_pixels(map_name, UTIL_RADIUS_UNITS.get(p.type, 40.0), cz, img_w),
                "type": p.type,
                "team": p.team,
                "side": p.side,
                "place": place,
                "title": f"{p.side or '?'} {UTIL_NAME.get(p.type, p.type)} → {place or 'unknown spot'}",
                "support": p.support,
                "demos": p.demos,
                "time": _mmss(p.avg_time),
                "pistol": p.pistol_support,
                "denom": denom,
                "freq": round(p.support / denom, 2) if denom else None,
                "throwers": list(p.throwers.items())[:3],
                "sites": sites,
                "wins": wins,
                "world": [cx, cy, cz],
                "throws": _throw_list(p.items, round_meta, map_name, img_w, img_h),
            }
        )
    return points


def _strat_plan(side: Optional[str], sites: dict[str, int]) -> str:
    """Short human name for what a strat does, from where the bomb went."""
    planted = {k: v for k, v in sites.items() if k in ("A", "B")}
    total = sum(sites.values()) or 1
    if side == "T":
        if not planted:
            return "T round with no plant"
        top, n = max(planted.items(), key=lambda kv: kv[1])
        if n / total >= 0.6:
            return f"T {top}-site execute"
        return "T split / mixed sites"
    # CT: the bomb site tells us which site the setup ended up defending.
    if not planted:
        return "CT setup (no plant)"
    top, n = max(planted.items(), key=lambda kv: kv[1])
    return f"CT setup — bomb went {top}" if n / total >= 0.6 else "CT setup — bomb went A & B"


def _setup_positions(s, round_meta, map_name, img_w, img_h, places):
    """Where the CT players of a CT setup stood when the T side executed.

    Returns (markers, spots, players, rounds): one marker per CT per round
    (living CTs where they stood, dead ones where they died), the spots the
    setup holds (with who held each, since players can swap), the players in
    colour order, and one entry per round with how many CTs were already down.
    """
    markers, rounds = [], []
    holders: dict[str, Counter] = defaultdict(Counter)  # spot -> player -> rounds
    held_in: dict[str, set] = defaultdict(set)  # spot -> rounds it was held
    seen_players: Counter = Counter()
    for demo, rno in s.rounds:
        m = round_meta.get((demo, rno))
        if m is None:
            continue
        key = f"{demo}#{rno}"
        won = (m.winner_team == s.team) if m.winner_team else None
        mine = m.ct_positions if m.ct_team == s.team else []
        dead = sorted((p for p in mine if p.get("dead")), key=lambda p: p.get("died") or 0)
        rounds.append(
            {
                "key": key,
                "round": rno,
                "demo": _short_demo(demo),
                "vs": m.t_team,
                "site": m.site,
                "exec": _mmss(m.exec_time),
                "exec_kind": m.exec_kind,
                "won": won,
                "alive": len(mine) - len(dead),
                "dead": [
                    {"name": p["name"], "died": _mmss(p.get("died")),
                     "place": pretty_place(p["place"]) if p.get("place") else None}
                    for p in dead
                ],
            }
        )
        if m.ct_team != s.team:
            continue
        for pos in m.ct_positions:
            px = world_to_pixel(map_name, pos["x"], pos["y"], pos["z"], img_w, img_h)
            if px is None:
                continue
            place = pretty_place(pos["place"]) if pos.get("place") else (
                places.name(map_name, pos["x"], pos["y"], pos["z"]) if places else None)
            spot = place or "unknown spot"
            seen_players[pos["name"]] += 1
            if not pos.get("dead"):
                holders[spot][pos["name"]] += 1
                held_in[spot].add(key)
            markers.append(
                {"x": px[0], "y": px[1], "name": pos["name"], "place": place, "key": key,
                 "round": rno, "vs": m.t_team, "exec": _mmss(m.exec_time),
                 "exec_kind": m.exec_kind, "won": won,
                 "dead": bool(pos.get("dead")), "died": _mmss(pos.get("died")),
                 "killer": pos.get("killer")}
            )
    with_pos = sum(1 for r in rounds if r["alive"])
    spots = [
        {"spot": sp, "rounds": len(held_in[sp]), "of": with_pos, "holders": holders[sp].most_common()}
        for sp in sorted(held_in, key=lambda sp: (-len(held_in[sp]), sp))
    ]
    players = [n for n, _ in seen_players.most_common()]
    return markers, spots, players, rounds


# A round is a stack when at least STACK_MIN living CTs (or every living CT,
# if 3+) are in one area; the setup is a stack when STACK_SHARE of its rounds
# stack the same area. A spot is "consistent" when it is held in at least half
# the rounds (and in 2+ rounds).
STACK_MIN = 4
STACK_SHARE = 0.6


def _area_count(n: int, area: str) -> str:
    return f"{n}{area}" if len(area) == 1 else f"{n} {area}"


def _setup_name(map_name, markers) -> Optional[str]:
    """Describe a CT setup by where it is consistent.

    - "CT A stack": most rounds put (nearly) everyone in one area.
    - "CT A setup": the area that has CTs in it every round (the most of them,
      at minimum), ties broken by spots held round after round. Followed by
      the usual split and those repeated spots, e.g.
      "CT A setup · 3A 1B 1 Outside · holds A site ×2, Heaven".
    - "CT balanced setup": no area stands out.
    """
    by_round: dict[str, list[str]] = defaultdict(list)
    for m in markers:
        if not m["dead"]:
            by_round[m["key"]].append(m["place"] or "unknown spot")
    layouts = [places for places in by_round.values() if len(places) >= 3]
    if not layouts:
        return None
    n = len(layouts)
    area_counts = [Counter(area_of(map_name, p) for p in places) for places in layouts]
    areas = sorted({a for ac in area_counts for a in ac} - {"?"})

    # Stack: one area holds (nearly) everyone in most rounds.
    stacks: Counter = Counter()
    for ac, places in zip(area_counts, layouts):
        area, k = ac.most_common(1)[0]
        if area != "?" and (k >= STACK_MIN or k == len(places)):
            stacks[area] += 1
    if stacks:
        area, k = stacks.most_common(1)[0]
        if k / n >= STACK_SHARE:
            return f"CT {area} stack"

    # Usual split: the (lower) median number of CTs in each area.
    split = {a: statistics.median_low(ac.get(a, 0) for ac in area_counts) for a in areas}
    split = {a: c for a, c in split.items() if c > 0}
    split_txt = " ".join(_area_count(split[a], a) for a in sorted(split, key=lambda a: (-split[a], a)))

    # Repeated spots: ("A site", 2) = a second CT on A site, in >= half the rounds.
    slots: Counter = Counter()
    for places in layouts:
        for place, c in Counter(places).items():
            for i in range(1, c + 1):
                slots[(place, i)] += 1
    need = max(2, -(-n // 2))
    held = Counter(pl for (pl, _), c in slots.items() if c >= need)
    held_in_area = Counter()
    for pl, c in held.items():
        held_in_area[area_of(map_name, pl)] += c

    # Focus: guaranteed CTs in the area every round, then repeated spots there.
    score = {a: (min(ac.get(a, 0) for ac in area_counts), held_in_area[a]) for a in areas}
    ranked = sorted(score, key=lambda a: score[a], reverse=True)
    focus = ranked[0] if ranked and score[ranked[0]] > (0, 0) and (
        len(ranked) == 1 or score[ranked[0]] > score[ranked[1]]) else None

    name = f"CT {focus} setup" if focus else "CT balanced setup"
    parts = [name]
    if split_txt:
        parts.append(split_txt)
    if held:
        parts.append("holds " + ", ".join(
            f"{pl} ×{c}" if c > 1 else pl
            for pl, c in sorted(held.items(), key=lambda kv: (area_of(map_name, kv[0]) != focus, -kv[1], kv[0]))
        ))
    if n == 1:
        parts.append("1 round with positions")
    return " · ".join(parts)


# "Default" guns: anything else a player buys is off-meta (SMGs, scout, AUG,
# shotguns...). Rounds where a player has only a pistol are counted apart as
# ecos, and pistol rounds are left out of weapon stats entirely.
DEFAULT_WEAPONS = {"AK-47", "M4A4", "M4A1-S", "AWP", "FAMAS", "Galil AR"}


def _weapon_class(weapon: Optional[str]) -> str:
    if weapon == "AWP":
        return "awp"
    if weapon in DEFAULT_WEAPONS:
        return "default"
    if weapon is None or weapon in PISTOLS:
        return "pistol"
    return "offmeta"


def _top_places(places: list[str], n: int = 3) -> list[list]:
    """[[place, share 0-1], ...] for the n most common places."""
    c = Counter(places)
    return [[p, round(k / len(places), 2)] for p, k in c.most_common(n)] if places else []


def _player_profiles(round_meta, map_name, team, img_w, img_h, places) -> list[dict]:
    """Per player and side: where they play, how often they AWP, and which
    off-meta guns they buy and where they play with them."""
    samples: dict[tuple[str, str], list[dict]] = defaultdict(list)  # (name, side) -> samples
    for (demo, rno), m in round_meta.items():
        if m.map_name != map_name:
            continue
        for p in m.player_samples:
            side_team = m.t_team if p["side"] == "T" else m.ct_team
            if team is not None and side_team != team:
                continue
            samples[(p["name"], p["side"])].append({**p, "round": rno, "demo": demo, "pistol": m.is_pistol})

    out: dict[str, dict] = {}
    for (name, side), ss in samples.items():
        def spot(p):
            if p.get("place"):
                return pretty_place(p["place"])
            return (places.name(map_name, p["x"], p["y"], p["z"]) if places else None) or "unknown spot"

        markers = []
        for p in ss:
            px = world_to_pixel(map_name, p["x"], p["y"], p["z"], img_w, img_h)
            if px is not None:
                markers.append({"x": px[0], "y": px[1], "place": spot(p), "weapon": p["weapon"],
                                "cls": "pistolround" if p["pistol"] else _weapon_class(p["weapon"]),
                                "round": p["round"], "demo": _short_demo(p["demo"])})
        bought = [p for p in ss if not p["pistol"]]  # weapon stats skip pistol rounds
        by_cls: dict[str, list[dict]] = defaultdict(list)
        for p in bought:
            by_cls[_weapon_class(p["weapon"])].append(p)
        off: dict[str, list[str]] = defaultdict(list)
        for p in by_cls["offmeta"]:
            off[p["weapon"]].append(spot(p))
        nb = len(bought) or 1
        prof = out.setdefault(name, {"name": name, "sides": {}})
        prof["sides"][side] = {
            "rounds": len(ss),
            "bought": len(bought),
            "spots": _top_places([spot(p) for p in ss]),
            "awp": round(len(by_cls["awp"]) / nb, 2),
            "awp_spots": _top_places([spot(p) for p in by_cls["awp"]], 2),
            "offmeta": round(len(by_cls["offmeta"]) / nb, 2),
            "offmeta_guns": [
                {"weapon": w, "share": round(len(sp) / nb, 2), "rounds": len(sp), "spots": _top_places(sp, 2)}
                for w, sp in sorted(off.items(), key=lambda kv: -len(kv[1]))
            ],
            "eco": round(len(by_cls["pistol"]) / nb, 2),
            "markers": markers,
        }
    return sorted(out.values(), key=lambda p: -sum(s["rounds"] for s in p["sides"].values()))


def _defense_display(round_meta, defenses, map_name, img_w, img_h, team, places):
    """CT defenses: per exec site, where the CTs stood and the utility they
    throw back, shown like a strat (kind "defense")."""
    out = []
    for i, d in enumerate(defenses):
        if d.map_name != map_name or (team is not None and d.team != team):
            continue
        execs = f"{d.site} execs"
        points = []
        for (typ, _cell), items in d.reactions:
            mx = statistics.median(it.x for it in items)
            my = statistics.median(it.y for it in items)
            mz = statistics.median(it.z for it in items)
            px = world_to_pixel(map_name, mx, my, mz, img_w, img_h)
            if px is None:
                continue
            after = []
            for it in items:
                m = round_meta.get((it.demo, it.round_no))
                t = it.throw_time if it.throw_time is not None else it.time_in_round
                if m is not None and m.exec_time is not None and t is not None:
                    after.append(t - m.exec_time)
            place = places.name(map_name, mx, my, mz) if places else None
            n = len({(it.demo, it.round_no) for it in items})
            points.append(
                {
                    "x": px[0], "y": px[1], "type": typ, "place": place,
                    "title": f"{UTIL_NAME.get(typ, typ)} → {place or 'unknown spot'}",
                    "count": n,
                    "count_txt": f"after {n} of the {d.support} {execs}",
                    "time": None,
                    "after": (f"~{round(statistics.median(after))}s after the exec starts"
                              if after else None),
                    "throws": _throw_list(items, round_meta, map_name, img_w, img_h),
                }
            )
        markers, spots, players, rounds = _setup_positions(d, round_meta, map_name, img_w, img_h, places)
        holds = [sp["spot"] for sp in spots if sp["of"] and sp["rounds"] * 2 >= sp["of"]][:4]
        reacts = [p["title"] for p in points][:2]
        winpct = round(100 * d.wins / d.support) if d.support else 0
        plan = f"CT defense vs {d.site} exec"
        label = f"{plan} — {d.support} rounds, {d.demos} demo(s), won {winpct}%"
        if holds:
            label += " · holds " + ", ".join(holds)
        if reacts:
            label += " · reacts " + ", ".join(reacts)
        out.append(
            {
                "id": f"d{i}", "kind": "defense", "label": label, "plan": plan, "side": "CT",
                "exec_site": d.site, "support": d.support, "demos": d.demos, "sites": d.sites,
                "rounds": [f"{dm}#{r}" for dm, r in d.rounds], "wins": d.wins,
                "points": points, "ct": markers, "players": players, "spots": spots,
                "round_info": rounds,
            }
        )
    return out


def _take_display(records, round_meta, takes, map_name, img_w, img_h, team, places):
    """T takes (kind "take", ids "x0", "x1", ...): one entry per (team, area)
    with the T utility that landed in the take zone, every attempt."""
    idx: dict[tuple, list] = defaultdict(list)
    for r in records:
        if r.side == "T":
            idx[(r.team, r.demo, r.round_no)].append(r)
    out = []
    for i, tp in enumerate(takes):
        if tp.map_name != map_name or (team is not None and tp.team != team):
            continue
        cells: dict[tuple, list] = defaultdict(list)
        for demo, rno in tp.rounds:
            for rec in idx.get((tp.team, demo, rno), []):
                t = rec.throw_time if rec.throw_time is not None else rec.time_in_round
                if t is None or t > TAKE_WINDOW or None in (rec.x, rec.y, rec.z):
                    continue
                if take_zone_of(map_name, rec.x, rec.y, rec.z) == tp.area:
                    cells[(rec.type, rec.cell)].append(rec)
        points = []
        for (typ, _cell), items in cells.items():
            mx = statistics.median(it.x for it in items)
            my = statistics.median(it.y for it in items)
            mz = statistics.median(it.z for it in items)
            px = world_to_pixel(map_name, mx, my, mz, img_w, img_h)
            if px is None:
                continue
            times = [it.time_in_round for it in items if it.time_in_round is not None]
            place = places.name(map_name, mx, my, mz) if places else None
            points.append({
                "x": px[0], "y": px[1], "type": typ, "place": place,
                "title": f"{UTIL_NAME.get(typ, typ)} → {place or 'unknown spot'}",
                "count": len({(it.demo, it.round_no) for it in items}),
                "time": _mmss(statistics.median(times)) if times else None,
                "throws": _throw_list(items, round_meta, map_name, img_w, img_h),
            })
        points.sort(key=lambda p: -p["count"])
        plan = f"T take: {tp.area}"
        winpct = round(100 * tp.wins / tp.support) if tp.support else 0
        n_util = sum(1 for _, ev in tp.instances if ev.util > 0)
        n_fight = sum(1 for _, ev in tp.instances if ev.util == 0)
        round_plan = {}
        for (demo, rno), ev in tp.instances:
            key = f"{demo}#{rno}"
            round_plan[key] = (f"T take: {tp.area} · "
                               + ("taken by fights, no util" if not ev.util else f"{ev.util} util")
                               + (f" · held {ev.hold_time:.0f}s, {ev.ct_kills} CT killed" if ev.held else ""))
        out.append({
            "id": f"x{i}", "kind": "take", "side": "T", "area": tp.area, "plan": plan,
            "label": f"{plan} — {tp.support} round(s) ({n_util} with util, {n_fight} by fights only), "
                     f"{tp.demos} demo(s), won {winpct}%",
            "support": tp.support, "demos": tp.demos, "sites": {},
            "rounds": [f"{d}#{r}" for d, r in tp.rounds], "wins": tp.wins, "pistol": tp.pistol,
            "points": points, "ct": [], "players": [], "spots": [], "round_info": [],
            "round_plan": round_plan,
        })
    return out


BUY_NAME = {"pistol": "pistol round", "eco": "eco", "half": "half buy", "force": "force buy",
            "full": "full buy", "unknown": "buy unknown"}


def _area_label(map_name: str, area: str) -> str:
    """'A', 'Outside', ... as is; a raw callout used as its own area gets prettified."""
    known = set(MAP_AREAS.get(map_name, {}).values()) | {"A", "B"}
    return area if area in known else pretty_place(area)


def _stack_display(records, round_meta, stacks, map_name, img_w, img_h, team, places):
    """CT stacks (kind "stack", ids "k0", "k1", ...): one entry per area with
    every stack the team played there, whatever the support. Markers are the
    stackers' median positions; points are CT utility the stack throws that
    repeats from stack to stack."""
    idx: dict[tuple, list] = defaultdict(list)
    for r in records:
        if r.side == "CT":
            idx[(r.team, r.demo, r.round_no)].append(r)
    scale = img_w / 1024
    out = []
    for i, sp in enumerate(stacks):
        if sp.map_name != map_name or (team is not None and sp.team != team):
            continue
        area = _area_label(map_name, sp.area)
        plan = f"CT stack: {area}"
        markers, rounds, round_plan = [], [], {}
        holders: dict[str, Counter] = defaultdict(Counter)
        held_in: dict[str, set] = defaultdict(set)
        seen_players: Counter = Counter()
        cells: dict[tuple, list] = defaultdict(list)
        for (demo, rno), ev in sp.instances:
            m = round_meta[(demo, rno)]
            key = f"{demo}#{rno}"
            won = (m.winner_team == sp.team) if m.winner_team else None
            eco = (m.economy or {}).get("CT", {})
            buy = eco.get("buy") or "unknown"
            span = f"{_mmss(ev.start_time)}–{_mmss(ev.end_time)}"
            round_plan[key] = f"{plan} · {BUY_NAME.get(buy, buy)} · {span}"
            members = []
            for p in ev.players:
                px = world_to_pixel(map_name, p["x"], p["y"], p["z"], img_w, img_h)
                place = pretty_place(p["place"]) if p.get("place") else (
                    places.name(map_name, p["x"], p["y"], p["z"]) if places else None)
                cls = _weapon_class(p.get("weapon"))
                members.append({"name": p["name"], "weapon": p.get("weapon"), "cls": cls, "place": place})
                seen_players[p["name"]] += 1
                holders[place or "unknown spot"][p["name"]] += 1
                held_in[place or "unknown spot"].add(key)
                if px is not None:
                    markers.append({
                        "x": px[0], "y": px[1], "name": p["name"], "place": place, "key": key,
                        "round": rno, "vs": m.t_team, "won": won, "dead": False, "stack": True,
                        "weapon": p.get("weapon"), "cls": cls, "buy": buy, "span": span,
                    })
            rounds.append({
                "key": key, "round": rno, "demo": _short_demo(demo), "vs": m.t_team,
                "won": won, "site": m.site, "pistol": m.is_pistol,
                "from": _mmss(ev.start_time), "to": _mmss(ev.end_time), "dur": round(ev.duration),
                "t0": ev.start_time, "size": ev.size, "phase": ev.phase,
                "exec": _mmss(m.exec_time), "exec_kind": m.exec_kind, "exec_site": m.exec_site,
                "buy": buy, "equip": eco.get("equip"), "share": eco.get("share"),
                "t_buy": (m.economy or {}).get("T", {}).get("buy"),
                "players": members,
            })
            # CT utility thrown while the stack was up (by anyone on the team).
            for rec in idx.get((sp.team, demo, rno), []):
                t = rec.throw_time if rec.throw_time is not None else rec.time_in_round
                if t is not None and ev.start_time - 1 <= t <= ev.end_time:
                    cells[(rec.type, rec.cell)].append((rec, t - ev.start_time))
        points = []
        need = 2 if sp.support >= 2 else 99  # repeats only; one stack has nothing to repeat
        for (typ, _cell), items in cells.items():
            n = len({(it.demo, it.round_no) for it, _ in items})
            if n < need:
                continue
            recs = [it for it, _ in items]
            mx = statistics.median(it.x for it in recs)
            my = statistics.median(it.y for it in recs)
            mz = statistics.median(it.z for it in recs)
            px = world_to_pixel(map_name, mx, my, mz, img_w, img_h)
            if px is None:
                continue
            place = places.name(map_name, mx, my, mz) if places else None
            points.append({
                "x": px[0], "y": px[1], "type": typ, "place": place,
                "title": f"{UTIL_NAME.get(typ, typ)} → {place or 'unknown spot'}",
                "count": n, "count_txt": f"in {n} of the {sp.support} stacks", "time": None,
                "after": f"~{round(statistics.median(d for _, d in items))}s after the stack forms",
                "throws": _throw_list(recs, round_meta, map_name, img_w, img_h),
            })
        points.sort(key=lambda p: -p["count"])
        # Where to draw the stack on the overview: the median stacker position
        # (robust to a few on another level), wide enough to hold most of them.
        zone = None
        if markers:
            cx = statistics.median(mk["x"] for mk in markers)
            cy = statistics.median(mk["y"] for mk in markers)
            ds = sorted(math.hypot(mk["x"] - cx, mk["y"] - cy) for mk in markers)
            r = ds[min(len(ds) - 1, int(len(ds) * 0.7))]
            zone = {"x": cx, "y": cy, "r": max(22 * scale, min(80 * scale, r + 10 * scale))}
        buys_txt = ", ".join(f"{n} {BUY_NAME.get(b, b)}" for b, n in
                             sorted(sp.buys.items(), key=lambda kv: -kv[1]))
        winpct = round(100 * sp.wins / sp.support) if sp.support else 0
        spots = [
            {"spot": spot, "rounds": len(held_in[spot]), "of": sp.support, "holders": holders[spot].most_common()}
            for spot in sorted(held_in, key=lambda x: (-len(held_in[x]), x))
        ]
        out.append({
            "id": f"k{i}", "kind": "stack", "area": area, "plan": plan,
            "label": f"{plan} — {sp.support} round(s), {sp.demos} demo(s) · {buys_txt} · won {winpct}%",
            "side": "CT", "support": sp.support, "demos": sp.demos, "sites": sp.sites,
            "rounds": [f"{d}#{r}" for d, r in sp.rounds], "wins": sp.wins,
            "buys": sp.buys, "phases": sp.phases, "pistol": sp.pistol,
            "points": points, "ct": markers, "players": [n for n, _ in seen_players.most_common()],
            "spots": spots, "round_info": rounds, "round_plan": round_plan, "zone": zone,
        })
    return out


OUTCOME_NAME = {"defused": "defused", "exploded": "bomb exploded", "cts died": "all CTs died",
                "unknown": "outcome unknown"}


def _retake_display(records, round_meta, retakes, map_name, img_w, img_h, team, places):
    """CT retakes (kind "retake", ids "t0", "t1", ...): one entry per bomb site
    with every retake onto it, whatever the support. Markers are the CTs
    alive when each retake started (filled = went for the bomb); paths are
    their routes from the plant; points are repeated CT utility."""
    out = []
    for i, rp in enumerate(retakes):
        if rp.map_name != map_name or (team is not None and rp.team != team):
            continue
        plan = f"CT retake on {rp.site}"
        markers, paths, bombs, rounds, round_plan = [], [], [], [], {}
        came: dict[str, Counter] = defaultdict(Counter)
        came_in: dict[str, set] = defaultdict(set)
        seen_players: Counter = Counter()
        for (demo, rno), rt in rp.instances:
            m = round_meta[(demo, rno)]
            key = f"{demo}#{rno}"
            won = (m.winner_team == rp.team) if m.winner_team else None
            odds = f"{rt.ct_alive}v{rt.t_alive}"
            round_plan[key] = f"{plan} · {odds} · {OUTCOME_NAME.get(rt.outcome, rt.outcome)}"
            b = m.bomb
            bpx = world_to_pixel(map_name, b.x, b.y, b.z, img_w, img_h) if b is not None and b.x is not None else None
            if bpx is not None:
                bombs.append({"x": bpx[0], "y": bpx[1], "key": key, "round": rno, "planted": _mmss(rt.plant_time)})
            players = []
            for c in rt.cts:
                seen_players[c["name"]] += 1
                entry = pretty_place(c["entry"]) if c.get("entry") else None
                if c["joined"] and entry:
                    came[entry][c["name"]] += 1
                    came_in[entry].add(key)
                place = pretty_place(c["place"]) if c.get("place") else None
                players.append({"name": c["name"], "joined": c["joined"], "entry": entry,
                                "commit": _mmss(c["commit"]), "arrive": _mmss(c["arrive"]),
                                "died": _mmss(c["died"])})
                px = world_to_pixel(map_name, c["x"], c["y"], c["z"], img_w, img_h)
                if px is not None:
                    markers.append({
                        "x": px[0], "y": px[1], "name": c["name"], "place": place, "key": key,
                        "round": rno, "vs": m.t_team, "won": won, "dead": False, "retake": True,
                        "joined": c["joined"], "entry": entry, "odds": odds,
                        "start": _mmss(rt.start_time), "outcome": OUTCOME_NAME.get(rt.outcome, rt.outcome),
                    })
                segs = _path_px(map_name, c["path"], img_w, img_h)
                if segs:
                    end = world_to_pixel(map_name, *c["path"][-1], img_w, img_h)
                    paths.append({"key": key, "name": c["name"], "joined": c["joined"],
                                  "segs": [[[round(x, 1), round(y, 1)] for x, y in sg] for sg in segs],
                                  "end": list(end) if end else None, "died": c["died"] is not None})
            rounds.append({
                "key": key, "round": rno, "demo": _short_demo(demo), "vs": m.t_team, "won": won,
                "site": rt.site, "pistol": m.is_pistol, "planted": _mmss(rt.plant_time),
                "start": _mmss(rt.start_time), "left": rt.time_left, "odds": odds,
                "outcome": rt.outcome, "together": rt.together, "kills": rt.kills, "deaths": rt.deaths,
                "buy": (m.economy or {}).get("CT", {}).get("buy"),
                "defuses": [{"by": d["name"], "at": _mmss(d["time"]), "kit": d["kit"], "taps": d["taps"],
                             "done": d["done"]} for d in rt.defuses],
                "players": players,
            })
        saves = []
        for demo, rno in rp.saves + rp.stacked:
            m = round_meta[(demo, rno)]
            rt = m.retake
            key = f"{demo}#{rno}"
            stk = _area_label(map_name, rt.stack_area) if rt.kind == "stack" and rt.stack_area else None
            round_plan[key] = (f"CT {stk} stack after the {rp.site} plant, no retake" if stk
                               else f"CT save after the {rp.site} plant")
            saves.append({"key": key, "round": rno, "demo": _short_demo(demo), "vs": m.t_team, "stack": stk,
                          "alive": rt.ct_alive, "t_alive": rt.t_alive, "planted": _mmss(rt.plant_time),
                          "outcome": rt.outcome,
                          "won": (m.winner_team == rp.team) if m.winner_team else None})
        points = []
        for (typ, _cell), items in rp.utility:
            mx = statistics.median(it.x for it in items)
            my = statistics.median(it.y for it in items)
            mz = statistics.median(it.z for it in items)
            px = world_to_pixel(map_name, mx, my, mz, img_w, img_h)
            if px is None:
                continue
            starts = {(dm, rn): rt.start_time for (dm, rn), rt in rp.instances}
            after = [(it.throw_time if it.throw_time is not None else it.time_in_round) - starts[(it.demo, it.round_no)]
                     for it in items if (it.throw_time if it.throw_time is not None else it.time_in_round) is not None]
            place = places.name(map_name, mx, my, mz) if places else None
            n = len({(it.demo, it.round_no) for it in items})
            points.append({
                "x": px[0], "y": px[1], "type": typ, "place": place,
                "title": f"{UTIL_NAME.get(typ, typ)} → {place or 'unknown spot'}",
                "count": n, "count_txt": f"in {n} of the {rp.support} retakes", "time": None,
                "after": (f"~{round(statistics.median(after))}s after the retake starts" if after else None),
                "throws": _throw_list(items, round_meta, map_name, img_w, img_h),
            })
        points.sort(key=lambda p: -p["count"])
        top_entries = [e for e, _ in sorted(((e, sum(c.values())) for e, c in came.items()), key=lambda kv: -kv[1])][:3]
        label = f"{plan} — {rp.support} retake(s), defused {rp.wins}"
        if top_entries:
            label += " · from " + ", ".join(top_entries)
        if rp.saves:
            label += f" · saved {len(rp.saves)}×"
        if rp.stacked:
            label += f" · stacked {len(rp.stacked)}×"
        spots = [{"spot": e, "rounds": len(came_in[e]), "of": rp.support, "holders": came[e].most_common()}
                 for e in sorted(came_in, key=lambda e: (-len(came_in[e]), e))]
        out.append({
            "id": f"t{i}", "kind": "retake", "site": rp.site, "plan": plan, "label": label, "side": "CT",
            "support": rp.support, "demos": rp.demos, "sites": {rp.site: rp.support},
            "rounds": [f"{d}#{r}" for d, r in rp.rounds],
            "extra_rounds": [f"{d}#{r}" for d, r in rp.saves + rp.stacked],
            "wins": rp.wins, "outcomes": rp.outcomes, "odds": rp.odds, "together": rp.together,
            "buys": rp.buys, "points": points, "ct": markers, "paths": paths, "bombs": bombs,
            "players": [n for n, _ in seen_players.most_common()], "spots": spots,
            "round_info": rounds, "saves": saves, "round_plan": round_plan,
        })
    return out


def _strat_display(records, round_meta, strats, map_name, img_w, img_h, team, places):
    """Turn strat clusters into plottable points (their signature utility)."""
    # Index utility records by (team, side, demo, round) for quick lookup.
    idx: dict[tuple, list] = defaultdict(list)
    for r in records:
        idx[(r.team, r.side, r.demo, r.round_no)].append(r)

    out = []
    for i, s in enumerate(strats):
        if s.map_name != map_name:
            continue
        if team is not None and s.team != team:
            continue
        sig = {tuple(c) for c in s.signature_cells}

        # Gather the utility in the cluster's rounds that falls in signature cells.
        cell_items: dict[tuple, list] = defaultdict(list)
        for demo, rno in s.rounds:
            for rec in idx.get((s.team, s.side, demo, rno), []):
                if rec.cell in sig:
                    cell_items[rec.cell].append(rec)

        points = []
        for cell, items in cell_items.items():
            mx = statistics.median(it.x for it in items)
            my = statistics.median(it.y for it in items)
            mz = statistics.median(it.z for it in items)
            px = world_to_pixel(map_name, mx, my, mz, img_w, img_h)
            if px is None:
                continue
            times = [it.time_in_round for it in items if it.time_in_round is not None]
            typ = _mode([it.type for it in items])
            place = places.name(map_name, mx, my, mz) if places else None
            points.append(
                {
                    "x": px[0],
                    "y": px[1],
                    "type": typ,
                    "place": place,
                    "title": f"{UTIL_NAME.get(typ, typ)} → {place or 'unknown spot'}",
                    "count": len({(it.demo, it.round_no) for it in items}),
                    "time": _mmss(statistics.median(times)) if times else None,
                    "throws": _throw_list(items, round_meta, map_name, img_w, img_h),
                }
            )
        points.sort(key=lambda p: p["count"], reverse=True)

        plan = _strat_plan(s.side, s.sites)
        smoke_spots = list(dict.fromkeys(p["place"] for p in points if p["type"] == "smoke" and p["place"]))
        util_txt = f" · smokes {', '.join(smoke_spots[:3])}" if smoke_spots else ""
        pistol = f", {s.pistol} on pistol" if s.pistol else ""
        winpct = round(100 * s.wins / s.support) if s.support else 0
        markers, spots, players, rounds = (
            _setup_positions(s, round_meta, map_name, img_w, img_h, places)
            if s.side == "CT" else ([], [], [], [])
        )
        # Name a CT setup by where its consistency lies (A stack, B setup, ...).
        if s.side == "CT":
            named = _setup_name(map_name, markers)
            if named:
                plan = named
        out.append(
            {
                "id": i,
                "label": f"{plan}{util_txt} — {s.support} rounds, {s.demos} demo(s){pistol}, won {winpct}%",
                "plan": plan,
                "side": s.side,
                "support": s.support,
                "demos": s.demos,
                "sites": s.sites,
                "rounds": [f"{d}#{r}" for d, r in s.rounds],
                "wins": s.wins,
                "points": points,
                "ct": markers,
                "players": players,
                "spots": spots,
                "round_info": rounds,
            }
        )
    out.sort(key=lambda x: x["support"], reverse=True)
    return out


# How long a smoke / fire lasts when the demo has no expire event for it (seconds).
UTIL_LINGER = {"smoke": 20.0, "molotov": 7.0}
# How far a missed shot's tracer is drawn (Hammer units, before the pitch
# shortens it). Demos carry no impact points, so tracers don't stop at walls.
SHOT_RANGE = 1400.0


# Short display names for the held item shown above a player in the replay.
_SHORT_WPN = {
    "knife": "Knife", "knife_t": "T Knife",
    "High Explosive Grenade": "HE", "Incendiary Grenade": "Molotov",
    "Smoke Grenade": "Smoke", "Flashbang": "Flash", "Decoy Grenade": "Decoy",
    "C4 Explosive": "C4",
}
# Utility items -> the icon stem used for their pocket counts (canonical order).
_POCKET_ITEMS = {
    "Smoke Grenade": "smokegrenade", "Flashbang": "flashbang",
    "High Explosive Grenade": "hegrenade", "Incendiary Grenade": "molotov",
    "Molotov": "molotov", "Decoy Grenade": "decoy", "C4 Explosive": "c4",
}
_POCKET_ORDER = ["smokegrenade", "flashbang", "hegrenade", "molotov", "decoy", "c4"]
# Display names (as shown in the replay) and engine kill-feed weapon strings -> icon stem.
_ICON_ALIAS = {
    # guns
    "ak47": "ak47", "ak-47": "ak47",
    "m4a1": "m4a1", "m4a1-s": "m4a1_silencer", "m4a1_silencer": "m4a1_silencer", "m4a4": "m4a1",
    "awp": "awp", "aug": "aug", "famas": "famas", "galilar": "galilar", "galil ar": "galilar",
    "mac10": "mac10", "mp9": "mp9", "p90": "p90", "ssg08": "ssg08", "ssg 08": "ssg08",
    "ump45": "ump45", "ump-45": "ump45", "xm1014": "xm1014",
    "deagle": "deagle", "desert eagle": "deagle", "elite": "elite", "dual berettas": "elite",
    "fiveseven": "fiveseven", "five-seveN".lower(): "fiveseven", "glock": "glock", "glock-18": "glock",
    "p250": "p250", "tec9": "tec9", "tec-9": "tec9", "usp_silencer": "usp_silencer", "usp-s": "usp_silencer",
    "mac-10": "mac10", "zeus x27": "taser",
    # utility / held items
    "hegrenade": "hegrenade", "he": "hegrenade", "high explosive grenade": "hegrenade",
    "inferno": "molotov", "incendiary grenade": "molotov", "molotov": "molotov",
    "smokegrenade": "smokegrenade", "smoke": "smokegrenade",
    "flashbang": "flashbang", "flash": "flashbang",
    "decoy": "decoy", "c4 explosive": "c4", "c4": "c4", "planted_c4": "planted_c4",
    # knives (display names and engine strings)
    "knife": "knife", "t knife": "knife_t", "knife_t": "knife_t",
    "karambit": "knife_karambit", "butterfly knife": "knife_butterfly",
    "stiletto knife": "knife_stiletto", "m9 bayonet": "knife_m9_bayonet",
    "skeleton knife": "knife_skeleton", "shadow daggers": "knife_push",
}
# Kill-feed engine strings with no icon (fall back to the plain word).
_ICON_SKIP = {"world", ""}


def _short_weapon(w) -> str:
    if not w:
        return ""
    return _SHORT_WPN.get(w, w)


def _icon_stem(name) -> Optional[str]:
    """Icon stem for a display weapon name or engine kill-feed string (None if none/unknown)."""
    if not name:
        return None
    key = str(name).strip().lower()
    if key in _ICON_SKIP:
        return None
    return _ICON_ALIAS.get(key)


_KILL_FLAG_ORDER = [
    ("noscope", "noscope"), ("attacker_in_air", "inairkill"), ("thrusmoke", "smoke_kill"),
    ("attacker_blind", "blind_kill"), ("penetrated", "penetrate"), ("headshot", "icon_headshot"),
    ("dominated", "domination"), ("revenge", "revenge"),
]


def _kill_flags(k) -> list[str]:
    """Icon stems for a kill's special types, in display order ([] for a plain kill)."""
    if (k.weapon or "").lower() == "planted_c4":
        return []
    if not k.attacker or k.attacker == k.victim or (k.weapon or "").lower() == "world":
        return ["icon_suicide"]
    return [stem for attr, stem in _KILL_FLAG_ORDER if getattr(k, attr, None)]


def _pocket_items(items) -> list[list]:
    """Remaining utility held as [[iconStem, count], ...] in a fixed display order."""
    counts: dict[str, int] = {}
    for it in items or []:
        stem = _POCKET_ITEMS.get(it)
        if stem:
            counts[stem] = counts.get(stem, 0) + 1
    return [[s, counts[s]] for s in _POCKET_ORDER if counts.get(s)]


def _load_icons(icon_dir: Path, stems: set[str]) -> dict:
    """Embed the requested SVG icons as data URIs (with aspect ratio for layout)."""
    out = {}
    if not icon_dir.is_dir():
        return out
    for stem in sorted(stems):
        f = icon_dir / f"{stem}.svg"
        if not f.exists():
            continue
        raw = f.read_bytes()
        text = raw.decode("utf-8", "replace")
        m = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', text) or re.search(r'width="([\d.]+)px?" height="([\d.]+)px?"', text)
        aspect = 1.0
        if m:
            try:
                w, h = float(m.group(1)), float(m.group(2))
                if h > 0:
                    aspect = round(w / h, 3)
            except ValueError:
                pass
        out[stem] = {"uri": f"data:image/svg+xml;base64,{base64.b64encode(raw).decode('ascii')}", "a": aspect}
    return out


def _rle(values: list) -> list[list]:
    """[a, a, a, b, b] -> [[0, a], [3, b]]: run starts only, for values that rarely change."""
    out: list[list] = []
    for i, v in enumerate(values):
        if not out or out[-1][1] != v:
            out.append([i, v])
    return out


def _replay_display(round_meta, map_name, img_w, img_h) -> dict[str, dict]:
    """Per round ("demo#round"): everything the 2D replay animates, in radar pixels.

    Players carry one flat [x, y, yaw, x, y, yaw, ...] array (a frame every
    `dt` seconds from freeze end); health and weapon only where they change.
    Utility carries its flight path and throw / pop / end times; kills and the
    bomb are timed events. Times are seconds after freeze end.
    """
    out: dict[str, dict] = {}
    for (demo, rno), m in round_meta.items():
        rp = m.replay
        if m.map_name != map_name or not rp:
            continue
        weapons: list[str] = []
        widx: dict[Optional[str], int] = {}

        def wi(w):
            w = _short_weapon(w)
            if w not in widx:
                widx[w] = len(weapons)
                weapons.append(w or "")
            return widx[w]

        players = []
        for p in rp["players"]:
            first = next((q for q in p["pos"] if q is not None), None)
            if first is None or max(p["hp"]) <= 0:
                continue  # never alive this round: a coach or a spectator slot
            flat: list[float] = []
            for q in p["pos"]:
                q = q or first
                px = world_to_pixel(map_name, q[0], q[1], q[2], img_w, img_h)
                if px is None:
                    break
                flat += [round(px[0]), round(px[1]), q[3]]
            else:
                hp = p["hp"]
                death = next((i for i in range(1, len(hp)) if hp[i] <= 0 < hp[i - 1]), None)
                team = m.t_team if p["side"] == "T" else m.ct_team
                hold = _rle([{"items": _pocket_items(inv)} for inv in (p.get("inv") or [None] * len(hp))])
                players.append({"name": p["name"], "side": p["side"], "team": team, "f": flat,
                                "hp": _rle(hp), "w": _rle([wi(w) for w in p["wpn"]]),
                                "hold": hold, "death": death})
        if not players:
            continue

        util = []
        for u in m.util:
            if None in (u.x, u.y, u.z):
                continue
            land = world_to_pixel(map_name, u.x, u.y, u.z, img_w, img_h)
            if land is None:
                continue
            pop = u.time_in_round
            linger = UTIL_LINGER.get(u.type)
            if u.type == "molotov" and u.fire_kind == "incendiary":
                linger = 5.5
            end = u.end_time if u.end_time is not None else (
                pop + linger if pop is not None and linger is not None else pop)
            side = next((p["side"] for p in players if p["name"] == u.thrower), None)
            util.append({
                "type": u.type, "by": u.thrower, "side": side, "own": u.owner_side,
                "fk": "inc" if u.fire_kind == "incendiary" else "mol" if u.fire_kind == "molotov" else None,
                "bl": [[b["name"], b["duration"], b.get("who")] for b in u.blinded] if u.type == "flash" else None,
                "t0": u.throw_time if u.throw_time is not None else pop, "t1": pop, "t2": end,
                "land": [round(land[0], 1), round(land[1], 1)],
                "r": units_to_pixels(map_name, UTIL_RADIUS_UNITS.get(u.type, 40.0), u.z, img_w),
                "path": [[[round(x), round(y)] for x, y in seg]
                         for seg in _path_px(map_name, u.trajectory, img_w, img_h)],
            })
        util.sort(key=lambda u: u["t0"] or 0)

        # player_death often has no side columns: fall back to the round's roster.
        side_of = {p["name"]: p["side"] for p in players}
        kills = [
            {"t": k.time_in_round, "by": k.attacker, "bys": k.attacker_side or side_of.get(k.attacker),
             "who": k.victim, "whos": k.victim_side or side_of.get(k.victim), "wpn": k.weapon,
             "hs": bool(k.headshot), "fl": _kill_flags(k)}
            for k in m.kills if k.time_in_round is not None
        ]
        names = set(side_of)
        shots = []
        for sh in m.shots:
            if sh.time_in_round is None or sh.shooter not in names:
                continue
            a = world_to_pixel(map_name, sh.x, sh.y, sh.feet_z, img_w, img_h)
            reach = SHOT_RANGE * max(0.15, math.cos(math.radians(sh.pitch)))
            ex = sh.x + reach * math.cos(math.radians(sh.yaw))
            ey = sh.y + reach * math.sin(math.radians(sh.yaw))
            b = world_to_pixel(map_name, ex, ey, sh.feet_z, img_w, img_h)
            if a is None or b is None:
                continue
            shots.append({"t": round(sh.time_in_round, 2), "by": sh.shooter,
                          "a": [round(a[0], 1), round(a[1], 1)], "b": [round(b[0], 1), round(b[1], 1)],
                          "hit": sh.hit if sh.hit in names else None})
        damage = [
            {"t": round(h.time_in_round, 2), "who": h.victim, "by": h.attacker, "dmg": h.damage, "hp": h.health,
             "wpn": h.weapon or "world", "hs": h.hitgroup == "head"}
            for h in m.damage if h.time_in_round is not None and h.victim in names and h.damage > 0
        ]
        bomb = None
        if m.bomb is not None and m.bomb.time_in_round is not None:
            bpx = (world_to_pixel(map_name, m.bomb.x, m.bomb.y, m.bomb.z, img_w, img_h)
                   if None not in (m.bomb.x, m.bomb.y, m.bomb.z) else None)
            bomb = {"t": m.bomb.time_in_round, "site": m.bomb.site, "by": m.bomb.planter,
                    "at": list(bpx) if bpx else None,
                    "defused": m.defuse_time, "exploded": m.explode_time}
        out[f"{demo}#{rno}"] = {
            "round": rno, "demo": _short_demo(demo), "t": m.t_team, "ct": m.ct_team,
            "winner": m.winner_team, "winner_side": m.winner_side, "reason": m.reason,
            "pistol": m.is_pistol, "dt": rp["dt"], "n": rp["n"], "end": rp["end"],
            "exec": m.exec_time, "exec_site": m.exec_site,
            "stacks": [{"t0": st.start_time, "t1": st.end_time, "area": _area_label(map_name, st.area),
                        "n": st.size} for st in m.ct_stacks],
            "retake": None if m.retake is None else {
                "kind": m.retake.kind, "t0": m.retake.start_time, "site": m.retake.site,
                "stack": m.retake.stack_area,
                "odds": f"{m.retake.ct_alive}v{m.retake.t_alive}", "outcome": m.retake.outcome,
                "defuses": [{"t": d["time"], "by": d["name"], "kit": d["kit"], "taps": d["taps"],
                             "done": d["done"]} for d in m.retake.defuses]},
            "players": players, "weapons": weapons, "util": util, "kills": kills, "bomb": bomb,
            "shots": shots, "damage": damage,
        }
    return out


def _json_for_script(obj) -> str:
    """JSON that is safe inside a script element (a "</" in a name cannot close the tag)."""
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/")


def build_viewer(
    demo_paths: list[str],
    image_path: str,
    *,
    team: Optional[str] = None,
    min_support: int = 3,
    map_name: Optional[str] = None,
    debug: bool = False,
    replay: bool = True,
) -> str:
    """Parse demos and return a complete HTML document (string).

    ``replay`` embeds every round's 2D replay (clicking a round in the page
    plays it). It makes the page a few MB bigger; turn it off for a light page.
    """
    results = parse_demos(demo_paths, replay=replay)
    records, round_meta = build_records(results)

    # Default map = the most common map across parsed rounds.
    if map_name is None:
        map_counts: dict[str, int] = defaultdict(int)
        for m in round_meta.values():
            map_counts[m.map_name] += 1
        map_name = max(map_counts, key=map_counts.get) if map_counts else "?"

    # Default team = the one appearing in the most demos (likely the target).
    team_demos: dict[str, set] = defaultdict(set)
    for res in results:
        if res.summary:
            for clan in (res.summary.teams or {}):
                team_demos[clan].add(Path(res.summary.path).name)
    teams_sorted = sorted(team_demos, key=lambda t: len(team_demos[t]), reverse=True)
    if team is None and teams_sorted:
        team = teams_sorted[0]

    img = Path(image_path)
    img_w, img_h, mime = _image_info(img)
    b64 = base64.b64encode(img.read_bytes()).decode("ascii")

    places = PlaceIndex.from_demos([r.path for r in results if r.summary])
    args = (records, round_meta, map_name, img_w, img_h, team, min_support)
    data = {
        "map": map_name,
        "team": team,
        "img_w": img_w,
        "img_h": img_h,
        "teams": {t: len(ds) for t, ds in team_demos.items()},
        "radii": UTIL_RADIUS_UNITS,
        "all": _points_for(*args, False, places),
        "pistol": _points_for(*args, True, places),
    }
    strats = find_strats(records, round_meta, min_support=2, sim_threshold=DEFAULT_SIM, team=team)
    data["strats"] = _strat_display(records, round_meta, strats, map_name, img_w, img_h, team, places)
    defenses = find_defenses(records, round_meta, min_support=2, team=team)
    data["strats"] += _defense_display(round_meta, defenses, map_name, img_w, img_h, team, places)
    retakes = find_retakes(records, round_meta, team=team)
    data["strats"] += _retake_display(records, round_meta, retakes, map_name, img_w, img_h, team, places)
    takes = find_takes(round_meta, team=team)
    data["strats"] += _take_display(records, round_meta, takes, map_name, img_w, img_h, team, places)
    stacks = find_stacks(round_meta, team=team)
    data["strats"] += _stack_display(records, round_meta, stacks, map_name, img_w, img_h, team, places)
    data["stack_rule"] = {"players": STACK_MIN_PLAYERS, "seconds": STACK_MIN_SECONDS}
    data["players"] = _player_profiles(round_meta, map_name, team, img_w, img_h, places)
    data["round_ctx"] = _round_context(round_meta, data["strats"], map_name)

    data["refs"] = []
    if debug:
        for name, (x, y, z) in REFERENCE_POINTS.get(map_name, {}).items():
            px = world_to_pixel(map_name, x, y, z, img_w, img_h)
            if px:
                data["refs"].append({"name": name, "x": px[0], "y": px[1]})

    replays = _replay_display(round_meta, map_name, img_w, img_h) if replay else {}
    data["replay_keys"] = sorted(replays)

    # Embed the SVG icons actually used by the replay (held item + pocket counts + kill feed).
    icon_stems: set[str] = set()
    for r in replays.values():
        for w in r["weapons"]:
            stem = _icon_stem(w)
            if stem:
                icon_stems.add(stem)
        for p in r["players"]:
            for _, h in (p.get("hold") or []):
                for stem, _count in (h.get("items") if isinstance(h, dict) else []):
                    icon_stems.add(stem)
        for k in r["kills"]:
            stem = _icon_stem(k.get("wpn") or "")
            if stem:
                icon_stems.add(stem)
            icon_stems.update(k.get("fl") or [])
    icons_dir = Path(__file__).resolve().parents[2] / "assets" / "icons"
    data["icons"] = _load_icons(icons_dir, icon_stems)
    # name (display or engine string, lowercased) -> icon stem; JS resolves via this.
    data["icon_names"] = {k: v for k, v in _ICON_ALIAS.items() if v in data["icons"]}

    # Split on the placeholders once, so JSON that happens to contain a
    # placeholder's text can never be substituted into.
    html = _HTML.replace("__IMG_SRC__", f"data:{mime};base64,{b64}")
    head, rest = html.split("__REPLAYS__", 1)
    mid, tail = rest.split("__DATA__", 1)
    return head + _json_for_script(replays) + mid + _json_for_script(data) + tail


# --- HTML template (plain HTML/CSS/JS, no dependencies) ---------------------
_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>CS2 Stratbook Viewer</title>
<style>
  :root { --bg:#0f1115; --panel:#171a21; --ink:#e6e6e6; --muted:#9aa0a6; --line:#2a2f3a; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
         font:14px/1.4 system-ui, Segoe UI, Roboto, sans-serif; }
  header { padding:10px 16px; border-bottom:1px solid var(--line); display:flex;
           gap:16px; align-items:baseline; flex-wrap:wrap; }
  header h1 { font-size:16px; margin:0; font-weight:600; }
  header .sub { color:var(--muted); }
  header .titlebox { display:flex; flex-direction:column; gap:2px; }
  header .ver { color:var(--muted); font-size:11px; }
  .wrap { display:flex; gap:16px; padding:16px; align-items:flex-start; flex-wrap:wrap; }
  .mapbox { position:relative; width:min(760px, 92vw); aspect-ratio:1/1; flex:0 0 auto;
            border:1px solid var(--line); border-radius:8px; overflow:hidden; background:#000; }
  .mapbox img { position:absolute; inset:0; width:100%; height:100%; display:block; }
  svg { position:absolute; inset:0; width:100%; height:100%; }
  .panel { background:var(--panel); border:1px solid var(--line); border-radius:8px;
           padding:14px; flex:1 1 320px; min-width:280px; max-width:100%; }
  /* Wide screens: map on the left, Strat and Players panels share the rest of
     the width and run the full height of the window, each scrolling inside. */
  @media (min-width: 1100px) {
    body { height:100vh; display:flex; flex-direction:column; overflow:hidden; }
    .wrap { flex:1 1 auto; min-height:0; flex-wrap:nowrap; align-items:stretch; }
    .mapbox { width:min(calc(100vh - 90px), 52vw); align-self:flex-start; }
    .panel { display:flex; flex-direction:column; min-height:0; overflow:hidden; }
    .panel > * { flex:0 0 auto; }
    .panel .list { flex:1 1 auto; max-height:none; min-height:120px; }
    #playersPanel #players { flex:1 1 auto; min-height:0; overflow:auto; }
  }
  .panel h2 { font-size:13px; text-transform:uppercase; letter-spacing:.04em;
              color:var(--muted); margin:0 0 8px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:10px; }
  label { display:inline-flex; gap:6px; align-items:center; cursor:pointer; }
  select, input[type=range] { background:#0c0e12; color:var(--ink);
           border:1px solid var(--line); border-radius:6px; padding:4px 6px; }
  .chip { display:inline-flex; align-items:center; gap:6px; padding:3px 8px;
          border:1px solid var(--line); border-radius:999px; }
  .dot { width:10px; height:10px; border-radius:50%; display:inline-block; }
  .list { max-height:360px; overflow:auto; border-top:1px solid var(--line); padding-top:8px; }
  .item { padding:6px 0; border-bottom:1px dashed var(--line); }
  .item b { font-weight:600; }
  .item .det, #pinned .det { color:var(--muted); font-size:12px; margin-top:2px; }
  #pinned { display:none; margin:12px 0 4px; padding:10px; border:1px solid var(--line);
            border-radius:8px; background:#0c0e12; max-height:300px; overflow:auto; }
  #pinned .throw { font-size:12px; padding:4px 6px; border-radius:4px; cursor:default; }
  #pinned .throw:hover, #pinned .throw.on { background:#1f2430; }
  /* Throws of the pinned utility: hover one to focus it and name its thrower. */
  #throws .thr { transition:opacity .1s; }
  #throws.focusing .thr:not(.on) { opacity:.12; }
  #throws .thr .lbl { display:none; }
  #throws .thr.on .lbl { display:block; }
  #throws .thr.on .fg { stroke-width:3; }
  #throws .thr.on .from { r:8; fill:#fde047; }
  text.sup { pointer-events:none; font-weight:700; fill:#fff; paint-order:stroke;
             stroke:#000; stroke-width:3px; text-anchor:middle; dominant-baseline:central; }
  .muted { color:var(--muted); }
  .player { padding:8px 6px; border-bottom:1px dashed var(--line); border-radius:4px; cursor:pointer; }
  .player:hover, .player.on { background:#1f2430; }
  .player .det { color:var(--muted); font-size:12px; margin-top:2px; }
  .player b.nm { font-size:14px; margin-right:4px; }
  .badge { display:inline-flex; align-items:center; gap:4px; padding:1px 7px; margin:2px 3px 2px 0;
           border-radius:999px; font-size:12px; border:1px solid var(--line); vertical-align:middle; }
  .badge.spot { background:#1e3a5f; border-color:#2f5d8f; color:#cfe3ff; }
  .badge.spot.alt { background:transparent; color:#9fb8d6; }
  .badge.awp { background:#14361f; border-color:#2f7a45; color:#86efac; }
  .badge svg { position:static; width:13px; height:13px; }
  circle { cursor:pointer; }
  /* Hovering a utility hides every other one until the mouse leaves it. */
  #plot .util { transition:opacity .12s; }
  #plot.isolating .util:not(.hot) { opacity:0; pointer-events:none; }
  /* CT setup: hovering a player or round shows only that round's CT positions. */
  #plot .plr { transition:opacity .12s; }
  #plot.round-focus .plr:not(.on) { opacity:.1; }
  .rnd { display:inline-block; margin:2px 4px 2px 0; padding:2px 6px; border-radius:4px;
         border:1px solid var(--line); font-size:12px; cursor:default; }
  .rnd:hover { background:#1f2430; }
  .w { color:#4ade80; } .l { color:#f87171; }
  #tip { position:fixed; pointer-events:none; background:#000d; border:1px solid var(--line);
         border-radius:6px; padding:6px 8px; font-size:12px; display:none; z-index:10; max-width:260px; }

  /* Hovering a utility (on the map or in the list): the radar dims, every
     other utility hides, the hovered one pulses and is named on the map, and
     its throws are previewed with paths running from thrower to landing. */
  .mapbox img { transition:filter .3s; }
  .mapbox.spot img { filter:brightness(.55) saturate(.75); }
  #plot { transition:opacity .35s; }
  #plot .util > circle.main { transition:fill-opacity .15s, stroke-width .15s; }
  #plot .util.hot > circle.main { fill-opacity:.6; stroke-width:3; }
  #plot .util.hot > circle.main.he { fill-opacity:1; stroke-opacity:.8; }
  #plot .util .pulse { display:none; pointer-events:none; }
  #plot .util.hot .pulse { display:block; animation:pulse 1.2s ease-out infinite;
                           transform-box:fill-box; transform-origin:center; }
  @keyframes pulse { from { transform:scale(1); opacity:.9; } to { transform:scale(1.7); opacity:0; } }
  #plot .util .callout { display:none; font-size:14px; }
  #plot .util.hot .callout { display:block; animation:fadein .2s ease-out; }
  @keyframes fadein { from { opacity:0; } to { opacity:1; } }
  #throws .fg { animation:march .9s linear infinite; }
  @keyframes march { to { stroke-dashoffset:-22; } }
  #throws .land, #throws .from { animation:pop .3s ease-out; transform-box:fill-box; transform-origin:center; }
  @keyframes pop { from { transform:scale(0); } to { transform:scale(1); } }
  #throws.live .thr { cursor:pointer; }
  .list .item { border-left:3px solid transparent; padding-left:7px; border-radius:3px;
                transition:background .12s, opacity .15s, border-color .12s; }
  .list.hovering .item.u:not(.hot) { opacity:.4; }
  .list .item.u.hot { background:#1f2430; border-left-color:var(--c, #fff); }
  .list .item.u.pinned { border-left-color:var(--c, #fff); background:#191d26; }
  .rnd.play { cursor:pointer; color:var(--ink); }
  .rnd.play:hover { background:#2a3242; border-color:#4b5a75; }
  .rnd.playing, #pinned .throw.playing { background:#163049 !important; border-color:#3b82f6; }
  #pinned .throw { cursor:pointer; }
  #pinned .throw .pl { color:#60a5fa; margin-right:4px; }
  .setup .rnd[data-key] { cursor:pointer; }

  /* 2D round replay: drawn over the same radar, the static map fades out. */
  #replay { opacity:0; pointer-events:none; transition:opacity .35s; }
  .mapbox.replaying #replay { opacity:1; pointer-events:auto; }
  .mapbox.replaying #plot { opacity:0; pointer-events:none; }
  .mapbox.replaying img { filter:brightness(.85); }
  .rp-ui { position:absolute; opacity:0; pointer-events:none; visibility:hidden; z-index:2;
           transition:opacity .35s, transform .35s, visibility 0s .35s; }
  .mapbox.replaying .rp-ui { opacity:1; transform:none; visibility:visible; transition-delay:0s; }
  .mapbox.replaying #rpBar, .mapbox.replaying #rpTop { pointer-events:auto; transform:none; }
  #rpTop { top:10px; right:12px; width:clamp(150px, 27%, 230px); transform:translateY(-12px);
           text-align:right; font-size:12px; text-shadow:0 1px 2px #000; }
  #rpClock { font:700 26px/1.1 ui-monospace, Consolas, monospace; }
  #rpClock.bomb { color:#f87171; }
  #rpResult { margin-top:4px; font-weight:600; }
  #rpFeed { top:10px; right:calc(24px + clamp(150px, 27%, 230px)); display:flex; flex-direction:column; gap:3px; align-items:flex-end; }
  #rpFeed .kf { background:#000d; border:1px solid #3a4150; border-radius:6px; padding:4px 10px; font-size:12px;
                animation:slidein .25s ease-out; white-space:nowrap; display:grid; align-items:center; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); min-width:320px; }
  #rpFeed .kf.mine { background:#000; border:2px solid #ef2b2b; padding:3px 9px; box-shadow:0 2px 10px #000a; }
  /* Every part of the card is separated by a clear margin (and thin dividers). */
  #rpFeed .kfa { font-weight:700; overflow:hidden; text-overflow:ellipsis; text-align:right; padding-right:12px; border-right:1px solid #3a4150; }
  #rpFeed .kfw { font-weight:700; overflow:hidden; text-overflow:ellipsis; text-align:left; padding-left:12px; border-left:1px solid #3a4150; }
  /* Middle group: weapon icon and kill type pill, spaced apart. */
  #rpFeed .kmid { display:flex; align-items:center; justify-content:center; gap:9px; padding:0 12px; }
  /* Icons must never be compressed by the layout — each card keeps its own fixed size. */
  #rpFeed .kmid img { position:static; inset:auto; filter:none; transition:none; flex:0 0 auto; display:block; height:16px; width:auto; max-width:none; object-fit:contain; }
  #rpFeed .kt { font-size:9.5px; letter-spacing:.7px; text-transform:uppercase; color:#cbd5e1; white-space:nowrap;
                border:1px solid #3a4150; background:#141821; padding:2px 6px; border-radius:999px; }
  #rpFeed .kt.headshot { color:#fde047; border-color:#7c5e10; background:#241f08; }
  @keyframes slidein { from { transform:translateX(20px); opacity:0; } to { transform:none; opacity:1; } }
  #rpBar { left:0; right:0; bottom:0; transform:translateY(24px); padding:18px 10px 8px;
           background:linear-gradient(transparent, #000d 35%); font-size:12px; }
  /* Rosters: one bar per player, filled to their health, like the in-game HUD. */
  #rpRoster { margin-top:8px; text-align:left; text-shadow:none; }
  #rpRoster .team { margin-bottom:6px; }
  #rpRoster .tn { font-size:11px; font-weight:600; margin-bottom:2px; white-space:nowrap; overflow:hidden;
                  text-overflow:ellipsis; text-align:right; text-shadow:0 1px 2px #000; }
  #rpRoster .pc { position:relative; height:19px; margin-bottom:2px; background:#0b0e13d9; border-radius:3px;
                  overflow:hidden; transition:opacity .2s; }
  #rpRoster .pc i { position:absolute; left:0; top:0; bottom:0; background:var(--c); opacity:.35; transition:width .15s; }
  /* Health just lost: a pale bar that drains after the hit, like the in-game HUD. */
  #rpRoster .pc u { position:absolute; left:0; top:0; bottom:0; background:#fca5a5; opacity:.45; transition:width .5s .35s; }
  #rpRoster .pc span { position:relative; display:flex; justify-content:space-between; gap:6px; padding:1px 6px;
                       white-space:nowrap; line-height:17px; }
  #rpRoster .pc b { overflow:hidden; text-overflow:ellipsis; }
  #rpRoster .pc em { font-style:normal; color:#c5cad3; font-size:11px; overflow:hidden; text-overflow:ellipsis; display:flex; align-items:center; gap:4px; white-space:nowrap; }
  #rpRoster .pc em img { position:static; inset:auto; filter:none; transition:none; flex:0 0 auto !important; min-width:0; display:block; width:auto; height:12px; }
  #rpRoster .pc em .hpnum { font-weight:700; color:#e5e7eb; margin-left:auto; }
  #rpRoster .pc.dead { opacity:.4; }
  #rpRoster .pc.dead b { text-decoration:line-through; }
  #rpRoster .pc.hl { box-shadow:inset 0 0 0 1px #fff; }
  .rp-seek { position:relative; height:22px; }
  #rpMarks { position:absolute; left:6px; right:6px; top:0; height:8px; pointer-events:none; }
  #rpMarks i { position:absolute; top:0; width:3px; height:8px; margin-left:-1px; border-radius:1px; }
  #rpMarks i.big { height:12px; top:-3px; width:4px; box-shadow:0 0 0 1px #000; }
  #rpSeek { position:absolute; left:0; right:0; bottom:0; width:100%; margin:0; padding:0;
            background:transparent; border:0; accent-color:#60a5fa; }
  .rp-ctrl { display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
  .rp-ctrl button { background:#1b2029; color:var(--ink); border:1px solid #333a47; border-radius:5px;
                    padding:2px 8px; cursor:pointer; font:inherit; }
  .rp-ctrl button:hover { background:#273040; }
  .rp-ctrl button.on { background:#1e3a5f; border-color:#3b82f6; }
  #rpTime { font-family:ui-monospace, Consolas, monospace; min-width:92px; }
  #replay text { pointer-events:none; }

  /* CT stacks: a dashed blue zone on the overview (shown whatever the min
     support), the stackers' positions while hovered, buy badges in lists. */
  #plot .stk .zone { fill:#3b82f6; fill-opacity:.12; stroke:#60a5fa; stroke-width:2;
                     stroke-dasharray:8 5; cursor:pointer; transition:fill-opacity .15s; }
  #plot .stk.hot .zone { fill-opacity:.3; stroke-width:3; }
  #plot .stk .stklbl { fill:#bfdbfe; }
  #plot.isolating .stk:not(.hot) { opacity:.25; }
  #plot .stk-bg .zone { pointer-events:none; cursor:default; }
  .badge.buy { background:transparent; }
  .list .item.k { border-left:3px solid #3b82f6; padding-left:7px; cursor:pointer; background:#121a28; }
  .list .item.k.hot { background:#1b2840; }
  .stk-rnd { display:block; }
  /* CT retakes: each CT's route from the plant, the bomb, start positions. */
  #plot .rtp polyline { fill:none; stroke-linecap:round; stroke-linejoin:round; pointer-events:none; }
  #plot .rtp .fg { stroke-width:2; stroke-dasharray:6 4; }
  #plot .rtp.no .fg { stroke-dasharray:2 5; opacity:.6; }
  #plot.round-focus .rtp:not(.on), #plot.round-focus .bomb:not(.on) { opacity:.08; }
  #plot .bomb rect { fill:#dc2626; stroke:#000; stroke-width:1.5; }
</style>
</head>
<body>
<header>
  <div class="titlebox">
    <h1>CS2 Stratbook — <span id="teamName"></span></h1>
    <div class="ver">v0.1.0</div>
  </div>
  <span class="sub" id="mapName"></span>
  <span class="sub" id="teamPick"></span>
</header>

<div class="wrap">
  <div class="mapbox" id="mapbox">
    <img src="__IMG_SRC__" alt="map"/>
    <svg id="plot" viewBox="0 0 1000 1000" preserveAspectRatio="none"></svg>
    <svg id="replay" viewBox="0 0 1000 1000" preserveAspectRatio="none"></svg>
    <div class="rp-ui" id="rpTop"><div id="rpTitle"></div><div id="rpClock"></div><div id="rpResult"></div>
      <div id="rpRoster"></div></div>
    <div class="rp-ui" id="rpFeed"></div>
    <div class="rp-ui" id="rpBar">
      <div class="rp-seek"><div id="rpMarks"></div><input type="range" id="rpSeek" min="0" max="1" step="0.05" value="0"/></div>
      <div class="rp-ctrl">
        <button id="rpPlay" title="play / pause (space)">⏸</button>
        <button id="rpBack" title="back 5s (←)">−5s</button>
        <button id="rpFwd" title="forward 5s (→)">+5s</button>
        <span id="rpTime"></span>
        <span id="rpSpeed">
          <button data-sp="0.5">½×</button><button data-sp="1">1×</button><button data-sp="2">2×</button><button data-sp="4">4×</button>
        </span>
        <span style="flex:1"></span>
        <button id="rpClose" title="back to the map (Esc)">✕ back to map</button>
      </div>
    </div>
  </div>

  <div class="panel">
    <h2>Strat</h2>
    <div class="row">
      <select id="strat" style="flex:1 1 0;width:100%;min-width:0;max-width:100%"><option value="">— all consistencies —</option></select>
    </div>

    <h2>Filters</h2>
    <div class="row" id="modeRow">
      <label><input type="radio" name="mode" value="all" checked/> Every round</label>
      <label><input type="radio" name="mode" value="pistol"/> Pistol rounds</label>
    </div>
    <div class="row">
      Side:
      <label><input type="radio" name="side" value="all" checked/> Both</label>
      <label><input type="radio" name="side" value="T"/> T</label>
      <label><input type="radio" name="side" value="CT"/> CT</label>
    </div>
    <div class="row" id="types"></div>
    <div class="row">
      Min support: <input type="range" id="minsup" min="2" max="15" value="3"/>
      <span id="minsupVal">3</span>
    </div>
    <div class="row">
      <label title="Merge circles of the same utility type and side that land next to each other into one"><input type="checkbox" id="groupNear" checked/> Group nearby utility</label>
    </div>

    <div class="muted" id="legend" style="font-size:12px"></div>

    <div id="pinned"></div>

    <h2 style="margin-top:14px">Consistencies <span class="muted" id="count"></span></h2>
    <div class="list" id="list"></div>
  </div>

  <div class="panel" id="playersPanel">
    <h2>Players</h2>
    <div class="row">
      <label><input type="radio" name="pside" value="CT" checked/> CT</label>
      <label><input type="radio" name="pside" value="T"/> T</label>
    </div>
    <div class="muted" style="font-size:12px;margin-bottom:8px">
      Where each player is 20s into the round and what they are holding (pistol rounds left out
      of weapon stats). Hover a player to see their spots on the map, click to keep them shown.
      <span style="color:#4ade80">●</span> AWP <span style="color:#fff">●</span> default
      <span style="color:#f97316">●</span> off-meta <span style="color:#8b93a1">●</span> eco
    </div>
    <div id="players"></div>
  </div>
</div>

<div id="tip"></div>

<script type="application/json" id="replays">__REPLAYS__</script>
<script>
const DATA = __DATA__;
const COLORS = { smoke:"#9aa7b4", flash:"#eab308", he:"#ef4444", molotov:"#f97316", decoy:"#a855f7" };
const TYPES = ["smoke","flash","he","molotov","decoy"];

document.getElementById("teamName").textContent = DATA.team || "(unknown)";
document.getElementById("mapName").textContent = DATA.map || "";
const picks = Object.entries(DATA.teams||{}).map(([t,n])=>`${t} (${n})`).join("  ·  ");
document.getElementById("teamPick").textContent = picks ? "teams: " + picks : "";

// Type toggles
const typesBox = document.getElementById("types");
const typeState = {};
TYPES.forEach(t => {
  typeState[t] = true;
  const l = document.createElement("label");
  l.innerHTML = `<input type="checkbox" data-type="${t}" checked/>
    <span class="dot" style="background:${COLORS[t]}"></span>${t}`;
  typesBox.appendChild(l);
});

// Strat dropdown
const stratSel = document.getElementById("strat");
const defGroup = document.createElement("optgroup");
defGroup.label = "CT defenses — how the CTs answer each site's execs";
const retakeGroup = document.createElement("optgroup");
retakeGroup.label = "CT retakes — what the CTs do after the plant (every one)";
const takeGroup = document.createElement("optgroup");
  takeGroup.label = "T takes — Ts take an area from the CTs, with utility or by fights (every one)";
const stackGroup = document.createElement("optgroup");
const STACK_RULE = DATA.stack_rule || { players: 4, seconds: 10 };
stackGroup.label = `CT stacks — ${STACK_RULE.players}+ CTs in one area for ${STACK_RULE.seconds}s+ (every one)`;
(DATA.strats || []).forEach(s => {
  const o = document.createElement("option");
  o.value = String(s.id);
  o.textContent = s.label;
  (s.kind === "defense" ? defGroup : s.kind === "stack" ? stackGroup
    : s.kind === "retake" ? retakeGroup : s.kind === "take" ? takeGroup : stratSel).appendChild(o);
});
if (stackGroup.children.length) stratSel.appendChild(stackGroup);
if (retakeGroup.children.length) stratSel.appendChild(retakeGroup);
if (defGroup.children.length) stratSel.appendChild(defGroup);
if (takeGroup.children.length) stratSel.appendChild(takeGroup);

const plot = document.getElementById("plot");
const tip = document.getElementById("tip");
const sx = 1000 / DATA.img_w, sy = 1000 / DATA.img_h; // viewBox is 1000x1000

// Debug calibration overlay: these labels should sit on the real map features.
function drawRefs() {
  for (const r of (DATA.refs || [])) {
    const g = document.createElementNS("http://www.w3.org/2000/svg","g");
    const c = document.createElementNS("http://www.w3.org/2000/svg","circle");
    c.setAttribute("cx", r.x*sx); c.setAttribute("cy", r.y*sy); c.setAttribute("r", 9);
    c.setAttribute("fill","none"); c.setAttribute("stroke","#00e5ff"); c.setAttribute("stroke-width","2.5");
    const t = document.createElementNS("http://www.w3.org/2000/svg","text");
    t.setAttribute("x", r.x*sx+11); t.setAttribute("y", r.y*sy+4);
    t.setAttribute("fill","#00e5ff"); t.setAttribute("font-size","13"); t.textContent = r.name;
    g.appendChild(c); g.appendChild(t); plot.appendChild(g);
  }
}

function selectedStrat() {
  const v = stratSel.value;
  if (v === "") return null;
  return (DATA.strats || []).find(s => String(s.id) === v) || null;
}

function state() {
  const mode = document.querySelector('input[name=mode]:checked').value;
  const side = document.querySelector('input[name=side]:checked').value;
  const minsup = +document.getElementById("minsup").value;
  return { mode, side, minsup };
}

function current() {
  const { mode, side, minsup } = state();
  const pts = (DATA[mode] || []).filter(p =>
    typeState[p.type] &&
    (side === "all" || p.side === side)
  );
  // Group before the min-support filter, so spots that only pass together still show.
  return groupNear(pts).filter(p => p.support >= minsup);
}

// ---- Grouping nearby utility -------------------------------------------------
// Consistencies are found per 200-unit grid cell, so one smoke spot often shows
// up as two or three overlapping circles. Same type + side + team whose
// landings are within GROUP link distance are merged into one group point (its
// throws, rounds and numbers combined); the members are still drawn at real size.
const GROUP_MIN_UNITS = 220;   // link distance floor (flashes have no real radius)
const GROUP_MAX_DZ = 160;      // don't merge across map levels (Nuke upper / lower)
const groupBox = document.getElementById("groupNear");
const groupCache = new Map();
let pointIds = 0;
function linkDist(type) { return Math.max((DATA.radii || {})[type] || 40, GROUP_MIN_UNITS); }
function nearBy(a, b, k) {
  if (!a.world || !b.world) return false;
  const [ax, ay, az] = a.world, [bx, by, bz] = b.world;
  return Math.hypot(ax - bx, ay - by) <= k * linkDist(a.type) && Math.abs(az - bz) <= GROUP_MAX_DZ;
}
function groupNear(pts) {
  if (!groupBox.checked) return pts;
  const groups = [];
  // Strongest spots first; a spot joins a group it touches, as long as the group
  // stays compact (every member within twice the link distance), so no long chains.
  for (const p of [...pts].sort((a, b) => b.support - a.support)) {
    const g = groups.find(g => g[0].type === p.type && g[0].side === p.side && g[0].team === p.team &&
      g.some(q => nearBy(p, q, 1)) && g.every(q => nearBy(p, q, 2)));
    if (g) g.push(p); else groups.push([p]);
  }
  return groups.map(g => g.length === 1 ? g[0] : mergeGroup(g));
}
function roundSort(a, b) {
  const da = a.key.slice(0, a.key.lastIndexOf("#")), db = b.key.slice(0, b.key.lastIndexOf("#"));
  return da < db ? -1 : da > db ? 1 : (a.round - b.round) || ((a.tsec ?? 0) - (b.tsec ?? 0));
}
// One point standing for several nearby ones. Cached, so it is the same object
// on every render and stays pinned.
function mergeGroup(ms) {
  for (const p of ms) if (p._id == null) p._id = ++pointIds;
  const id = ms.map(p => p._id).sort((a, b) => a - b).join(",");
  if (groupCache.has(id)) return groupCache.get(id);
  const throws = ms.flatMap(p => p.throws || []).sort(roundSort);
  const byRound = new Map();
  for (const t of throws) if (!byRound.has(t.key)) byRound.set(t.key, t);
  const support = byRound.size;
  const demos = new Set([...byRound.keys()].map(k => k.slice(0, k.lastIndexOf("#")))).size;
  const pistol = [...byRound.values()].filter(t => t.pistol).length;
  const wins = [...byRound.values()].filter(t => t.won).length;
  const sites = {};
  for (const k of byRound.keys()) { const s = ((DATA.round_ctx || {})[k] || {}).site || "none"; sites[s] = (sites[s] || 0) + 1; }
  const thr = new Map(), seen = new Set();
  for (const t of throws) if (t.by && !seen.has(t.by + "|" + t.key)) {
    seen.add(t.by + "|" + t.key); thr.set(t.by, (thr.get(t.by) || 0) + 1);
  }
  const pops = throws.map(t => t.psec).filter(v => v != null).sort((a, b) => a - b);
  const W = ms.reduce((a, p) => a + p.support, 0);
  const x = ms.reduce((a, p) => a + p.x * p.support, 0) / W, y = ms.reduce((a, p) => a + p.y * p.support, 0) / W;
  const places = new Map();
  for (const p of ms) { const k = p.place || "unknown spot"; places.set(k, (places.get(k) || 0) + p.support); }
  const placeList = [...places.entries()].sort((a, b) => b[1] - a[1]).map(e => e[0]);
  const head = ms[0].title.split(" → ")[0];
  const g = {
    group: true, members: ms,
    x, y, r: Math.max(...ms.map(p => p.r)),
    type: ms[0].type, team: ms[0].team, side: ms[0].side,
    place: placeList.join(" / "),
    title: `${head} → ${placeList.slice(0, 3).join(" / ")}${placeList.length > 3 ? " …" : ""}`,
    support, demos, pistol, wins, sites,
    time: pops.length ? mmss(pops[Math.floor(pops.length / 2)]) : null,
    denom: ms[0].denom,
    freq: ms[0].denom ? Math.round(support / ms[0].denom * 100) / 100 : null,
    throwers: [...thr.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3),
    world: ms[0].world,
    throws,
  };
  groupCache.set(id, g);
  return g;
}

function radius(n) { return Math.min(26, 5 + n * 1.1); }

// ---- Individual throws: flight paths + where each thrower stood ------------
const NS = "http://www.w3.org/2000/svg";
let pinned = null;  // utility whose throws stay on the map after a click

function svgEl(tag, attrs) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}

function clearThrows() { const o = document.getElementById("throws"); if (o) o.remove(); }

// Draw every throw of a utility: flight path, thrower (white dot, named when
// focused) and landing. When the utility is pinned the throws are hoverable:
// hovering one focuses it and shows the round it was part of.
// focus = index of one throw to highlight (others dimmed), or null for all.
function drawThrows(p, focus) {
  clearThrows();
  const live = pinned === p;
  const g = svgEl("g", { id: "throws", class: live ? "live" : "", "pointer-events": live ? "auto" : "none" });
  const col = COLORS[p.type] || "#fff";
  (p.throws || []).forEach((t, i) => {
    const tg = svgEl("g", { class: "thr", "data-i": i });
    for (const seg of t.path || []) {
      const pts = seg.map(([x, y]) => `${x*sx},${y*sy}`).join(" ");
      tg.appendChild(svgEl("polyline", { points: pts, fill: "none", stroke: "#000", "stroke-width": 4,
        "stroke-opacity": 0.55, class: "bg" }));
      tg.appendChild(svgEl("polyline", { points: pts, fill: "none", stroke: col, "stroke-width": 2,
        "stroke-dasharray": "7 4", class: "fg" }));
      // wide invisible stroke so the path is easy to hover. Only when pinned:
      // its own pointer-events beats the group's "none", so on a hover preview
      // it stole the pointer from the utility and the preview flickered.
      tg.appendChild(svgEl("polyline", { points: pts, fill: "none", stroke: "transparent", "stroke-width": 12,
        "pointer-events": live ? "stroke" : "none" }));
    }
    if (t.land) tg.appendChild(svgEl("circle", { cx: t.land[0]*sx, cy: t.land[1]*sy, r: 4, fill: col,
      stroke: "#000", "stroke-width": 1.5, class: "land" }));
    if (t.from) {
      tg.appendChild(svgEl("circle", { cx: t.from[0]*sx, cy: t.from[1]*sy, r: 5, fill: "#fff",
        stroke: "#000", "stroke-width": 1.5, class: "from" }));
      if (t.by) {
        const lbl = svgEl("text", { x: t.from[0]*sx + 10, y: t.from[1]*sy, class: "sup lbl", "font-size": 13,
          style: "text-anchor:start" });
        lbl.textContent = `${t.by} · ${t.thrown || t.pop || "?"}`;
        tg.appendChild(lbl);
      }
    }
    if (live) {
      // Keep the utility lit while on its throws (they lie on top of its circle).
      tg.addEventListener("mouseenter", () => { keepHover(p); focusThrow(i); });
      tg.addEventListener("mousemove", e => placeTip(e, throwContextTip(p, t)));
      tg.addEventListener("mouseleave", () => { tip.style.display = "none"; focusThrow(null); hoverUtil(p, false, "throws"); });
      tg.addEventListener("click", e => { e.stopPropagation(); watchThrow(p, t); });
    }
    g.appendChild(tg);
  });
  plot.appendChild(g);
  focusThrow(focus);
}

// Highlight one throw (others fade) without redrawing, so hovering stays smooth.
function focusThrow(i) {
  const g = document.getElementById("throws");
  if (!g) return;
  g.classList.toggle("focusing", i != null);
  for (const tg of g.querySelectorAll(".thr")) tg.classList.toggle("on", i != null && +tg.dataset.i === i);
  for (const d of document.querySelectorAll("#pinned .throw"))
    d.classList.toggle("on", i != null && +d.dataset.i === i);
}

// The situation one throw was part of: round, score context, which strat /
// CT setup / CT defense the round belongs to, timing against the T exec.
function throwContextTip(p, t) {
  const c = (DATA.round_ctx || {})[t.key] || {};
  const lines = [`<b style="color:${COLORS[p.type]}">${esc(p.title)}</b>`];
  lines.push(`thrown by <b>${esc(t.by || "?")}</b>${t.side ? " (" + t.side + ")" : ""} at ${t.thrown || t.pop || "?"}` +
    (t.pop && t.thrown && t.pop !== t.thrown ? `, popped ${t.pop}` : ""));
  lines.push(`R${t.round}${t.pistol ? " (pistol)" : ""}${t.vs ? " vs " + esc(t.vs) : ""} · ${esc(t.demo)}` +
    (t.won == null ? "" : t.won ? " · <span class='w'>won</span>" : " · <span class='l'>lost</span>"));
  if (c.exec) {
    let ex = `T exec ${c.exec}${c.exec_site ? " onto " + c.exec_site : ""}` +
      (c.exec_kind === "plant" ? " (at the plant)" : "");
    if (t.tsec != null && c.exec_sec != null) {
      const d = Math.round(t.tsec - c.exec_sec);
      ex += d === 0 ? " · thrown as the exec started" : d > 0 ? ` · thrown ${d}s after it` : ` · thrown ${-d}s before it`;
    }
    lines.push(ex);
  }
  lines.push(c.site ? `bomb planted ${esc(c.site)}` : "no plant");
  if (c.buy && (c.buy.CT || c.buy.T))
    lines.push(["CT", "T"].filter(sd => c.buy[sd]).map(sd => `${sd} ${buyBadge(c.buy[sd])}`).join(" · "));
  const ins = c.in || [];
  if (ins.length) {
    lines.push(`<div style="margin-top:4px;border-top:1px solid #333;padding-top:4px">part of:</div>` +
      ins.map(x => `• ${esc(x.plan)}`).join("<br>"));
  } else {
    lines.push(`<span class="muted">not part of any recurring strat, setup or defense</span>`);
  }
  if (t.blinded) lines.push(blindLine(t).replace(/^<br>(&nbsp;)*/, ""));
  if (REPLAY_KEYS.has(t.key)) lines.push(`<span style="color:#60a5fa">▶ click to watch this round</span>`);
  return lines.join("<br>");
}

function throwLine(t) {
  return `${t.vs ? "vs " + esc(t.vs) : esc(t.demo)} · R${t.round}${t.pistol ? " (pistol)" : ""}` +
    ` · thrown ${t.thrown || t.pop || "?"}` + (t.by ? ` by ${esc(t.by)}` : "") +
    (t.won == null ? "" : t.won ? " · <span style='color:#4ade80'>won</span>" : " · <span style='color:#f87171'>lost</span>") +
    blindLine(t);
}

// Flashes: who each one blinded and for how long (enemies red, own team/self muted).
function blindLine(t) {
  if (!t.blinded) return "";
  if (!t.blinded.length) return `<br>&nbsp;&nbsp;<span class="muted">blinded nobody</span>`;
  return `<br>&nbsp;&nbsp;blinded ` + t.blinded.map(b => {
    const txt = `${esc(b.name)} ${b.dur.toFixed(1)}s`;
    return b.who === "enemy" ? `<span style="color:#f87171">${txt}</span>`
      : `<span class="muted">${txt} (${b.who === "self" ? "self" : "teammate"})</span>`;
  }).join(", ");
}

// Flashes: on average, how many enemies each one blinded and for how long.
function flashSummary(p) {
  const ts = (p.throws || []).filter(t => t.blinded);
  if (p.type !== "flash" || !ts.length) return null;
  const enemy = ts.flatMap(t => t.blinded.filter(b => b.who === "enemy"));
  const team = ts.flatMap(t => t.blinded.filter(b => b.who !== "enemy"));
  const avg = enemy.length ? enemy.reduce((a, b) => a + b.dur, 0) / enemy.length : 0;
  let txt = `blinds ${(enemy.length / ts.length).toFixed(1)} enemies per flash` +
    (enemy.length ? `, ${avg.toFixed(1)}s on average` : "");
  if (team.length) txt += ` · ${(team.length / ts.length).toFixed(1)} teammates/self`;
  return txt;
}

function throwsTip(p) {
  const ts = p.throws || [];
  if (!ts.length) return "";
  const shown = ts.slice(0, 8).map(t => "• " + throwLine(t)).join("<br>");
  const more = ts.length > 8 ? `<br>+${ts.length - 8} more` : "";
  return `<div style="margin-top:6px;border-top:1px solid #333;padding-top:4px">${shown}${more}` +
    `<br><span class="muted">dashed line = flight path · white dot = thrower · click to pin</span></div>`;
}

function showPinned() {
  const box = document.getElementById("pinned");
  if (!pinned) { box.style.display = "none"; box.innerHTML = ""; return; }
  box.style.display = "block";
  box.innerHTML =
    `<div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">` +
    `<b style="color:${COLORS[pinned.type]}">${esc(pinned.title)}</b>` +
    `<a href="#" id="unpin" class="muted">✕ clear</a></div>` +
    `<div class="det">${(pinned.throws||[]).length} throws — hover one here or on the map to see who threw it ` +
    `and in what round, click one to watch the whole round</div>`;
  (pinned.throws || []).forEach((t, i) => {
    const d = document.createElement("div");
    d.className = "throw";
    d.dataset.i = i;
    d.dataset.key = t.key;
    const can = REPLAY_KEYS.has(t.key);
    d.innerHTML = (can ? `<span class="pl">▶</span>` : "") + throwLine(t);
    if (can) d.title = "Watch this round";
    d.addEventListener("mouseenter", () => focusThrow(i));
    d.addEventListener("mouseleave", () => focusThrow(null));
    d.addEventListener("click", () => watchThrow(pinned, t));
    box.appendChild(d);
  });
  document.getElementById("unpin").addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); unpin(); });
  markPlaying();
}

function markPinned() {
  for (const li of document.querySelectorAll("#list .item.u")) li.classList.toggle("pinned", li._p === pinned);
}
function pin(p) { pinned = p; drawThrows(p, null); showPinned(); markPinned(); }
function unpin() { pinned = null; clearThrows(); showPinned(); markPinned(); }

// Hover a utility, on the map ("map") or in the list ("list"): dim the radar,
// hide every other utility, pulse and name this one, light up its list row
// (fading the rest) and preview its throws. Leaving restores the pinned one.
// Leaving is deferred by UNHOVER_MS and cancelled by the next enter, so moving
// between a group's circles, onto a pinned throw path or straight onto another
// utility never turns the spotlight off for a frame (that was the flicker).
const WIDE = window.matchMedia("(min-width: 1100px)");
const UNHOVER_MS = 80;
let hovered = null, unhoverTimer = 0;
function hoverUtil(p, on, from, now) {
  if (on) {
    clearTimeout(unhoverTimer);
    if (hovered === p) return;  // already lit: nothing to redo
    if (hovered) setHover(hovered, false);
    hovered = p;
    setHover(p, true, from);
  } else if (hovered === p) {
    clearTimeout(unhoverTimer);
    const off = () => { if (hovered === p) { hovered = null; setHover(p, false); } };
    if (now) off(); else unhoverTimer = setTimeout(off, UNHOVER_MS);
  }
}
// On a throw path: keep the utility lit if it already is, but never light it
// (that dimmed the whole map every time the pointer crossed a thin path).
function keepHover(p) { if (hovered === p) clearTimeout(unhoverTimer); }
function setHover(p, on, from) {
  const list = document.getElementById("list");
  const g = p._g && p._g.isConnected ? p._g : null;
  const li = p._li && p._li.isConnected ? p._li : null;
  if (g) g.classList.toggle("hot", on);
  plot.classList.toggle("isolating", on && !!g);
  mapbox.classList.toggle("spot", on && !!g);
  if (li) li.classList.toggle("hot", on);
  list.classList.toggle("hovering", on && !!li);
  // No bring-to-front: every other utility is hidden while isolating, and
  // moving the node under the pointer makes Chrome re-fire leave / enter.
  if (on) {
    if (li && from === "map" && WIDE.matches) li.scrollIntoView({ block: "nearest", behavior: "smooth" });
    if (pinned !== p) drawThrows(p, null);
  } else if (pinned) {
    if (pinned !== p) drawThrows(pinned, null);
  } else clearThrows();
}

// Shared hover/click behaviour for every utility circle. The events go on the
// utility's <g>, once: mouseenter / mouseleave don't fire when the pointer
// moves between its circles (a group draws several).
function attach(c, p, tipFn, grp) {
  p._g = grp;
  if (grp._wired) return;
  grp._wired = true;
  grp.addEventListener("mouseenter", () => hoverUtil(p, true, "map"));
  grp.addEventListener("mousemove", e => tipFn(e, p));
  grp.addEventListener("mouseleave", () => { tip.style.display = "none"; hoverUtil(p, false, "map"); });
  grp.addEventListener("click", e => { e.stopPropagation(); pin(p); });
}

// Big pulsing ring and the utility's name above it, shown while it is hovered.
function hoverDecor(g, p, X, Y, r, col, label) {
  g.appendChild(svgEl("circle", { cx: X, cy: Y, r, fill: "none", stroke: col, "stroke-width": 2.5, class: "pulse" }));
  const t = svgEl("text", { x: X, y: Math.max(16, Y - r - 12), class: "sup callout" });
  t.textContent = label;
  g.appendChild(t);
}

function drawDot(p, n, tipFn) {
  const c = document.createElementNS("http://www.w3.org/2000/svg","circle");
  c.setAttribute("cx", p.x * sx);
  c.setAttribute("cy", p.y * sy);
  c.setAttribute("r", radius(n));
  c.setAttribute("fill", COLORS[p.type] || "#fff");
  c.setAttribute("fill-opacity", "0.5");
  c.setAttribute("stroke", COLORS[p.type] || "#fff");
  c.setAttribute("stroke-width", "1.5");
  c.setAttribute("class", "main");
  const g = svgEl("g", { class: "util" });
  attach(c, p, tipFn, g);
  g.appendChild(c);
  hoverDecor(g, p, p.x * sx, p.y * sy, radius(n), COLORS[p.type] || "#fff", `${p.title} · ${n}×`);
  plot.appendChild(g);
}

// A radial gradient that follows HE damage falloff (Gaussian, sigma = radius / 3). It lives in
// its own hidden <svg> because #plot is wiped on every render. Returns the gradient's id.
function heFalloffGrad(col) {
  const id = "heFall";
  if (document.getElementById(id)) return id;
  // Inline size: the page-wide `svg { inset:0; width:100%; height:100% }` rule
  // would otherwise stretch this holder over the whole window and eat every click.
  const holder = svgEl("svg", { width: 0, height: 0,
    style: "position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" });
  const defs = svgEl("defs", {}), g = svgEl("radialGradient", { id });
  for (let k = 0; k <= 10; k++) {
    const f = k / 10;
    g.appendChild(svgEl("stop", { offset: f, "stop-color": col, "stop-opacity": (0.6 * Math.exp(-4.5 * f * f)).toFixed(3) }));
  }
  defs.appendChild(g); holder.appendChild(defs); document.body.appendChild(holder);
  return id;
}

// Consistency mode: circle = the utility's real in-game size; number = rounds seen.
function drawUtil(p) {
  const col = COLORS[p.type] || "#fff";
  const g = svgEl("g", { class: "util" + (p.group ? " grp" : "") });
  // A group draws every member at real size; they all hover and pin as one.
  let r = Math.max(3, p.r * sx);
  for (const m of p.members || [p]) {
    const mr = Math.max(3, m.r * sx);
    const c = document.createElementNS("http://www.w3.org/2000/svg","circle");
    c.setAttribute("cx", m.x * sx);
    c.setAttribute("cy", m.y * sy);
    c.setAttribute("r", mr);
    c.setAttribute("fill", p.type === "he" ? `url(#${heFalloffGrad(col)})` : col);
    c.setAttribute("fill-opacity", p.group ? "0.25" : "0.35");
    c.setAttribute("stroke", col);
    c.setAttribute("stroke-width", "1.5");
    // HE: shaded by how much damage it does there (Gaussian falloff); the outer edge barely hurts.
    if (p.type === "he") { c.setAttribute("fill-opacity", p.group ? "0.7" : "1"); c.setAttribute("stroke-opacity", "0.35");
      c.setAttribute("stroke-dasharray", "2 4"); }
    c.setAttribute("class", p.type === "he" ? "main he" : "main");
    attach(c, p, showTip, g);
    g.appendChild(c);
    if (p.group) r = Math.max(r, Math.hypot(m.x - p.x, m.y - p.y) * sx + mr);  // ring around them all
  }
  hoverDecor(g, p, p.x * sx, p.y * sy, r, col, `${p.title} · ${p.support} rounds`);
  const t = document.createElementNS("http://www.w3.org/2000/svg","text");
  t.setAttribute("class", "sup");
  t.setAttribute("x", p.x * sx);
  t.setAttribute("y", p.y * sy);
  t.setAttribute("font-size", Math.max(10, Math.min(16, r * 0.7)));
  t.textContent = p.support;
  g.appendChild(t);
  plot.appendChild(g);
}

function render() {
  const strat = selectedStrat();
  // Mode/side/min-support only apply to the consistencies view.
  document.getElementById("modeRow").style.opacity = strat ? 0.4 : 1;
  document.getElementById("legend").innerHTML = strat ? "" :
    "Circles are drawn at real size: " +
    Object.entries(DATA.radii||{}).filter(([t])=>t!=="decoy")
      .map(([t,u])=>`${t} ${u}u`).join(", ") +
    " radius (flash = burst point only). Number = rounds it was thrown.";
  if (strat) { renderStrat(strat); drawPlayerMarks(); return; }

  const pts = current();
  plot.innerHTML = "";
  hovered = null; clearTimeout(unhoverTimer);  // the old nodes are gone
  plot.classList.remove("isolating", "round-focus");
  mapbox.classList.remove("spot");
  const stacks = currentStacks();
  for (const e of stacks) drawStackZone(e);  // behind the utility
  pts.sort((a,b)=> (b.r-a.r) || (a.support-b.support)); // big areas behind small ones
  for (const p of pts) drawUtil(p);
  drawRefs();
  restorePinned(pts);
  document.getElementById("count").textContent =
    `(${pts.length}${stacks.length ? ` + ${stacks.length} CT stack${stacks.length > 1 ? "s" : ""}` : ""})`;
  pts.sort((a,b)=>b.support-a.support);
  renderList(pts, stacks);
  drawPlayerMarks();
}

function renderStrat(s) {
  plot.innerHTML = "";
  hovered = null; clearTimeout(unhoverTimer);  // the old nodes are gone
  plot.classList.remove("isolating", "round-focus");
  mapbox.classList.remove("spot");
  const pts = (s.points || []).filter(p => typeState[p.type]);
  pts.sort((a,b)=>b.count-a.count);
  if (s.kind === "stack" && s.zone) {
    const g = svgEl("g", { class: "stk stk-bg" });
    g.appendChild(svgEl("circle", { cx: s.zone.x*sx, cy: s.zone.y*sy, r: s.zone.r*sx, class: "zone" }));
    plot.appendChild(g);
  }
  if (s.kind === "retake") drawRetake(s);
  for (const p of pts) drawDot(p, p.count, showStratTip);
  drawPlayers(s);
  drawRefs();
  restorePinned(pts);
  document.getElementById("count").textContent = `(${pts.length})`;
  renderStratList(s, pts);
}

// ---- CT setups: where each CT stood when the T side executed ---------------
const PLAYER_COLORS = ["#22d3ee","#f472b6","#a3e635","#fbbf24","#818cf8","#fb7185","#34d399","#c084fc","#f97316","#60a5fa"];
function playerColor(s, name) {
  const i = (s.players || []).indexOf(name);
  return PLAYER_COLORS[(i < 0 ? 0 : i) % PLAYER_COLORS.length];
}

function focusRound(key) {
  if (key == null) { plot.classList.remove("round-focus"); }
  else plot.classList.add("round-focus");
  for (const el of plot.querySelectorAll(".plr")) el.classList.toggle("on", el.dataset.key === key);
}

function wl(won) { return won == null ? "" : won ? "<span class='w'>won</span>" : "<span class='l'>lost</span>"; }
function execTxt(m) {
  if (!m.exec) return "no exec found";
  return (m.exec_kind === "plant" ? "at the plant " : "T exec ") + m.exec;
}

function drawPlayers(s) {
  for (const m of s.ct || []) {
    const g = svgEl("g", { class: "plr", "data-key": m.key });
    const col = playerColor(s, m.name), X = m.x*sx, Y = m.y*sy;
    let c;
    if (m.dead) {
      // Dead before the exec: an X in the player's colour where they died.
      c = svgEl("g", {});
      c.appendChild(svgEl("circle", { cx: X, cy: Y, r: 8, fill: "#000", "fill-opacity": 0.01 }));  // hover target
      for (const [a, b, d, e] of [[-5,-5,5,5],[-5,5,5,-5]]) {
        c.appendChild(svgEl("line", { x1: X+a, y1: Y+b, x2: X+d, y2: Y+e, stroke: "#000", "stroke-width": 5 }));
        c.appendChild(svgEl("line", { x1: X+a, y1: Y+b, x2: X+d, y2: Y+e, stroke: col, "stroke-width": 2.5 }));
      }
    } else if (m.retake) {
      // Retake: where each CT was when it started; hollow = didn't go for the bomb.
      c = svgEl("circle", { cx: X, cy: Y, r: 6, fill: m.joined ? col : "#000", "fill-opacity": m.joined ? 1 : 0.5,
        stroke: m.joined ? "#000" : col, "stroke-width": m.joined ? 2 : 2.5 });
    } else if (m.stack) {
      // Stacker: player colour, ringed by what they held (AWP / default / off-meta / pistol).
      c = svgEl("circle", { cx: X, cy: Y, r: 6, fill: col, stroke: WCOL[m.cls] || "#000", "stroke-width": 2.5 });
    } else {
      c = svgEl("circle", { cx: X, cy: Y, r: 6, fill: col, stroke: "#000", "stroke-width": 2 });
    }
    c.addEventListener("mouseenter", () => focusRound(m.key));
    if (m.retake) c.addEventListener("mousemove", e => placeTip(e,
      `<b style="color:${col}">${esc(m.name)}</b> · ${esc(m.place || "unknown spot")}<br>` +
      (m.joined ? `went for the bomb${m.entry ? " from " + esc(m.entry) : ""}` : `<span class="muted">didn't go for the bomb</span>`) +
      `<br>R${m.round}${m.vs ? " vs " + esc(m.vs) : ""} · retake from ${m.start} · ${esc(m.odds)} · ${esc(m.outcome)} ${wl(m.won)}` +
      `<br><span class="muted">dot = where they were when the retake started · line = their route from the plant · ` +
      `✕ = where they died · faded = other rounds</span>`));
    else if (m.stack) c.addEventListener("mousemove", e => placeTip(e,
      `<b style="color:${col}">${esc(m.name)}</b> · ${esc(m.place || "unknown spot")}<br>` +
      `${esc(m.weapon || "no gun")} · ${buyBadge(m.buy)} round<br>` +
      `R${m.round}${m.vs ? " vs " + esc(m.vs) : ""} · stacked ${m.span} ${wl(m.won)}` +
      `<br><span class="muted">dot = where they stood during the stack (median) · ring = weapon · faded = other rounds</span>`));
    else c.addEventListener("mousemove", e => placeTip(e,
      `<b style="color:${col}">${esc(m.name)}</b> · ${esc(m.place || "unknown spot")}<br>` +
      (m.dead ? `<span class="l">died here at ${m.died || "?"}, before the exec</span>` +
        (m.killer ? ` (killed by ${esc(m.killer)})` : "") + "<br>" : "") +
      `R${m.round}${m.vs ? " vs " + esc(m.vs) : ""} · ${execTxt(m)} ${wl(m.won)}` +
      `<br><span class="muted">dot = position at the exec · ✕ = died before it · faded = other rounds</span>`));
    c.addEventListener("mouseleave", () => { tip.style.display = "none"; focusRound(null); });
    g.appendChild(c);
    plot.appendChild(g);
  }
}

// ---- Players panel: where each player plays and what they buy ---------------
const WCOL = { awp:"#4ade80", default:"#ffffff", offmeta:"#f97316", pistol:"#8b93a1", pistolround:"#8b93a1" };
let shownPlayer = null, keptPlayer = null;
const AWPER_MIN = 0.3;     // AWP in at least this share of buys = an AWPer
const ALT_SPOT_MIN = 0.2;  // show a second spot badge when they play it this often
const SCOPE_SVG = `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6">` +
  `<circle cx="8" cy="8" r="5.5"/><path d="M8 0.5v4M8 11.5v4M0.5 8h4M11.5 8h4"/>` +
  `<circle cx="8" cy="8" r="0.9" fill="currentColor" stroke="none"/></svg>`;
function pside() { return document.querySelector('input[name=pside]:checked').value; }
function pct(x) { return Math.round(x * 100) + "%"; }
function spotsTxt(sp) { return sp.map(([p, s]) => `${esc(p)} ${pct(s)}`).join(", "); }

function drawPlayerMarks() {
  const old = document.getElementById("pmarks"); if (old) old.remove();
  const name = shownPlayer || keptPlayer;
  const prof = (DATA.players || []).find(p => p.name === name);
  const side = prof && prof.sides[pside()];
  if (!side) return;
  const g = svgEl("g", { id: "pmarks" });
  for (const m of side.markers) {
    const hollow = m.cls === "pistolround";
    const c = svgEl("circle", { cx: m.x*sx, cy: m.y*sy, r: 5, fill: hollow ? "none" : WCOL[m.cls],
      stroke: hollow ? WCOL[m.cls] : "#000", "stroke-width": hollow ? 2 : 1.5 });
    c.addEventListener("mousemove", e => placeTip(e,
      `<b>${esc(name)}</b> · ${esc(m.place)}<br>${esc(m.weapon || "no gun")}` +
      `${m.cls === "pistolround" ? " (pistol round)" : ""} · R${m.round} · ${esc(m.demo)}`));
    c.addEventListener("mouseleave", () => { tip.style.display = "none"; });
    g.appendChild(c);
  }
  plot.appendChild(g);
}

function renderPlayers() {
  const el = document.getElementById("players");
  el.innerHTML = "";
  const side = pside();
  const list = (DATA.players || []).filter(p => p.sides[side]);
  if (!list.length) { el.innerHTML = `<div class="muted">No ${side} rounds for this team.</div>`; return; }
  for (const p of list) {
    const s = p.sides[side];
    const d = document.createElement("div");
    d.className = "player" + (keptPlayer === p.name ? " on" : "");
    // Badges by the name: main spot, a second spot if they often play it,
    // and a scope icon for AWPers.
    const [main, alt] = s.spots;
    let html = `<b class="nm">${esc(p.name)}</b>`;
    if (main) html += `<span class="badge spot" title="where ${esc(p.name)} is 20s into the round">` +
      `${esc(main[0])} ${pct(main[1])}</span>`;
    if (alt && alt[1] >= ALT_SPOT_MIN) html += `<span class="badge spot alt">${esc(alt[0])} ${pct(alt[1])}</span>`;
    if (s.awp >= AWPER_MIN) html += `<span class="badge awp" title="buys an AWP in ${pct(s.awp)} of rounds` +
      (s.awp_spots.length ? `, plays it at ${s.awp_spots.map(([pl, x]) => pl + " " + pct(x)).join(", ")}` : "") +
      `">${SCOPE_SVG} AWP ${pct(s.awp)}</span>`;
    html += ` <span class="muted" style="font-size:12px">${s.rounds} rounds</span>`;
    if (s.awp >= AWPER_MIN && s.awp_spots.length)
      html += `<div class="det">AWPs at ${spotsTxt(s.awp_spots)}</div>`;
    if (s.offmeta_guns.length) {
      html += `<div class="det"><span style="color:#f97316">off-meta ${pct(s.offmeta)}</span> of buys:</div>`;
      for (const g of s.offmeta_guns)
        html += `<div class="det">&nbsp;&nbsp;${esc(g.weapon)} ${pct(g.share)} (${g.rounds}×)` +
          (g.spots.length ? ` · at ${spotsTxt(g.spots)}` : "") + `</div>`;
    }
    if (s.eco) html += `<div class="det">pistol only (eco) ${pct(s.eco)} of non-pistol rounds</div>`;
    d.innerHTML = html;
    d.addEventListener("mouseenter", () => { shownPlayer = p.name; drawPlayerMarks(); });
    d.addEventListener("mouseleave", () => { shownPlayer = null; drawPlayerMarks(); });
    d.addEventListener("click", () => {
      keptPlayer = keptPlayer === p.name ? null : p.name;
      renderPlayers(); drawPlayerMarks();
    });
    el.appendChild(d);
  }
}

function esc(s){ return String(s).replace(/[&<>"]/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }

function placeTip(e, html) {
  tip.style.display = "block";
  tip.style.left = (e.clientX + 12) + "px";
  tip.style.top = (e.clientY + 12) + "px";
  tip.innerHTML = html;
}

function showStratTip(e, p) {
  placeTip(e,
    `<b style="color:${COLORS[p.type]}">${esc(p.title)}</b><br>` +
    (p.count_txt || `in ${p.count} of this strat's rounds`) +
    (p.time!=null ? `<br>~${p.time} after freeze time` : "") +
    (p.after ? `<br>${p.after}` : "") +
    (flashSummary(p) ? `<br>${flashSummary(p)}` : "") + throwsTip(p));
}

// ---- CT stacks ---------------------------------------------------------------
// Every stack is shown, whatever the min support: on the overview as a dashed
// zone plus a row at the top of the list, and as its own entry in the dropdown.
const BUYCOL = { pistol:"#eab308", eco:"#8b93a1", half:"#a78bfa", force:"#f97316", full:"#4ade80", unknown:"#6b7280" };
const BUYNAME = { pistol:"pistol round", eco:"eco", half:"half buy", force:"force buy", full:"full buy", unknown:"buy unknown" };
function buyBadge(b, n) {
  b = b || "unknown";
  return `<span class="badge buy" style="border-color:${BUYCOL[b]};color:${BUYCOL[b]}">` +
    `${n != null ? n + "× " : ""}${BUYNAME[b] || esc(b)}</span>`;
}
function buyBadges(rounds) {
  const c = {};
  for (const r of rounds) c[r.buy || "unknown"] = (c[r.buy || "unknown"] || 0) + 1;
  return ["full", "force", "half", "eco", "pistol", "unknown"].filter(b => c[b]).map(b => buyBadge(b, c[b])).join("");
}
// The stacks for the overview, under the current side / round-type filters.
function currentStacks() {
  const { mode, side } = state();
  if (side === "T") return [];
  return (DATA.strats || []).filter(s => s.kind === "stack").map(s => ({
    s, inst: (s.round_info || []).filter(r => mode !== "pistol" || r.pistol),
  })).filter(e => e.inst.length).sort((a, b) => b.inst.length - a.inst.length);
}
function stackLine(r) {
  return `R${r.round}${r.vs ? " vs " + esc(r.vs) : ""} · ${r.from}–${r.to} (${r.dur}s) · ${r.size} CTs · ` +
    `${esc(r.phase)} · ${buyBadge(r.buy)} ${wl(r.won)}`;
}
function stackTip(e) {
  const s = e.s, wins = e.inst.filter(r => r.won).length;
  return `<b style="color:#60a5fa">${esc(s.plan)}</b> <span class="muted">(shown regardless of support)</span><br>` +
    `${e.inst.length} round${e.inst.length > 1 ? "s" : ""} · won ${wins}/${e.inst.length}<br>${buyBadges(e.inst)}` +
    `<div style="margin-top:4px;border-top:1px solid #333;padding-top:4px">` +
    e.inst.slice(0, 8).map(r => "• " + stackLine(r)).join("<br>") +
    (e.inst.length > 8 ? `<br>+${e.inst.length - 8} more` : "") +
    `<br><span class="muted">dots = stackers, ringed by weapon · click to open this stack</span></div>`;
}
function hoverStack(e, on) {
  if (e._g && e._g.isConnected) e._g.classList.toggle("hot", on);
  if (e._li && e._li.isConnected) e._li.classList.toggle("hot", on);
  plot.classList.toggle("isolating", on);
  const old = document.getElementById("stkmarks"); if (old) old.remove();
  if (!on) return;
  // (not moved to the front: moving the hovered node swallows the click)
  const keys = new Set(e.inst.map(r => r.key));
  const g = svgEl("g", { id: "stkmarks", "pointer-events": "none" });
  for (const m of e.s.ct || []) if (keys.has(m.key))
    g.appendChild(svgEl("circle", { cx: m.x*sx, cy: m.y*sy, r: 5, fill: "#60a5fa",
      stroke: WCOL[m.cls] || "#000", "stroke-width": 2.5 }));
  plot.appendChild(g);
}
function openStack(s) { stratSel.value = String(s.id); render(); }
function drawStackZone(e) {
  const z = e.s.zone;
  if (!z) return;
  const X = z.x*sx, Y = z.y*sy, R = z.r*sx;
  const g = svgEl("g", { class: "stk" });
  const c = svgEl("circle", { cx: X, cy: Y, r: R, class: "zone" });
  g.appendChild(c);
  const t = svgEl("text", { x: X, y: Math.max(14, Y - R - 9), class: "sup stklbl", "font-size": 13 });
  t.textContent = `${e.s.area} stack ×${e.inst.length}`;
  g.appendChild(t);
  c.addEventListener("mouseenter", () => hoverStack(e, true));
  c.addEventListener("mousemove", ev => placeTip(ev, stackTip(e)));
  c.addEventListener("mouseleave", () => { tip.style.display = "none"; hoverStack(e, false); });
  c.addEventListener("click", ev => { ev.stopPropagation(); openStack(e.s); });
  e._g = g;
  plot.appendChild(g);
}
function stackRow(e) {
  const s = e.s, wins = e.inst.filter(r => r.won).length;
  const d = document.createElement("div");
  d.className = "item k";
  d.title = "Open this stack";
  d.innerHTML = `<span class="dot" style="background:#60a5fa"></span> <b>${esc(s.plan)}</b> ` +
    `<span class="muted" style="font-size:12px">${STACK_RULE.players}+ CTs, ${STACK_RULE.seconds}s+ · shown regardless of support</span>` +
    `<div class="det">${e.inst.length} round${e.inst.length > 1 ? "s" : ""} · won ${wins}/${e.inst.length} · ${buyBadges(e.inst)}</div>` +
    `<div class="det">` + e.inst.map(r => {
      const can = REPLAY_KEYS.has(r.key);
      return `<span class="rnd${can ? " play" : ""}" data-key="${esc(r.key)}" title="${esc(r.demo)} · ` +
        `${r.from}–${r.to}, ${r.size} CTs, ${esc(BUYNAME[r.buy] || r.buy)}">${can ? "▶ " : ""}R${r.round}` +
        ` <span style="color:${BUYCOL[r.buy] || "#aaa"}">${esc(BUYNAME[r.buy] || r.buy)}</span>` +
        (r.won == null ? "" : r.won ? " <span class='w'>W</span>" : " <span class='l'>L</span>") + `</span>`;
    }).join("") + `</div>`;
  e._li = d;
  d.addEventListener("mouseenter", () => hoverStack(e, true));
  d.addEventListener("mouseleave", () => hoverStack(e, false));
  d.addEventListener("click", () => openStack(s));
  wireChips(d, null);
  return d;
}
function renderStack(s, el) {
  const box = document.createElement("div");
  box.className = "item setup";
  const ph = Object.entries(s.phases || {}).map(([k, v]) => `${v}× ${esc(k)}`).join(", ");
  let html = `<b>Every CT stack in ${esc(s.area)}</b>` +
    `<div class="det">${STACK_RULE.players}+ living CTs in ${esc(s.area)} for ${STACK_RULE.seconds}s or longer, ` +
    `listed even if it happened only once. Each coloured dot is a stacker where they stood during the stack ` +
    `(median), ringed by what they held: <span style="color:#4ade80">AWP</span>, white = default rifle, ` +
    `<span style="color:#f97316">off-meta</span>, <span style="color:#8b93a1">pistol</span>. ` +
    `Hover a round to see just that stack, click it to watch the round.</div>` +
    `<div class="det">CT buy: ${buyBadges(s.round_info || [])}</div>` +
    (ph ? `<div class="det">formed ${ph}</div>` : "");
  for (const sp of s.spots || []) {
    html += `<div class="det"><b style="color:var(--ink)">${esc(sp.spot)}</b> ` +
      `<span class="muted">${sp.rounds}/${sp.of} stacks</span> — ` +
      sp.holders.map(([n, c]) =>
        `<span class="dot" style="background:${playerColor(s, n)}"></span> ${esc(n)}${c > 1 ? " ×" + c : ""}`
      ).join(", ") + `</div>`;
  }
  html += `<div style="margin-top:6px">`;
  for (const r of s.round_info || []) {
    const can = REPLAY_KEYS.has(r.key);
    html += `<span class="rnd stk-rnd${can ? " play" : ""}" data-key="${esc(r.key)}" title="${esc(r.demo)}` +
      `${can ? " · click to watch the round" : ""}">${can ? "▶ " : ""}${stackLine(r)}` +
      `<br><span class="muted">${r.players.map(p => `<span class="dot" style="background:${playerColor(s, p.name)}"></span> ` +
        `${esc(p.name)} <span style="color:${WCOL[p.cls] || "#aaa"}">${esc(p.weapon || "no gun")}</span>`).join(", ")}` +
      (r.equip != null ? ` · $${r.equip} gear/CT, spent ${Math.round(100 * (r.share || 0))}% of their money` : "") +
      (r.t_buy ? ` · T: ${esc(BUYNAME[r.t_buy] || r.t_buy)}` : "") +
      (r.exec ? ` · ${execTxt(r)}${r.exec_site ? " onto " + esc(r.exec_site) : ""}` : "") + `</span></span>`;
  }
  box.innerHTML = html + `</div>`;
  for (const chip of box.querySelectorAll(".rnd")) {
    chip.addEventListener("mouseenter", () => focusRound(chip.dataset.key));
    chip.addEventListener("mouseleave", () => focusRound(null));
    if (REPLAY_KEYS.has(chip.dataset.key)) chip.addEventListener("click", () => openReplay(chip.dataset.key, null));
  }
  el.appendChild(box);
}

// ---- CT retakes ---------------------------------------------------------------
const OUTCOME_NAME = { defused: "defused", exploded: "bomb exploded", "cts died": "all CTs died", unknown: "outcome unknown" };
function drawRetake(s) {
  for (const p of s.paths || []) {
    const g = svgEl("g", { class: "rtp plr" + (p.joined ? "" : " no"), "data-key": p.key });
    const col = playerColor(s, p.name);
    for (const seg of p.segs) {
      const pts = seg.map(([x, y]) => `${x*sx},${y*sy}`).join(" ");
      g.appendChild(svgEl("polyline", { points: pts, stroke: "#000", "stroke-width": 4, "stroke-opacity": 0.45 }));
      g.appendChild(svgEl("polyline", { points: pts, stroke: col, class: "fg" }));
    }
    if (p.died && p.end) {
      const X = p.end[0]*sx, Y = p.end[1]*sy;
      for (const [a, b, c, d] of [[-5,-5,5,5],[-5,5,5,-5]]) {
        g.appendChild(svgEl("line", { x1: X+a, y1: Y+b, x2: X+c, y2: Y+d, stroke: "#000", "stroke-width": 5 }));
        g.appendChild(svgEl("line", { x1: X+a, y1: Y+b, x2: X+c, y2: Y+d, stroke: col, "stroke-width": 2.5 }));
      }
    }
    plot.appendChild(g);
  }
  for (const b of s.bombs || []) {
    const g = svgEl("g", { class: "bomb plr", "data-key": b.key });
    const r = svgEl("rect", { x: b.x*sx - 5, y: b.y*sy - 5, width: 10, height: 10, rx: 2 });
    r.addEventListener("mouseenter", () => focusRound(b.key));
    r.addEventListener("mousemove", e => placeTip(e, `<b style="color:#f87171">bomb</b> · R${b.round}, planted ${b.planted}`));
    r.addEventListener("mouseleave", () => { tip.style.display = "none"; focusRound(null); });
    g.appendChild(r);
    plot.appendChild(g);
  }
}
function retakeLine(r) {
  return `R${r.round}${r.vs ? " vs " + esc(r.vs) : ""} · planted ${r.planted}, retake from ${r.start}` +
    (r.left != null ? ` (${Math.round(r.left)}s on the bomb)` : "") + ` · ${esc(r.odds)} · ` +
    `${esc(OUTCOME_NAME[r.outcome] || r.outcome)} ${wl(r.won)}`;
}
function renderRetake(s, el) {
  const box = document.createElement("div");
  box.className = "item setup";
  const n = s.round_info.length;
  const outs = Object.entries(s.outcomes || {}).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `${v}× ${esc(OUTCOME_NAME[k] || k)}`).join(", ");
  const odds = Object.entries(s.odds || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${esc(k)}${v > 1 ? " ×" + v : ""}`).join(", ");
  let html = `<b>Every CT retake on ${esc(s.site)}</b>` +
    `<div class="det">Rounds where the bomb went down on ${esc(s.site)} with CTs alive, and they went for it: ` +
    `got 250+ units closer to the bomb, reached the site or died to a T near it, and fought for it or tried to defuse. ` +
    `Listed even if it happened once. Dot = where each CT was when the retake started (hollow = didn't go for it), ` +
    `line = their route from the plant, ✕ = where they died, red square = the bomb. ` +
    `Hover a round to see just that retake, click it to watch it.</div>` +
    (n ? `<div class="det">${outs} · odds when it started: ${odds} · went in together ${s.together}/${n}</div>` +
      `<div class="det">CT buy: ${buyBadges(s.round_info)}</div>` : "");
  if ((s.spots || []).length) html += `<div class="det" style="margin-top:4px"><b style="color:var(--ink)">came in from</b></div>`;
  for (const sp of s.spots || []) {
    html += `<div class="det"><b style="color:var(--ink)">${esc(sp.spot)}</b> ` +
      `<span class="muted">${sp.rounds}/${sp.of} retakes</span> — ` +
      sp.holders.map(([nm, c]) =>
        `<span class="dot" style="background:${playerColor(s, nm)}"></span> ${esc(nm)}${c > 1 ? " ×" + c : ""}`
      ).join(", ") + `</div>`;
  }
  html += `<div style="margin-top:6px">`;
  for (const r of s.round_info || []) {
    const can = REPLAY_KEYS.has(r.key);
    const went = r.players.filter(p => p.joined), stayed = r.players.filter(p => !p.joined);
    const defs = r.defuses.map(d => `${esc(d.by)} ${d.done ? "<span class='w'>defused</span>" : "defuse try"} ${d.at}` +
      `${d.kit ? " (kit)" : ""}${d.taps > 1 ? ` ×${d.taps}` : ""}`).join(", ");
    html += `<span class="rnd stk-rnd${can ? " play" : ""}" data-key="${esc(r.key)}" title="${esc(r.demo)}` +
      `${can ? " · click to watch the round" : ""}">${can ? "▶ " : ""}${retakeLine(r)} ${buyBadge(r.buy)}` +
      `<br><span class="muted">` +
      went.map(p => `<span class="dot" style="background:${playerColor(s, p.name)}"></span> ${esc(p.name)}` +
        `${p.entry ? " from " + esc(p.entry) : ""} ${p.commit || ""}${p.died ? ` <span class="l">✕ ${p.died}</span>` : ""}`).join(", ") +
      (stayed.length ? ` · stayed off: ${stayed.map(p => esc(p.name)).join(", ")}` : "") +
      ` · ${r.kills} kill${r.kills === 1 ? "" : "s"}, ${r.deaths} death${r.deaths === 1 ? "" : "s"}` +
      (r.together ? " · went in together" : "") + (defs ? ` · ${defs}` : "") + `</span></span>`;
  }
  if ((s.saves || []).length) {
    html += `<div class="det" style="margin-top:6px"><b style="color:var(--ink)">no retake</b> ` +
      `<span class="muted">(CTs alive at the plant who didn't go for the bomb: they saved, or held ` +
      `a CT stack — a stack is never counted as a retake)</span></div>`;
    for (const r of s.saves) {
      const can = REPLAY_KEYS.has(r.key);
      html += `<span class="rnd${can ? " play" : ""}" data-key="${esc(r.key)}" title="${esc(r.demo)}">${can ? "▶ " : ""}` +
        `R${r.round}${r.vs ? " vs " + esc(r.vs) : ""} · ${r.stack ? `held a ${esc(r.stack)} stack` : "saved"} · ` +
        `${r.alive}v${r.t_alive} at the plant · ${esc(OUTCOME_NAME[r.outcome] || r.outcome)}</span>`;
    }
  }
  box.innerHTML = html + `</div>`;
  for (const chip of box.querySelectorAll(".rnd")) {
    chip.addEventListener("mouseenter", () => focusRound(chip.dataset.key));
    chip.addEventListener("mouseleave", () => focusRound(null));
    if (REPLAY_KEYS.has(chip.dataset.key)) chip.addEventListener("click", () => openReplay(chip.dataset.key, null));
  }
  el.appendChild(box);
}

function renderSetup(s, el) {
  const box = document.createElement("div");
  box.className = "item setup";
  const what = s.kind === "defense"
    ? `Every round where the T side executed onto ${s.exec_site}. The utility listed below (and circled ` +
      `on the map) is CT utility thrown back within 20s of the exec that repeats from exec to exec. `
    : `Rounds with the same spots count as the same setup even when players swap. `;
  let html = `<b>CT positions at the T exec</b>` +
    `<div class="det">each coloured dot is a CT player where they stood when the T side executed ` +
    `(first grenade of the T utility leading into the plant); a coloured ✕ is a CT who had already ` +
    `died there, so it was played men down. ${what}Hover a round to see just that round, click it to watch it.</div>`;
  if (!(s.spots || []).length) html += `<div class="det">No exec found in these rounds.</div>`;
  // With many rounds, spots held only once are noise: fold them into one line.
  const all = s.spots || [];
  const fold = all.length > 8 && (s.round_info || []).length > 3;
  const shown = fold ? all.filter(sp => sp.rounds > 1) : all;
  const once = fold ? all.filter(sp => sp.rounds <= 1) : [];
  for (const sp of shown) {
    html += `<div class="det"><b style="color:var(--ink)">${esc(sp.spot)}</b> ` +
      `<span class="muted">${sp.rounds}/${sp.of} rounds</span> — ` +
      sp.holders.map(([n, c]) =>
        `<span class="dot" style="background:${playerColor(s, n)}"></span> ${esc(n)}${c > 1 ? " ×" + c : ""}`
      ).join(", ") + `</div>`;
  }
  if (once.length) html += `<div class="det muted">once each: ${once.map(sp => esc(sp.spot)).join(", ")}</div>`;
  html += `<div style="margin-top:6px">`;
  for (const r of s.round_info || []) {
    const can = REPLAY_KEYS.has(r.key);
    html += `<span class="rnd${can ? " play" : ""}" data-key="${esc(r.key)}" title="${esc(r.demo)}` +
      `${can ? " · click to watch the round" : ""}">${can ? "▶ " : ""}R${r.round}${r.vs ? " vs " + esc(r.vs) : ""} · ${execTxt(r)}` +
      (r.exec ? ` · ${r.alive} CT alive` : "") +
      (r.dead && r.dead.length ? ` · <span class="l">${r.dead.length} down: ` +
        r.dead.map(d => `${esc(d.name)} ${d.place ? "at " + esc(d.place) + " " : ""}(${d.died || "?"})`).join(", ") +
        `</span>` : "") +
      ` · ${wl(r.won) || "?"}</span>`;
  }
  box.innerHTML = html + `</div>`;
  for (const chip of box.querySelectorAll(".rnd")) {
    chip.addEventListener("mouseenter", () => focusRound(chip.dataset.key));
    chip.addEventListener("mouseleave", () => focusRound(null));
    if (REPLAY_KEYS.has(chip.dataset.key)) chip.addEventListener("click", () => openReplay(chip.dataset.key, null));
  }
  el.appendChild(box);
}

function renderStratList(s, pts) {
  const el = document.getElementById("list");
  const sites = Object.entries(s.sites||{}).map(([k,v])=>`${k==="none"?"no plant":k+" site"} ×${v}`).join(", ") || "no plant";
  el.innerHTML =
    `<div class="item"><b>${esc(s.plan)}</b> — ${s.support} rounds, ${s.demos} demo(s)` +
    `<div class="det">won ${s.wins}/${s.support} (${Math.round(100*s.wins/(s.support||1))}%) · bomb: ${esc(sites)}</div>` +
    (s.side === "CT" ? "" : stratRoundChips(s)) + `</div>`;
  wireChips(el, null);
  if (s.kind === "stack") renderStack(s, el);
  else if (s.kind === "retake") renderRetake(s, el);
  else if (s.side === "CT") renderSetup(s, el);
  if (!pts.length) {
    el.insertAdjacentHTML("beforeend", `<div class="muted">${s.kind === "defense"
      ? "No reaction utility repeats across these execs."
      : s.kind === "stack" ? "No CT utility repeats from stack to stack."
      : s.kind === "retake" ? "No CT utility repeats from retake to retake."
      : s.kind === "take" ? "No take utility: taken by fights."
      : "No signature utility at these type filters."}</div>`);
    return;
  }
  for (const p of pts) {
    const d = document.createElement("div");
    d.innerHTML =
      `<span class="dot" style="background:${COLORS[p.type]}"></span> <b>${esc(p.title)}</b>` +
      `<div class="det">${p.count_txt || `in ${p.count} of the strat's rounds`}` +
      (p.time!=null ? ` · ~${p.time} after freeze time` : "") +
      (p.after ? ` · ${p.after}` : "") + `</div>` +
      (flashSummary(p) ? `<div class="det">${flashSummary(p)}</div>` : "") + roundChips(p);
    wireUtilItem(d, p);
    el.appendChild(d);
  }
  markPinned();
}

// A list row for one utility: hover mirrors the map, click pins, round chips replay.
function wireUtilItem(d, p) {
  d.className = "item u";
  d.style.setProperty("--c", COLORS[p.type] || "#fff");
  d.style.cursor = "pointer";
  d.title = "Show every throw on the map";
  d._p = p;
  p._li = d;
  d.addEventListener("mouseenter", () => hoverUtil(p, true, "list"));
  d.addEventListener("mouseleave", () => hoverUtil(p, false, "list"));
  d.addEventListener("click", () => pin(p));
  wireChips(d, p);
}

// Round chips ("▶ R7 W") for every round a utility was thrown in that has a replay.
function roundChips(p) {
  const seen = new Map();
  for (const t of p.throws || []) if (REPLAY_KEYS.has(t.key) && !seen.has(t.key)) seen.set(t.key, t);
  if (!seen.size) return "";
  return `<div class="det">watch: ` + [...seen.values()].map(t =>
    `<span class="rnd play" data-key="${esc(t.key)}" title="${esc(t.demo)}${t.vs ? " vs " + esc(t.vs) : ""}` +
    ` · thrown by ${esc(t.by || "?")} at ${t.thrown || t.pop || "?"}">▶ R${t.round}` +
    (t.won == null ? "" : t.won ? " <span class='w'>W</span>" : " <span class='l'>L</span>") + `</span>`
  ).join("") + `</div>`;
}
function stratRoundChips(s) {
  const keys = s.rounds || [];
  return `<div class="det">rounds: ` + keys.map(k => {
    const [demo, rn] = [k.slice(0, k.lastIndexOf("#")), k.slice(k.lastIndexOf("#") + 1)];
    const can = REPLAY_KEYS.has(k);
    return `<span class="rnd${can ? " play" : ""}" data-key="${esc(k)}" title="${esc(demo)}">${can ? "▶ " : ""}R${esc(rn)}</span>`;
  }).join("") + `</div>`;
}
function wireChips(el, p) {
  for (const c of el.querySelectorAll(".rnd.play")) {
    if (c._wired) continue;
    c._wired = true;
    c.addEventListener("click", e => { e.stopPropagation(); openReplay(c.dataset.key, hlFor(p, c.dataset.key)); });
  }
  markPlaying();
}
// What to highlight in a replay: this utility's throws in that round.
function hlFor(p, key, only) {
  if (!p) return null;
  const items = (only ? [only] : (p.throws || []).filter(t => t.key === key)).map(t => ({ by: t.by, tsec: t.tsec }));
  return { type: p.type, title: p.title, items };
}
function watchThrow(p, t) { if (REPLAY_KEYS.has(t.key)) openReplay(t.key, hlFor(p, t.key, t)); }

// One line per fact, shared by the list and the tooltip.
function details(p) {
  const lines = [];
  lines.push(p.freq==null ? `thrown in ${p.support} rounds`
    : `thrown in ${p.support} of ${p.denom} ${p.side||""} rounds (${Math.round(p.freq*100)}%) · ${p.demos} demo(s)`);
  if (p.time!=null) lines.push(`~${p.time} after freeze time`);
  if (p.group) lines.push(`${p.members.length} nearby spots grouped: ` +
    p.members.map(m => `${esc(m.place || "unknown spot")} ×${m.support}`).join(", "));
  if (p.throwers && p.throwers.length)
    lines.push("by " + p.throwers.map(([n,c])=>`${esc(n)} ×${c}`).join(", "));
  const s = p.sites || {};
  const bomb = ["A","B","none"].filter(k=>s[k]).map(k=>`${k==="none"?"no plant":k} ×${s[k]}`).join(", ");
  lines.push(`those rounds: won ${p.wins}/${p.support}` + (bomb ? ` · bomb ${bomb}` : ""));
  if (p.pistol) lines.push(p.pistol === 1 ? "1 of them a pistol round" : `${p.pistol} of them pistol rounds`);
  const fs = flashSummary(p);
  if (fs) lines.push(fs);
  return lines;
}

function showTip(e, p) {
  placeTip(e, `<b style="color:${COLORS[p.type]}">${esc(p.title)}</b><br>` + details(p).join("<br>") + throwsTip(p));
}

// Keep a pinned utility across re-renders if it's still visible.
function restorePinned(pts) {
  if (pinned && pts.includes(pinned)) { drawThrows(pinned, null); showPinned(); }
  else if (pinned) unpin();
}

function renderList(pts, stacks) {
  const el = document.getElementById("list");
  el.innerHTML = "";
  stacks = stacks || [];
  if (!pts.length && !stacks.length) { el.innerHTML = '<div class="muted">No consistencies at these filters.</div>'; return; }
  for (const e of stacks) el.appendChild(stackRow(e));
  for (const p of pts) {
    const d = document.createElement("div");
    d.innerHTML =
      `<span class="dot" style="background:${COLORS[p.type]}"></span> <b>${esc(p.title)}</b>` +
      details(p).map(l=>`<div class="det">${l}</div>`).join("") + roundChips(p);
    wireUtilItem(d, p);
    el.appendChild(d);
  }
  markPinned();
}

// ---- 2D round replay ---------------------------------------------------------
// Clicking a round (▶ chips in the lists, pinned throws, CT setup rounds) plays
// the whole round on the same radar: the static map fades out and players,
// utility, kills and the bomb are animated from DATA-independent replay data
// (the <script id="replays"> block, parsed on first use).
const mapbox = document.getElementById("mapbox");
const rpSvg = document.getElementById("replay");
const REPLAY_KEYS = new Set(DATA.replay_keys || []);
const SIDE_COL = { T: "#f5b83d", CT: "#5aa9f5" };
const ROUND_TIME = 115, BOMB_TIME = 40;  // seconds (CS2 defaults)
let REPLAYS = null;
function replays() {
  if (!REPLAYS) {
    try { REPLAYS = JSON.parse(document.getElementById("replays").textContent); } catch (e) { REPLAYS = {}; }
  }
  return REPLAYS;
}
const RP = { key: null, r: null, t: 0, dur: 0, playing: false, speed: 1, raf: 0, last: 0, hl: null,
             els: null, feedSig: null, seeking: false };

function mmss(s) { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }
function rle(runs, i) {  // value of a run-length list [[start, v], ...] at frame i
  let v = runs.length ? runs[0][1] : null;
  for (const [s, x] of runs) { if (s > i) break; v = x; }
  return v;
}
// How long effects stay on screen (seconds of round time).
const SHOT_LIFE = 0.22, HOLE_LIFE = 1.4, POP_LIFE = 1.1, REACH_LIFE = 1.8, MOLLY_SPREAD = 2.5;
// HE vs smoke: the blast clears a hole of radius HE_CLEAR_UNITS that is fully open by HE_OPEN,
// stays open until HE_HOLD, then the smoke rolls back in by HE_REFILL (seconds after the pop).
const HE_CLEAR_UNITS = 170, HE_OPEN = 0.15, HE_HOLD = 1.0, HE_REFILL = 3.2;
// HE damage falls off as a Gaussian with sigma = radius / 3 (same as the game):
// share of full damage at fraction f of the radius.
const heShare = f => Math.exp(-4.5 * f * f);
const DMG_COL = { inferno: "#fb923c", hegrenade: "#facc15", planted_c4: "#ef4444", world: "#cbd5e1" };
const BLIND_COL = { enemy: "#fde047", team: "#f87171", self: "#9ca3af" };
function seeded(n) { let v = (n * 7919 + 104729) % 233280; return () => (v = (v * 9301 + 49297) % 233280) / 233280; }
// A player's radar position (image pixels) at time t, interpolated between frames.
function posAt(p, t) {
  const r = RP.r, f = Math.min(Math.max(t / r.dt, 0), r.n - 1), i = Math.floor(f), j = Math.min(i + 1, r.n - 1), a = f - i;
  const F = p.f, x0 = F[3 * i], y0 = F[3 * i + 1], x1 = F[3 * j], y1 = F[3 * j + 1];
  if (Math.hypot(x1 - x0, y1 - y0) > 40) return a < 0.5 ? [x0, y0] : [x1, y1];  // level change on Nuke: jump
  return [x0 + (x1 - x0) * a, y0 + (y1 - y0) * a];
}
// Health at time t: the sampled frames, corrected by every hit since the last frame.
function hpAt(P, t) {
  const r = RP.r, i = Math.min(Math.max(Math.floor(t / r.dt), 0), r.n - 1), ft = i * r.dt;
  let hp = rle(P.p.hp, i);
  for (const d of P.dmg) { if (d.t > t) break; if (d.t > ft) hp = d.hp; }
  return hp;
}
// Where a segment a-b crosses a circle (centre c, radius R): the chord inside it, or null.
function chord(a, b, c, R) {
  const dx = b[0] - a[0], dy = b[1] - a[1], fx = a[0] - c[0], fy = a[1] - c[1];
  const A = dx * dx + dy * dy, B = 2 * (fx * dx + fy * dy), C = fx * fx + fy * fy - R * R;
  const disc = B * B - 4 * A * C;
  if (A === 0 || disc <= 0) return null;
  const q = Math.sqrt(disc), t0 = Math.max(0, (-B - q) / (2 * A)), t1 = Math.min(1, (-B + q) / (2 * A));
  if (t1 <= t0) return null;
  return [a[0] + dx * t0, a[1] + dy * t0, a[0] + dx * t1, a[1] + dy * t1];
}

// Smoke fill: a smoke floods the open floor around where it popped and stops at walls, like the
// game. Floor = any radar pixel brighter than WALK_MIN (walls, void and grid lines are near black).
// The fill takes SMOKE_FILL x the round cloud's area, so in a tight corridor it runs further
// along it, but never past SMOKE_REACH radii from the pop (walk distance).
// SMOKE_LUMP is how bumpy the cloud's edge is (fraction of radius).
const WALK_MIN = 34, SMOKE_SEED = 3, SMOKE_BLOOM = 1.2, SMOKE_STAGES = 8;
const SMOKE_FILL = 1.5, SMOKE_REACH = 3.0, SMOKE_LUMP = 0.07;
// Fires: same floor fill, different look per grenade (CT incendiary vs T molotov).
const FIRE = { inc: { fill: 0.67, reach: 1.6, lump: 0.03, low: 0, spread: 1.2 }, mol: { fill: 1.0, reach: 2.2, lump: 0.12, low: 1.0, spread: 1.8 } };
let WALK;  // Uint8Array, one per image pixel, 1 = floor; null if the map image can't be read
function walkMask() {
  if (WALK !== undefined) return WALK;
  const img = mapbox.querySelector('img[alt="map"]');
  if (!img || !img.complete || !img.naturalWidth) return null;  // not loaded yet: try next time
  try {
    const W = Math.round(DATA.img_w), H = Math.round(DATA.img_h), cv = document.createElement("canvas");
    cv.width = W; cv.height = H;
    const cx = cv.getContext("2d", { willReadFrequently: true });
    cx.drawImage(img, 0, 0, W, H);
    const d = cx.getImageData(0, 0, W, H).data, m = new Uint8Array(W * H);
    for (let i = 0, j = 0; i < m.length; i++, j += 4) m[i] = Math.max(d[j], d[j + 1], d[j + 2]) > WALK_MIN ? 1 : 0;
    WALK = m;
  } catch (e) { WALK = null; }
  return WALK;
}
// Floor pixels a smoke at (cx, cy) with radius r fills (image pixels), nearest first: Dijkstra,
// 16-way (near-Euclidean), no cutting wall corners. null when the map can't be read or the pop
// isn't near floor.
function smokeFill(cx, cy, r, o) {
  o = Object.assign({ fill: SMOKE_FILL, reach: SMOKE_REACH, lump: SMOKE_LUMP, low: 0 }, o || {});
  const m = walkMask();
  if (!m) return null;
  const W = Math.round(DATA.img_w), H = Math.round(DATA.img_h);
  const floor = (x, y) => x >= 0 && y >= 0 && x < W && y < H && m[y * W + x] === 1;
  let x0 = Math.round(cx), y0 = Math.round(cy);
  if (!floor(x0, y0)) {  // popped on a wall line: start from the nearest floor pixel
    let best = null;
    for (let dy = -6; dy <= 6; dy++) for (let dx = -6; dx <= 6; dx++)
      if (floor(x0 + dx, y0 + dy) && (!best || dx * dx + dy * dy < best[2])) best = [x0 + dx, y0 + dy, dx * dx + dy * dy];
    if (!best) return null;
    [x0, y0] = best;
  }
  // Real smokes are round, billowy clouds: rank pixels by walk distance divided by a gentle
  // bumpy factor around the pop, so on open floor the cloud is a lumpy circle.
  const rr = seeded(Math.round(x0 * 1013 + y0 * 7)), p1 = rr() * 6.283, p2 = rr() * 6.283, p3 = rr() * 6.283;
  const lobe = (x, y) => { const a = Math.atan2(y - y0, x - x0); return 1 + o.lump * (0.6 * Math.sin(5 * a + p1) + 0.4 * Math.sin(8 * a + p2) + o.low * Math.sin(3 * a + p3)); };
  const want = o.fill * Math.PI * r * r, maxD = r * o.reach;
  const S = Math.ceil(maxD) + 2, ww = 2 * S + 1, ox = x0 - S, oy = y0 - S;
  const dist = new Float32Array(ww * ww).fill(Infinity), done = new Uint8Array(ww * ww);
  const hd = [], hk = [];  // binary min-heap on distance
  const push = (d, k) => {
    let i = hd.length; hd.push(d); hk.push(k);
    while (i > 0) { const p = (i - 1) >> 1; if (hd[p] <= d) break; hd[i] = hd[p]; hk[i] = hk[p]; i = p; }
    hd[i] = d; hk[i] = k;
  };
  const pop = () => {
    const d = hd[0], k = hk[0], ld = hd.pop(), lk = hk.pop(), n = hd.length;
    if (n) {
      let i = 0;
      for (;;) {
        let c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && hd[c + 1] < hd[c]) c++;
        if (hd[c] >= ld) break;
        hd[i] = hd[c]; hk[i] = hk[c]; i = c;
      }
      hd[i] = ld; hk[i] = lk;
    }
    return [d, k];
  };
  const R2 = Math.SQRT2, R5 = Math.sqrt(5);
  const DIRS = [[1, 0, 1], [-1, 0, 1], [0, 1, 1], [0, -1, 1], [1, 1, R2], [1, -1, R2], [-1, 1, R2], [-1, -1, R2],
    [2, 1, R5], [2, -1, R5], [-2, 1, R5], [-2, -1, R5], [1, 2, R5], [1, -2, R5], [-1, 2, R5], [-1, -2, R5]];
  const cells = [], dists = [];
  let D = 0;
  // Seed every floor pixel within SMOKE_SEED of the pop, so a smoke that lands on a radar line
  // (a ledge or thin wall) spreads to both sides of it.
  for (let dy = -SMOKE_SEED; dy <= SMOKE_SEED; dy++) for (let dx = -SMOKE_SEED; dx <= SMOKE_SEED; dx++) {
    const d = Math.hypot(dx, dy), k = (S + dy) * ww + S + dx;
    if (d <= SMOKE_SEED && floor(x0 + dx, y0 + dy)) { dist[k] = d; push(d / lobe(x0 + dx, y0 + dy), k); }
  }
  while (hd.length && cells.length < want) {
    const [p, k] = pop();
    if (done[k]) continue;
    done[k] = 1; cells.push(k); dists.push(p); D = p;
    const d = dist[k];
    const lx = k % ww, ly = (k - lx) / ww, gx = ox + lx, gy = oy + ly;
    for (const [dx, dy, c] of DIRS) {
      const nx = lx + dx, ny = ly + dy;
      if (nx < 0 || ny < 0 || nx >= ww || ny >= ww || !floor(gx + dx, gy + dy)) continue;
      if (Math.abs(dx) === 1 && Math.abs(dy) === 1 && (!floor(gx + dx, gy) || !floor(gx, gy + dy))) continue;
      const hx = Math.sign(dx), hy = Math.sign(dy);
      if (Math.abs(dx) === 2 && (!floor(gx + hx, gy) || !floor(gx + hx, gy + dy))) continue;
      if (Math.abs(dy) === 2 && (!floor(gx, gy + hy) || !floor(gx + dx, gy + hy))) continue;
      const nk = ny * ww + nx, nd = d + c;
      if (nd > maxD || nd >= dist[nk]) continue;
      dist[nk] = nd; push(nd / lobe(gx + dx, gy + dy), nk);
    }
  }
  return { cells, dists, done, ww, ox, oy, D };
}
// The fill as two images in image pixels: a soft white shape (for the smoke mask) and its edge
// in `col` (the outline). Returns { x, y, w, h, fill, edge } with data URLs.
function smokeImages(F, col) {
  const { cells, dists, done, ww, ox, oy, D } = F, PAD = 3;
  let x0 = ww, y0 = ww, x1 = 0, y1 = 0;
  for (const k of cells) { const x = k % ww, y = (k - x) / ww; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  const w = x1 - x0 + 1 + 2 * PAD, h = y1 - y0 + 1 + 2 * PAD;
  const mk = () => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; };
  const shape = mk(), edge = mk(), sc = shape.getContext("2d"), ec = edge.getContext("2d");
  const sd = sc.createImageData(w, h), ed = ec.createImageData(w, h);
  const rgb = [parseInt(col.slice(1, 3), 16), parseInt(col.slice(3, 5), 16), parseInt(col.slice(5, 7), 16)];
  const isIn = (x, y) => x >= 0 && y >= 0 && x < ww && y < ww && done[y * ww + x] === 1;
  for (let i = 0; i < cells.length; i++) {
    const k = cells[i], x = k % ww, y = (k - x) / ww, j = ((y - y0 + PAD) * w + (x - x0 + PAD)) * 4;
    sd.data[j] = sd.data[j + 1] = sd.data[j + 2] = sd.data[j + 3] = 255;
    if (!isIn(x + 1, y) || !isIn(x - 1, y) || !isIn(x, y + 1) || !isIn(x, y - 1)) {
      ed.data[j] = rgb[0]; ed.data[j + 1] = rgb[1]; ed.data[j + 2] = rgb[2]; ed.data[j + 3] = 255;
    }
  }
  sc.putImageData(sd, 0, 0); ec.putImageData(ed, 0, 0);
  // Stage images: the soft white shape of only the cells within each fraction of the walk
  // distance. Cells are in distance order, so each stage is a prefix of `cells`. The last
  // stage is the full fill.
  const soft = mk(), fc = soft.getContext("2d");
  fc.filter = "blur(1.2px)";  // soft edge where supported; hard edge elsewhere
  const stages = [];
  for (let s = 0; s < SMOKE_STAGES; s++) {
    const threshold = D * (s + 1) / SMOKE_STAGES;
    let count = cells.length;
    for (let i = 0; i < cells.length; i++) if (dists[i] > threshold) { count = i; break; }
    const sd2 = sc.createImageData(w, h);
    for (let i = 0; i < count; i++) {
      const k = cells[i], x = k % ww, y = (k - x) / ww, j = ((y - y0 + PAD) * w + (x - x0 + PAD)) * 4;
      sd2.data[j] = sd2.data[j + 1] = sd2.data[j + 2] = sd2.data[j + 3] = 255;
    }
    sc.putImageData(sd2, 0, 0);
    fc.clearRect(0, 0, w, h);
    fc.drawImage(shape, 0, 0);
    stages.push(soft.toDataURL());
  }
  return { x: ox + x0 - PAD, y: oy + y0 - PAD, w, h, fill: stages[SMOKE_STAGES - 1], edge: edge.toDataURL(), stages };
}

function openReplay(key, hl) {
  const r = replays()[key];
  if (!r) return;
  tip.style.display = "none";
  if (hovered) hoverUtil(hovered, false, "list", true);
  RP.key = key; RP.r = r; RP.hl = hl; RP.t = 0; RP.feedSig = null;  // null: always redraw the feed
  RP.dur = (r.n - 1) * r.dt;
  buildReplay(r);
  mapbox.classList.add("replaying");
  markPlaying();
  rpDraw(0);
  play();
}

function closeReplay() {
  pause();
  RP.key = null;
  mapbox.classList.remove("replaying");
  markPlaying();
  setTimeout(() => { if (!RP.key) { rpSvg.innerHTML = ""; RP.els = null; } }, 400);
}

function markPlaying() {
  for (const el of document.querySelectorAll(".rnd[data-key], #pinned .throw[data-key]"))
    el.classList.toggle("playing", el.dataset.key === RP.key);
}

// Draw the held item + remaining utility above a player as small SVG icon images.
// Rebuilt only when the content changes (signature: active stem + pocket items).
function setHoldLabel(P, i, alive) {
  const r = RP.r;
  const heldName = r.weapons[rle(P.p.w, i)] || "";
  const run = P.p.hold ? rle(P.p.hold, i) : null;
  const items = (run && Array.isArray(run.items)) ? run.items : [];
  const heldStem = DATA.icon_names[heldName.toLowerCase()] || null;
  const sig = `${heldStem}|${JSON.stringify(items)}`;
  if (!alive) { P.holdG.style.display = "none"; P._holdSig = null; return; }
  const parts = [];
  if (heldStem && DATA.icons[heldStem]) parts.push({ stem: heldStem, count: null });
  for (const [stem, c] of items) if (DATA.icons[stem]) parts.push({ stem, count: c > 1 ? "\u00d7" + c : null });
  if (!parts.length) { P.holdG.style.display = "none"; P._holdSig = sig; return; }
  const H = 11, GAP = 4;
  let totalW = -GAP;
  for (const part of parts) {
    const ic = DATA.icons[part.stem];
    const w = H * (ic.a || 1);
    totalW += w + GAP + (part.count ? 4 + part.count.length * 5.6 : 0);
  }
  if (sig === P._holdSig) return;
  P.holdG.innerHTML = "";
  let x = -totalW / 2;
  const yTop = -37, midY = yTop + H / 2;
  for (const part of parts) {
    const ic = DATA.icons[part.stem];
    const w = H * (ic.a || 1);
    P.holdG.appendChild(svgEl("image", { x: x.toFixed(1), y: yTop, width: w.toFixed(1), height: H, href: ic.uri }));
    if (part.count) {
      const t = svgEl("text", { x: (x + w + 3).toFixed(1), y: midY, class: "sup", "font-size": 9 });
      t.setAttribute("dominant-baseline", "central");
      t.textContent = part.count;
      P.holdG.appendChild(t);
    }
    x += w + GAP + (part.count ? 4 + part.count.length * 5.6 : 0);
  }
  P.holdG.style.display = "inline";
  P._holdSig = sig;
}

function isHl(u) {
  const hl = RP.hl;
  return !!hl && u.type === hl.type && hl.items.some(h => h.by === u.by && h.tsec != null && u.t0 != null &&
    Math.abs(h.tsec - u.t0) < 1.5);
}

function buildReplay(r) {
  rpSvg.innerHTML = "";
  const defs = svgEl("defs", {});
  rpSvg.appendChild(defs);
  // Radial gradients: the HE blast (damage share, Gaussian) and the hole it punches in a smoke mask.
  const grad = (id, stops) => {
    const g = svgEl("radialGradient", { id });
    for (const [off, color, op] of stops) g.appendChild(svgEl("stop", { offset: off, "stop-color": color, "stop-opacity": op }));
    defs.appendChild(g);
  };
  const heCol = f => f < 0.12 ? "#fffbeb" : f < 0.3 ? "#fde047" : f < 0.5 ? "#f59e0b" : f < 0.7 ? "#ea580c" : "#991b1b";
  grad("rpHeBlast", [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.85, 1].map(f => [f, heCol(f), (0.85 * heShare(f)).toFixed(3)]));
  grad("rpHeHole", [[0, "#000", 1], [0.55, "#000", 0.95], [0.8, "#000", 0.5], [1, "#000", 0]]);
  grad("rpSmkPuffCT", [[0, "#e9eff5", 1], [0.55, "#c3cfdb", 0.95], [1, "#9fb0c2", 0]]);
  grad("rpSmkPuffT", [[0, "#efe7d8", 1], [0.55, "#d6c9b0", 0.95], [1, "#b8a789", 0]]);
  grad("rpFireMol", [[0, "#fef9c3", 1], [0.35, "#fde047", 0.95], [0.7, "#f97316", 0.8], [1, "#b91c1c", 0]]);
  grad("rpFireInc", [[0, "#fff7ed", 1], [0.35, "#fdba74", 0.95], [0.7, "#f97316", 0.75], [1, "#2563eb", 0]]);
  grad("rpFireSmkMol", [[0, "#1c1917", 0.55], [1, "#1c1917", 0]]);
  grad("rpFireSmkInc", [[0, "#e5e7eb", 0.3], [1, "#e5e7eb", 0]]);
  const L = { util: svgEl("g", {}), bomb: svgEl("g", {}), shots: svgEl("g", {}), trails: svgEl("g", {}),
              players: svgEl("g", {}), fx: svgEl("g", {}), top: svgEl("g", {}) };
  for (const k in L) rpSvg.appendChild(L[k]);
  const els = { players: [], util: [], bomb: null, shots: [], pops: [] };
  const byName = {};
  for (const p of r.players) byName[p.name] = p;
  const shots = r.shots || [], damage = r.damage || [];
  // Where a shot ended: on the player it hit, else SHOT_RANGE along the aim.
  const shotEnd = s => (s.hit && byName[s.hit]) ? posAt(byName[s.hit], s.t) : s.b;

  // Who each flash blinded, and for how long: name -> [[from, until]]
  const blinds = {};
  for (const u of r.util) for (const [name, dur] of (u.bl || [])) if (u.t1 != null)
    (blinds[name] = blinds[name] || []).push([u.t1, u.t1 + dur]);

  r.util.forEach((u, idx) => {
    const col = COLORS[u.type] || "#fff";
    const U = { u, hl: isHl(u), pts: (u.path || []).flat(1), links: [] };
    if (!U.pts.length) U.pts = [u.land];
    const X = u.land[0] * sx, Y = u.land[1] * sy, R = Math.max(4, (u.r || 10) * sx);
    U.X = X; U.Y = Y; U.R = R;
    const rnd = seeded(idx + 1);
    const ring = (rr, attrs) => svgEl("circle", Object.assign({ cx: X, cy: Y, r: rr, fill: "none" }, attrs));
    if (u.type === "smoke" || u.type === "molotov") {
      U.area = svgEl("g", { display: "none" });
      if (u.type === "smoke") {
        // The cloud fills the floor around the pop up to the walls (smokeFill), drawn as puffs
        // inside that shape; bullets cut holes through it (mask). Falls back to a round cloud.
        const ctSmoke = (u.own || u.side) === "CT";
        const id = `rpSmk${idx}`;
        const F = smokeFill(u.land[0], u.land[1], u.r || 10);
        const im = F && smokeImages(F, U.hl ? "#ffffff" : col);
        const mask = svgEl("mask", { id, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: 1000, height: 1000 });
        const imBox = im && { x: im.x * sx, y: im.y * sy, width: im.w * sx, height: im.h * sy, preserveAspectRatio: "none" };
        const maskImg = im ? svgEl("image", Object.assign({ href: im.stages[0] }, imBox))
                           : svgEl("rect", { x: 0, y: 0, width: 1000, height: 1000, fill: "#fff" });
        mask.appendChild(maskImg);
        if (im) { U.maskImg = maskImg; U.stages = im.stages; U.stage = 0; }
        const holeG = svgEl("g", {});
        mask.appendChild(holeG);
        defs.appendChild(mask);
        U.area.setAttribute("mask", `url(#${id})`);
        // Furthest the cloud reaches (viewBox units): bounds bullet holes, HE hits and the bloom.
        U.fillR = im ? Math.max(R, (F.D * (1 + SMOKE_LUMP) + 3) * Math.max(sx, sy)) : R;
        if (im) {
          // Fade to grey over the smoke's life: saturate is driven in the frame update.
          const sat = svgEl("filter", { id: `rpSmkSat${idx}`, filterUnits: "userSpaceOnUse", x: 0, y: 0, width: 1000, height: 1000 });
          U.sat = svgEl("feColorMatrix", { type: "saturate", values: "1" });
          sat.appendChild(U.sat);
          defs.appendChild(sat);
          U.satV = 1;
          U.area.setAttribute("filter", `url(#rpSmkSat${idx})`);
          // Bloom: the mask image is swapped to a stage of the fill as the cloud grows along the floor.
          U.area.appendChild(svgEl("rect", Object.assign({ fill: ctSmoke ? "#b4c1cf" : "#c8bba0" }, imBox)));
          U.edge = svgEl("image", Object.assign({ href: im.edge, opacity: U.hl ? 1 : 0.85, display: "none" }, imBox));
        }
        U.puffs = im ? [] : [[0, 0, 0.9, "#c3cbd4"]];
        const nPuff = im ? Math.min(40, Math.max(10, Math.round(F.cells.length / (Math.PI * (u.r || 10) ** 2) * 14))) : 7;
        for (let k = 0; k < nPuff; k++) {
          let dx, dy;
          if (im) {  // texture: puffs on random floor pixels of the fill
            const c = F.cells[Math.floor(rnd() * F.cells.length)], lx = c % F.ww, ly = (c - lx) / F.ww;
            dx = (F.ox + lx) * sx - X; dy = (F.oy + ly) * sy - Y;
          } else {
            const ang = (k / 7 + rnd() * 0.08) * 2 * Math.PI, d = R * (0.3 + 0.15 * rnd());
            dx = Math.cos(ang) * d; dy = Math.sin(ang) * d;
          }
          U.puffs.push([dx, dy, (im ? 0.30 : 0.42) + (im ? 0.14 : 0.1) * rnd(), im ? (ctSmoke ? "url(#rpSmkPuffCT)" : "url(#rpSmkPuffT)") : (k % 2 ? "#d5dbe2" : "#b4bdc8")]);
        }
        U.puffs = U.puffs.map(([dx, dy, pr, fill]) => {
          const c = svgEl("circle", { cx: X + dx, cy: Y + dy, r: R * pr, fill });
          U.area.appendChild(c);
          return { c, dx, dy, pr };
        });
        // Bullet holes: every shot whose line crosses the cloud while it is up.
        U.holes = [];
        if (u.t1 != null && u.t2 != null) for (const s of shots) {
          if (s.t < u.t1 || s.t >= u.t2) continue;
          const e = shotEnd(s), ch = chord([s.a[0] * sx, s.a[1] * sy], [e[0] * sx, e[1] * sy], [X, Y], U.fillR * 0.98);
          if (!ch) continue;
          const ln = svgEl("line", { x1: ch[0], y1: ch[1], x2: ch[2], y2: ch[3], stroke: "#000",
            "stroke-linecap": "round", display: "none" });
          holeG.appendChild(ln);
          U.holes.push({ t: s.t, ln });
        }
        // HE blasts: an HE that pops in or near the cloud while it is up blows a round hole
        // around where it went off (the end of its flight), which then fills back in.
        U.blasts = [];
        const heR = R * HE_CLEAR_UNITS / ((DATA.radii && DATA.radii.smoke) || 144);
        if (u.t1 != null && u.t2 != null) for (const h of r.util) {
          if (h.type !== "he" || h.t1 == null || h.t1 < u.t1 || h.t1 >= u.t2) continue;
          const hp = (h.path && h.path.length) ? h.path[h.path.length - 1].slice(-1)[0] : h.land;
          const hx = hp[0] * sx, hy = hp[1] * sy;
          if (Math.hypot(hx - X, hy - Y) > U.fillR + heR * 0.8) continue;
          const c = svgEl("circle", { cx: hx, cy: hy, r: heR, fill: "url(#rpHeHole)", display: "none" });
          holeG.appendChild(c);
          U.blasts.push({ t: h.t1, c, r: heR });
        }
        U.poof = im ? null : ring(R, { stroke: "#e5e7eb", "stroke-width": 3, display: "none" });
      } else {
        // Fire spreads out over the floor (smokeFill): flames light up by distance from the pop.
        const kind = u.fk || (u.side === "CT" ? "inc" : "mol"), K = FIRE[kind];
        const F = smokeFill(u.land[0], u.land[1], u.r || 10, K);
        const im = F && smokeImages(F, kind === "inc" ? "#60a5fa" : (U.hl ? "#ffffff" : "#fb923c"));
        if (im) {
          const id = `rpFire${idx}`;
          const mask = svgEl("mask", { id, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: 1000, height: 1000 });
          const imBox = { x: im.x * sx, y: im.y * sy, width: im.w * sx, height: im.h * sy, preserveAspectRatio: "none" };
          const maskImg = svgEl("image", Object.assign({ href: im.stages[0] }, imBox));
          mask.appendChild(maskImg);
          const holeG = svgEl("g", {});
          mask.appendChild(holeG);
          defs.appendChild(mask);
          U.area.setAttribute("mask", `url(#${id})`);
          U.maskImg = maskImg; U.stages = im.stages; U.stage = 0; U.bloom = K.spread;
          U.area.appendChild(svgEl("rect", Object.assign({ fill: kind === "inc" ? "#f97316" : "#ea580c",
            "fill-opacity": kind === "inc" ? 0.35 : 0.5 }, imBox)));
          // Flames: a circle per random floor pixel of the fill.
          U.flames = [];
          const nFl = Math.min(50, Math.max(14, Math.round(F.cells.length / (Math.PI * (u.r || 10) ** 2) * 18)));
          for (let k = 0; k < nFl; k++) {
            const c = F.cells[Math.floor(rnd() * F.cells.length)], lx = c % F.ww, ly = (c - lx) / F.ww;
            const dx = (F.ox + lx) * sx - X, dy = (F.oy + ly) * sy - Y;
            const fr = R * (kind === "inc" ? 0.14 + 0.06 * rnd() : 0.16 + 0.12 * rnd());
            const ph = rnd() * 6;
            const fc = svgEl("circle", { cx: X + dx, cy: Y + dy, r: fr, fill: kind === "inc" ? "url(#rpFireInc)" : "url(#rpFireMol)" });
            U.area.appendChild(fc);
            U.flames.push({ c: fc, fr, ph });
          }
          // Smoke haze: a few puffs drifting over the base.
          U.haze = [];
          for (let k = 0; k < 5; k++) {
            const c = F.cells[Math.floor(rnd() * F.cells.length)], lx = c % F.ww, ly = (c - lx) / F.ww;
            const x = (F.ox + lx) * sx, y = (F.oy + ly) * sy;
            const hc = svgEl("circle", { cx: x, cy: y, r: R * 0.55, fill: kind === "inc" ? "url(#rpFireSmkInc)" : "url(#rpFireSmkMol)" });
            U.area.appendChild(hc);
            U.haze.push({ c: hc, x, y, ph: rnd() * 6 });
          }
          U.edge = svgEl("image", Object.assign({ href: im.edge, opacity: kind === "inc" ? 1 : 0.6, display: "none" }, imBox));
          // Pop: incendiary = a white-blue flash; molotov = glass-shatter shards.
          U.pop = { kind, els: [] };
          if (kind === "inc") {
            const flash = svgEl("circle", { cx: X, cy: Y, r: R * 0.3, fill: "#e0f2fe", display: "none" });
            U.pop.els.push({ kind: "flash", el: flash });
          } else {
            for (let k = 0; k < 8; k++) {
              const ang = (k / 8) * 2 * Math.PI + rnd() * 0.5;
              const ln = svgEl("line", { x1: X, y1: Y, x2: X + Math.cos(ang) * R * 0.2, y2: Y + Math.sin(ang) * R * 0.2,
                stroke: "#e0f2fe", "stroke-width": 1.5, "stroke-linecap": "round", display: "none" });
              U.pop.els.push({ kind: "shard", el: ln, ang });
            }
          }
        } else {
          // Fire spreads out from where it landed: flames light up by distance.
          U.flames = [{ dx: 0, dy: 0, fr: R * 0.28, at: 0, ph: 0 }];
          for (let k = 0; k < 16; k++) {
            const ang = rnd() * 2 * Math.PI, d = R * 0.78 * Math.sqrt(rnd());
            U.flames.push({ dx: Math.cos(ang) * d, dy: Math.sin(ang) * d, fr: R * (0.16 + 0.1 * rnd()), at: d / R, ph: rnd() * 6 });
          }
          U.flames.sort((a, b) => a.at - b.at);
          U.base = svgEl("circle", { cx: X, cy: Y, r: 1, fill: "#ea580c", "fill-opacity": 0.45 });
          U.area.insertBefore(U.base, U.area.firstChild);
          for (const F of U.flames) {
            F.c = svgEl("circle", { cx: X + F.dx, cy: Y + F.dy, r: F.fr, fill: F.ph % 2 > 1 ? "#f97316" : (F.ph > 3 ? "#dc2626" : "#fb923c") });
            U.area.appendChild(F.c);
          }
        }
      }
      L.util.appendChild(U.area);
      if (U.pop) for (const e of U.pop.els) L.util.appendChild(e.el);
      if (U.poof) L.util.appendChild(U.poof);
      // Time left: a ring that empties, and the seconds in the middle.
      U.outline = U.edge || ring(R, { stroke: U.hl ? "#fff" : col, "stroke-width": U.hl ? 3 : 1, display: "none" });
      U.timer = ring(R + 4, { stroke: u.type === "smoke" ? "#e5e7eb" : "#fdba74", "stroke-width": 2.5,
        transform: `rotate(-90 ${X} ${Y})`, display: "none" });
      U.ttxt = svgEl("text", { x: X, y: Y + 4, class: "sup", "font-size": 12, display: "none" });
      for (const e of [U.outline, U.ttxt]) L.util.appendChild(e);
      if (!U.stages) L.util.appendChild(U.timer);
    } else {
      if (u.type === "he") {
        // Explosion: a fireball whose brightness follows the damage falloff (hot core, almost
        // nothing at the edge of the radius), plus a thin shock front running out to the edge.
        U.blast = svgEl("circle", { cx: X, cy: Y, r: R, fill: "url(#rpHeBlast)", display: "none" });
        U.shock = ring(R, { stroke: "#fde68a", "stroke-width": 1.5, display: "none" });
        U.core = svgEl("circle", { cx: X, cy: Y, r: 5, fill: "#fff", display: "none" });
        for (const e of [U.blast, U.shock, U.core]) L.util.appendChild(e);
      } else {
        U.burst = svgEl("circle", { cx: X, cy: Y, r: 4, fill: "#fff", stroke: col, "stroke-width": 3, display: "none" });
        L.util.appendChild(U.burst);
      }
      const link = (to, color, label) => {
        const ln = svgEl("line", { x1: X, y1: Y, x2: to[0] * sx, y2: to[1] * sy, stroke: color, "stroke-width": 1.5,
          "stroke-dasharray": "3 3", display: "none" });
        const tx = svgEl("text", { x: to[0] * sx, y: to[1] * sy + 38, class: "sup", "font-size": 11, fill: color, display: "none" });
        tx.textContent = label;
        L.fx.appendChild(ln); L.fx.appendChild(tx);
        U.links.push(ln, tx);
      };
      if (u.type === "he" && u.t1 != null) {
        // A line to everyone it hurt (walls block it, so who got hit says more than the radius).
        for (const d of damage) if (d.wpn === "hegrenade" && d.by === u.by && Math.abs(d.t - u.t1) < 0.35 && byName[d.who])
          link(posAt(byName[d.who], d.t), "#facc15", `-${d.dmg}`);
      } else if (u.type === "flash" && u.t1 != null) {
        // Reach: out to the farthest player it blinded, and a line to each.
        let far = 0;
        for (const [name, dur, who] of (u.bl || [])) {
          if (!byName[name]) continue;
          const at = posAt(byName[name], u.t1);
          far = Math.max(far, Math.hypot(at[0] * sx - X, at[1] * sy - Y));
          link(at, BLIND_COL[who] || "#fde047", `${dur.toFixed(1)}s`);
        }
        if (far > 0) U.reach = ring(far, { stroke: "#fef9c3", "stroke-width": 1.5, "stroke-dasharray": "2 5", display: "none" });
      }
      if (U.reach) L.util.appendChild(U.reach);
    }
    U.trail = svgEl("polyline", { fill: "none", stroke: col, "stroke-width": U.hl ? 2.5 : 1.5,
      "stroke-opacity": U.hl ? 0.9 : 0.45, "stroke-dasharray": "4 3", display: "none" });
    U.proj = svgEl("circle", { r: U.hl ? 5 : 3.5, fill: col, stroke: "#000", "stroke-width": 1, display: "none" });
    L.trails.appendChild(U.trail);
    L.top.appendChild(U.proj);
    if (U.hl) {
      U.label = svgEl("text", { x: X, y: Y - R - 10, class: "sup", "font-size": 13, display: "none" });
      U.label.textContent = `${RP.hl.title} · ${u.by || "?"}`;
      U.ring = svgEl("circle", { cx: X, cy: Y, r: R + 6, fill: "none", stroke: "#fff", "stroke-width": 2,
        "stroke-dasharray": "6 4", display: "none" });
      L.top.appendChild(U.ring);
      L.top.appendChild(U.label);
    }
    els.util.push(U);
  });

  // Gunshot tracers.
  for (const s of shots) {
    const ln = svgEl("line", { stroke: s.hit ? "#fca5a5" : "#fde68a", "stroke-width": s.hit ? 1.8 : 1.2,
      "stroke-linecap": "round", display: "none" });
    L.shots.appendChild(ln);
    els.shots.push({ s, ln, end: shotEnd(s) });
  }

  const hlBy = new Set(RP.hl ? RP.hl.items.map(h => h.by) : []);
  for (const p of r.players) {
    const col = SIDE_COL[p.side] || "#ddd";
    const g = svgEl("g", {});
    const cone = svgEl("path", { d: "M0,0 L46,-15 A48,48 0 0,1 46,15 Z", fill: col, "fill-opacity": 0.16 });
    const aim = svgEl("line", { x1: 0, y1: 0, x2: 16, y2: 0, stroke: "#fff", "stroke-width": 2.5, "stroke-linecap": "round" });
    const coneG = svgEl("g", {}); coneG.appendChild(cone); coneG.appendChild(aim);
    const blind = svgEl("circle", { r: 15, fill: "#fff", display: "none" });
    const hit = svgEl("circle", { r: 11, fill: "none", stroke: "#ef4444", "stroke-width": 3, display: "none" });
    const bt = svgEl("text", { x: 0, y: 24, class: "sup", "font-size": 11, display: "none" });
    const ring = svgEl("circle", { r: 13, fill: "none", stroke: "#fff", "stroke-width": 2, "stroke-dasharray": "4 3",
      display: hlBy.has(p.name) ? "inline" : "none" });
    const body = svgEl("circle", { r: 8, fill: col, stroke: "#000", "stroke-width": 2 });
    const x = svgEl("g", { display: "none" });
    for (const [a, b, c, d] of [[-7, -7, 7, 7], [-7, 7, 7, -7]]) {
      x.appendChild(svgEl("line", { x1: a, y1: b, x2: c, y2: d, stroke: "#000", "stroke-width": 5 }));
      x.appendChild(svgEl("line", { x1: a, y1: b, x2: c, y2: d, stroke: col, "stroke-width": 2.5 }));
    }
    const holdG = svgEl("g", { display: "none" });
    const lbl = svgEl("text", { x: 0, y: -14, class: "sup", "font-size": 12 });
    lbl.textContent = p.name;
    for (const e of [coneG, blind, ring, body, hit, x, holdG, lbl, bt]) g.appendChild(e);
    body.addEventListener("mousemove", e => {
      const i = Math.min(Math.floor(RP.t / RP.r.dt), RP.r.n - 1);
      placeTip(e, `<b style="color:${col}">${esc(p.name)}</b> (${p.side})${p.team ? " · " + esc(p.team) : ""}<br>` +
        `${Math.max(0, hpAt(P, RP.t))} HP · ${esc(r.weapons[rle(p.w, i)] || "no weapon")}`);
    });
    body.addEventListener("mouseleave", () => { tip.style.display = "none"; });
    L.players.appendChild(g);
    const P = { p, g, coneG, blind, hit, bt, holdG, body, x, lbl, _holdSig: null, _chipIcon: null, blinds: blinds[p.name] || [], hl: hlBy.has(p.name),
                dmg: damage.filter(d => d.who === p.name).sort((a, b) => a.t - b.t) };
    els.players.push(P);
    // Damage numbers that float up from the player.
    for (const d of P.dmg) {
      const tx = svgEl("text", { class: "sup", "font-size": d.hs ? 13 : 11, display: "none",
        fill: DMG_COL[d.wpn] || "#f87171" });
      tx.textContent = `-${d.dmg}${d.hs ? " ◎" : ""}`;
      L.fx.appendChild(tx);
      els.pops.push({ d, P, tx });
    }
  }
  // Highlighted players on top.
  for (const P of els.players) if (P.hl) L.players.appendChild(P.g);

  if (r.bomb && r.bomb.at) {
    const bx = r.bomb.at[0] * sx, by = r.bomb.at[1] * sy;
    const g = svgEl("g", { display: "none" });
    const boom = svgEl("circle", { cx: bx, cy: by, r: 10, fill: "#f97316", "fill-opacity": 0.5, display: "none" });
    const box = svgEl("rect", { x: bx - 9, y: by - 7, width: 18, height: 14, rx: 2, fill: "#dc2626", stroke: "#000", "stroke-width": 1.5 });
    const t = svgEl("text", { x: bx, y: by + 1, class: "sup", "font-size": 8 }); t.textContent = "C4";
    g.appendChild(boom); g.appendChild(box); g.appendChild(t);
    L.bomb.appendChild(g);
    els.bomb = { g, boom, box };
  }
  RP.els = els;

  // Header, roster and timeline.
  document.getElementById("rpTitle").innerHTML =
    `<b>R${r.round}</b>${r.pistol ? " (pistol)" : ""} · ${esc(r.demo)}<br>` +
    `<span style="color:${SIDE_COL.T}">${esc(r.t || "T")}</span> vs <span style="color:${SIDE_COL.CT}">${esc(r.ct || "CT")}</span>`;
  const roster = document.getElementById("rpRoster");
  roster.innerHTML = "";
  for (const side of ["CT", "T"]) {
    const row = document.createElement("div");
    row.className = "team";
    const team = side === "T" ? r.t : r.ct;
    row.innerHTML = `<div class="tn" style="color:${SIDE_COL[side]}">${side}${team ? " · " + esc(team) : ""}</div>`;
    for (const P of els.players.filter(P => P.p.side === side)) {
      const c = document.createElement("div");
      c.className = "pc" + (P.hl ? " hl" : "");
      c.style.setProperty("--c", SIDE_COL[side]);
      c.innerHTML = `<u></u><i></i><span><b>${esc(P.p.name)}</b><em class="wph"><span class="btxt" style="display:none;color:#fde047;margin-right:4px"></span><img alt="" height="12"><span class="wword"></span><span class="hpnum">100</span></em></span>`;
      P.chip = c; P.hpEl = c.querySelector("i"); P.lossEl = c.querySelector("u");
      P.wpImg = c.querySelector("em img"); P.wWord = c.querySelector(".wword");
      P.hpNum = c.querySelector(".hpnum"); P.blindTag = c.querySelector(".btxt");
      row.appendChild(c);
    }
    roster.appendChild(row);
  }
  const marks = [];
  const at = (t, col, big, title) => t != null && t <= RP.dur &&
    marks.push(`<i class="${big ? "big" : ""}" style="left:${(100 * t / RP.dur).toFixed(2)}%;background:${col}" title="${esc(title)}"></i>`);
  for (const k of r.kills) at(k.t, SIDE_COL[k.bys] || "#aaa", false, `${k.by || "?"} killed ${k.who || "?"}`);
  if (r.exec != null) at(r.exec, "#fde047", true, "T exec");
  if (r.bomb) at(r.bomb.t, "#dc2626", true, "bomb planted");
  for (const st of r.stacks || []) at(st.t0, "#60a5fa", true, `CT ${st.area} stack (${st.n} CTs) until ${mmss(st.t1)}`);
  if (r.retake && r.retake.t0 != null) at(r.retake.t0, "#22d3ee", true, `CT retake on ${r.retake.site} (${r.retake.odds})`);
  for (const d of (r.retake && r.retake.defuses) || [])
    at(d.t, d.done ? "#4ade80" : "#a5f3fc", !!d.done, `${d.by} ${d.done ? "defuses" : "starts a defuse"}` +
      `${d.kit ? " (kit)" : ""}${d.taps > 1 ? ` · ${d.taps} tries` : ""}`);
  for (const U of els.util) if (U.hl) at(U.u.t0, COLORS[U.u.type], true, RP.hl.title);
  if (r.end != null) at(r.end, "#fff", false, "round over");
  document.getElementById("rpMarks").innerHTML = marks.join("");
  const seek = document.getElementById("rpSeek");
  seek.max = RP.dur.toFixed(2);
  for (const b of document.querySelectorAll("#rpSpeed button")) b.classList.toggle("on", +b.dataset.sp === RP.speed);
}

function rpDraw(t) {
  const r = RP.r, E = RP.els;
  if (!r || !E) return;
  const f = Math.min(Math.max(t / r.dt, 0), r.n - 1), i = Math.floor(f), j = Math.min(i + 1, r.n - 1), a = f - i;

  for (const P of E.players) {
    const F = P.p.f;
    const [x, y] = posAt(P.p, t);
    P.at = [x, y];
    const w0 = F[3 * i + 2], d = ((F[3 * j + 2] - w0 + 540) % 360) - 180, yaw = w0 + d * a;
    const hp = Math.max(0, hpAt(P, t)), alive = hp > 0;
    P.g.setAttribute("transform", `translate(${(x * sx).toFixed(1)},${(y * sy).toFixed(1)})`);
    P.coneG.setAttribute("transform", `rotate(${(-yaw).toFixed(1)})`);
    P.coneG.style.display = alive ? "inline" : "none";
    P.body.style.display = alive ? "inline" : "none";
    P.x.style.display = alive ? "none" : "inline";
    P.g.style.opacity = alive ? 1 : 0.6;
    let bl = 0, left = 0;
    if (alive) for (const [s, e] of P.blinds) if (t >= s && t < e) {
      bl = Math.max(bl, 1 - (t - s) / (e - s)); left = Math.max(left, e - t);
    }
    P.blind.style.display = bl > 0 ? "inline" : "none";
    P.blind.setAttribute("fill-opacity", (0.85 * bl).toFixed(2));
    // Blind counter under the player, counting down.
    P.bt.style.display = left > 0 ? "inline" : "none";
    if (left > 0) P.bt.textContent = `blind ${left.toFixed(1)}s`;
    let hitAge = Infinity;
    for (const dd of P.dmg) { if (dd.t > t) break; hitAge = t - dd.t; }
    P.hit.style.display = alive && hitAge < 0.3 ? "inline" : "none";
    if (hitAge < 0.3) P.hit.setAttribute("stroke-opacity", (1 - hitAge / 0.3).toFixed(2));
    P.chip.classList.toggle("dead", !alive);
    const w = `${Math.min(100, hp)}%`;
    P.hpEl.style.width = w; P.lossEl.style.width = w;
    const wName = r.weapons[rle(P.p.w, i)] || "";
    const stem = DATA.icon_names[wName.toLowerCase()];
    P.blindTag.style.display = alive && left > 0 ? "inline" : "none";
    if (alive && left > 0) P.blindTag.textContent = `blind ${left.toFixed(1)}s ·`;
    if (!alive) {
      P.wpImg.style.display = "none"; P.wWord.style.display = "none"; P.hpNum.textContent = "dead";
    } else {
      const ic = stem && DATA.icons[stem] ? DATA.icons[stem] : null;
      if (ic) {
        P.wpImg.style.display = "inline";
        if (P._chipIcon !== wName) { P.wpImg.src = ic.uri; P._chipIcon = wName; }
        P.wWord.style.display = "none";
      } else {
        P.wpImg.style.display = "none";
        P.wWord.style.display = wName ? "inline" : "none";
        if (P._chipIcon !== wName) { P.wWord.textContent = wName; P._chipIcon = wName; }
      }
      P.hpNum.textContent = String(Math.round(hp));
    }
    // What the player is holding right now: active item plus remaining utility, as icons.
    setHoldLabel(P, i, alive);
  }

  for (const U of E.util) {
    const u = U.u;
    const flying = u.t0 != null && u.t1 != null && t >= u.t0 && t < u.t1 && u.t1 > u.t0;
    if (flying) {
      const k = (t - u.t0) / (u.t1 - u.t0) * (U.pts.length - 1), n = Math.floor(k), m = Math.min(n + 1, U.pts.length - 1), b = k - n;
      const [ax, ay] = U.pts[n], [bx, by] = U.pts[m];
      const jump = Math.hypot(bx - ax, by - ay) > 60;
      const px = jump ? ax : ax + (bx - ax) * b, py = jump ? ay : ay + (by - ay) * b;
      U.proj.setAttribute("cx", (px * sx).toFixed(1)); U.proj.setAttribute("cy", (py * sy).toFixed(1));
      U.trail.setAttribute("points", U.pts.slice(0, n + 1).map(([qx, qy]) => `${qx * sx},${qy * sy}`).join(" ") +
        ` ${px * sx},${py * sy}`);
    }
    U.proj.style.display = flying ? "inline" : "none";
    U.trail.style.display = flying ? "inline" : "none";
    let shown = flying;
    const age = u.t1 != null ? t - u.t1 : -1;
    if (U.area) {
      const on = u.t1 != null && u.t2 != null && t >= u.t1 && t < u.t2;
      for (const e of [U.area, U.outline, U.timer, U.ttxt]) e.style.display = on ? "inline" : "none";
      if (U.edge) U.edge.style.display = on && age >= (U.bloom || SMOKE_BLOOM) ? "inline" : "none";
      if (on) {
        const fade = Math.min(1, (u.t2 - t) / 1.5), left = u.t2 - t, total = Math.max(0.1, u.t2 - u.t1);
        if (U.puffs) {
          if (U.stages) {
            // Bloom grows along the floor: swap the mask image to the next stage of the fill.
            const st = Math.min(SMOKE_STAGES - 1, Math.floor(age / SMOKE_BLOOM * SMOKE_STAGES));
            if (st !== U.stage) { U.stage = st; U.maskImg.setAttribute("href", U.stages[st]); }
            // Fade to grey over the smoke's life.
            const f = Math.min(1, Math.max(0, age / total)), sv = 1 - 0.85 * Math.pow(f, 1.5);
            if (Math.abs(sv - U.satV) > 0.02) { U.satV = sv; U.sat.setAttribute("values", sv.toFixed(2)); }
          } else {
            // Round fallback: blooms out with a little overshoot, then settles.
            const k = Math.min(1, age / 0.9), grow = k < 1 ? 0.3 + 0.8 * Math.sin(k * Math.PI / 2) * (1 + 0.15 * Math.sin(k * Math.PI)) : 1;
            for (const P of U.puffs) {
              P.c.setAttribute("cx", (U.X + P.dx * grow).toFixed(1)); P.c.setAttribute("cy", (U.Y + P.dy * grow).toFixed(1));
              P.c.setAttribute("r", (U.R * P.pr * grow).toFixed(1));
            }
          }
          U.area.setAttribute("opacity", (0.78 * fade).toFixed(2));
          for (const H of U.holes) {
            const ha = t - H.t, hon = ha >= 0 && ha < HOLE_LIFE;
            H.ln.style.display = hon ? "inline" : "none";
            if (hon) H.ln.setAttribute("stroke-width", (10 * Math.pow(1 - ha / HOLE_LIFE, 0.6)).toFixed(1));
          }
          for (const B of U.blasts) {
            const ba = t - B.t, bon = ba >= 0 && ba < HE_REFILL;
            B.c.style.display = bon ? "inline" : "none";
            if (!bon) continue;
            // Punched open almost at once, held, then the smoke rolls back in from the edges.
            const k = ba < HE_OPEN ? 0.35 + 0.65 * Math.sin(ba / HE_OPEN * Math.PI / 2)
              : ba < HE_HOLD ? 1 : Math.pow(1 - (ba - HE_HOLD) / (HE_REFILL - HE_HOLD), 1.4);
            B.c.setAttribute("r", (B.r * k).toFixed(1));
          }
        } else {
          if (U.stages) {
            // Fire spreads along the floor: swap the mask image to the next stage.
            const st = Math.min(SMOKE_STAGES - 1, Math.floor(age / U.bloom * SMOKE_STAGES));
            if (st !== U.stage) { U.stage = st; U.maskImg.setAttribute("href", U.stages[st]); }
            const mol = U.pop && U.pop.kind === "mol";
            for (const F of U.flames) {
              const fr = mol ? 0.7 + 0.4 * Math.sin(t * 17 + F.ph * 5) : 0.8 + 0.25 * Math.sin(t * 13 + F.ph * 5);
              F.c.setAttribute("r", (F.fr * fr).toFixed(1));
            }
            for (const H of U.haze) H.c.setAttribute("cy", (H.y - 3 * Math.sin(t * 0.8 + H.ph)).toFixed(1));
            U.area.setAttribute("opacity", (0.75 * fade).toFixed(2));
          } else {
            // Fire: spreads out over MOLLY_SPREAD seconds and flickers.
            const spread = Math.min(1, age / MOLLY_SPREAD + 0.05);
            U.base.setAttribute("r", (U.R * 0.85 * Math.sqrt(spread)).toFixed(1));
            for (const F of U.flames) {
              const lit = F.at <= spread;
              F.c.style.display = lit ? "inline" : "none";
              if (lit) F.c.setAttribute("r", (F.fr * (0.8 + 0.25 * Math.sin(t * 13 + F.ph * 5))).toFixed(1));
            }
            U.area.setAttribute("opacity", (0.7 * fade).toFixed(2));
          }
        }
        const C = 2 * Math.PI * (U.R + 4);
        U.timer.setAttribute("stroke-dasharray", `${(C * left / total).toFixed(1)} ${C.toFixed(1)}`);
        U.ttxt.textContent = `${Math.ceil(left)}s`;
        shown = true;
      }
      if (U.poof) {
        const k = age / 0.7, pon = k >= 0 && k < 1;
        U.poof.style.display = pon ? "inline" : "none";
        if (pon) {
          U.poof.setAttribute("r", (U.R * (0.4 + 0.9 * k)).toFixed(1));
          U.poof.setAttribute("stroke-opacity", (0.9 * (1 - k)).toFixed(2));
          U.poof.setAttribute("stroke-width", (6 * (1 - k) + 1).toFixed(1));
        }
      }
    } else if (U.burst || U.blast) {
      if (U.burst) {
        const k = age / 0.45, on = k >= 0 && k < 1;
        U.burst.style.display = on ? "inline" : "none";
        if (on) {
          U.burst.setAttribute("r", (4 + 30 * Math.sqrt(k)).toFixed(1));
          U.burst.setAttribute("fill-opacity", (0.9 * (1 - k)).toFixed(2));
          U.burst.setAttribute("stroke-opacity", (1 - k).toFixed(2));
        }
      } else {
        // HE: the fireball reaches full size in ~0.1s and fades over ~0.9s; the shock
        // front runs to the edge of the damage radius in ~0.25s and fades as it goes.
        const k = age / 1.0, on = k >= 0 && k < 1;
        for (const e of [U.blast, U.core]) e.style.display = on ? "inline" : "none";
        if (on) {
          const grow = Math.min(1, age / 0.1);
          U.blast.setAttribute("r", (U.R * (0.25 + 0.75 * Math.sqrt(grow))).toFixed(1));
          U.blast.setAttribute("opacity", (k < 0.1 ? 1 : Math.pow(1 - (k - 0.1) / 0.9, 1.6)).toFixed(2));
          U.core.setAttribute("r", (3 + 9 * (1 - k)).toFixed(1));
          U.core.setAttribute("fill-opacity", Math.max(0, 1 - k * 2.5).toFixed(2));
        }
        const sk = age / 0.25, son = sk >= 0 && sk < 1;
        U.shock.style.display = son ? "inline" : "none";
        if (son) {
          U.shock.setAttribute("r", (U.R * (0.15 + 0.85 * Math.sqrt(sk))).toFixed(1));
          U.shock.setAttribute("stroke-opacity", (0.9 * (1 - sk)).toFixed(2));
        }
      }
      const rk = age / REACH_LIFE, ron = rk >= 0 && rk < 1;
      if (U.reach) {
        U.reach.style.display = ron ? "inline" : "none";
        if (ron) U.reach.setAttribute("stroke-opacity", (1 - rk * rk).toFixed(2));
      }
      for (const e of U.links) {
        e.style.display = ron ? "inline" : "none";
        if (ron) e.setAttribute("opacity", (1 - rk * rk).toFixed(2));
      }
      shown = shown || (age >= 0 && age < 3);
    }
    if (U.pop) {
      const k = U.pop.kind === "inc" ? age / 0.25 : age / 0.35;
      const pon = k >= 0 && k < 1;
      for (const e of U.pop.els) {
        e.el.style.display = pon ? "inline" : "none";
        if (!pon) continue;
        if (e.kind === "flash") {
          e.el.setAttribute("r", (U.R * (0.3 + 0.9 * k)).toFixed(1));
          e.el.setAttribute("fill-opacity", (0.9 * (1 - k)).toFixed(2));
        } else {
          const x1 = U.X + Math.cos(e.ang) * U.R * 0.2 * k, y1 = U.Y + Math.sin(e.ang) * U.R * 0.2 * k;
          const x2 = U.X + Math.cos(e.ang) * U.R * (0.25 + 0.9 * k), y2 = U.Y + Math.sin(e.ang) * U.R * (0.25 + 0.9 * k);
          e.el.setAttribute("x1", x1.toFixed(1)); e.el.setAttribute("y1", y1.toFixed(1));
          e.el.setAttribute("x2", x2.toFixed(1)); e.el.setAttribute("y2", y2.toFixed(1));
          e.el.setAttribute("stroke-opacity", (1 - k).toFixed(2));
        }
      }
    }
    if (U.label) { U.label.style.display = shown ? "inline" : "none"; U.ring.style.display = shown ? "inline" : "none"; }
  }

  for (const S of E.shots) {
    const sa = t - S.s.t, on = sa >= 0 && sa < SHOT_LIFE;
    S.ln.style.display = on ? "inline" : "none";
    if (on) {
      const [ax, ay] = S.s.a, [bx, by] = S.end, k = sa / SHOT_LIFE;
      // The bright tip races out to the end; the tail fades behind it.
      const tip = Math.min(1, k * 3), tail = Math.max(0, k * 1.2 - 0.2);
      S.ln.setAttribute("x1", ((ax + (bx - ax) * tail) * sx).toFixed(1)); S.ln.setAttribute("y1", ((ay + (by - ay) * tail) * sy).toFixed(1));
      S.ln.setAttribute("x2", ((ax + (bx - ax) * tip) * sx).toFixed(1)); S.ln.setAttribute("y2", ((ay + (by - ay) * tip) * sy).toFixed(1));
      S.ln.setAttribute("stroke-opacity", (0.95 * (1 - k * 0.6)).toFixed(2));
    }
  }
  for (const D of E.pops) {
    const da = t - D.d.t, on = da >= 0 && da < POP_LIFE;
    D.tx.style.display = on ? "inline" : "none";
    if (on) {
      const [px, py] = D.P.at || posAt(D.P.p, t);
      D.tx.setAttribute("x", (px * sx + 14).toFixed(1));
      D.tx.setAttribute("y", (py * sy - 10 - 22 * da).toFixed(1));
      D.tx.setAttribute("opacity", (1 - Math.pow(da / POP_LIFE, 2)).toFixed(2));
    }
  }

  if (E.bomb) {
    const b = r.bomb, on = t >= b.t;
    E.bomb.g.style.display = on ? "inline" : "none";
    if (on) {
      const defused = b.defused != null && t >= b.defused, exploded = b.exploded != null && t >= b.exploded;
      E.bomb.box.setAttribute("fill", defused ? "#3b82f6" : (Math.floor(t * 2) % 2 ? "#dc2626" : "#7f1d1d"));
      const k = exploded ? (t - b.exploded) / 1.2 : -1;
      E.bomb.boom.style.display = k >= 0 && k < 1 ? "inline" : "none";
      if (k >= 0 && k < 1) { E.bomb.boom.setAttribute("r", (10 + 140 * k).toFixed(1)); E.bomb.boom.setAttribute("fill-opacity", (0.7 * (1 - k)).toFixed(2)); }
    }
  }

  // Clock: round time, or the bomb timer once planted.
  const clock = document.getElementById("rpClock");
  const b = r.bomb, planted = b && t >= b.t && !(b.defused != null && t >= b.defused);
  clock.classList.toggle("bomb", !!planted);
  clock.textContent = planted ? `C4 ${mmss(Math.max(0, BOMB_TIME - (t - b.t)) + 0.999)}` : mmss(Math.max(0, ROUND_TIME - t) + 0.999);
  const res = document.getElementById("rpResult");
  if (r.end != null && t >= r.end && r.winner_side) {
    res.innerHTML = `<span style="color:${SIDE_COL[r.winner_side]}">${r.winner_side} win</span>` +
      (r.winner ? ` · ${esc(r.winner)}` : "") + (r.reason ? ` <span class="muted">(${esc(String(r.reason).replace(/_/g, " "))})</span>` : "");
  } else res.innerHTML = "";

  // Kill feed: the last 5 kills of the past 6 seconds.
  const feed = r.kills.filter(k => k.t <= t && t - k.t < 6).slice(-5);
  const sig = feed.map(k => k.t).join(",");
  if (sig !== RP.feedSig) {
    RP.feedSig = sig;
    document.getElementById("rpFeed").innerHTML = feed.map(k => {
      const w = String(k.wpn || "").toLowerCase();
      const stem = DATA.icon_names[w];
      const ic = stem && DATA.icons[stem] ? DATA.icons[stem] : null;
      const iconHtml = ic ? `<img src="${ic.uri}" alt="" style="height:16px;width:${(16 * (ic.a || 1)).toFixed(1)}px">` : "";
      const flagHtml = (k.fl || []).map(s => { const f = DATA.icons[s]; return f ? `<img src="${f.uri}" alt="" title="${s}" style="height:16px;width:${(16 * (f.a || 1)).toFixed(1)}px">` : ""; }).join("");
      return `<div class="kf${k.bys && r[k.bys === "T" ? "t" : "ct"] === DATA.team ? " mine" : ""}">` +
      `<span class="kfa" style="color:${SIDE_COL[k.bys] || "#ddd"}">${esc(k.by || "world")}</span>` +
      `<span class="kmid">${iconHtml}${flagHtml}</span>` +
      `<span class="kfw" style="color:${SIDE_COL[k.whos] || "#ddd"}">${esc(k.who || "?")}</span></div>`;
    }).join("");
  }

  document.getElementById("rpTime").textContent = `${mmss(t)} / ${mmss(RP.dur)}`;
  if (!RP.seeking) document.getElementById("rpSeek").value = t;
}

function rpLoop(now) {
  if (!RP.playing) return;
  RP.t = Math.min(RP.dur, RP.t + (now - RP.last) / 1000 * RP.speed);
  RP.last = now;
  rpDraw(RP.t);
  if (RP.t >= RP.dur) { pause(); return; }
  RP.raf = requestAnimationFrame(rpLoop);
}
function play() {
  if (!RP.r) return;
  if (RP.t >= RP.dur) RP.t = 0;
  RP.playing = true; RP.last = performance.now();
  cancelAnimationFrame(RP.raf); RP.raf = requestAnimationFrame(rpLoop);
  document.getElementById("rpPlay").textContent = "⏸";
}
function pause() {
  RP.playing = false; cancelAnimationFrame(RP.raf);
  document.getElementById("rpPlay").textContent = "▶";
}
// feedSig = null, never "": an empty feed's signature is "", so "" would keep
// the old kills on screen after seeking back to a moment with none.
function seekTo(t) { RP.t = Math.max(0, Math.min(RP.dur, t)); RP.feedSig = null; rpDraw(RP.t); }

document.getElementById("rpPlay").addEventListener("click", () => RP.playing ? pause() : play());
document.getElementById("rpBack").addEventListener("click", () => seekTo(RP.t - 5));
document.getElementById("rpFwd").addEventListener("click", () => seekTo(RP.t + 5));
document.getElementById("rpClose").addEventListener("click", closeReplay);
for (const b of document.querySelectorAll("#rpSpeed button")) b.addEventListener("click", () => {
  RP.speed = +b.dataset.sp;
  for (const o of document.querySelectorAll("#rpSpeed button")) o.classList.toggle("on", o === b);
});
const rpSeek = document.getElementById("rpSeek");
rpSeek.addEventListener("input", () => { RP.seeking = true; seekTo(+rpSeek.value); });
rpSeek.addEventListener("change", () => { RP.seeking = false; });
document.addEventListener("keydown", e => {
  const el = e.target instanceof Element ? e.target : null;
  if (!RP.key || (el && el.closest("select, textarea, input:not([type=range])"))) return;
  if (e.key === "Escape") closeReplay();
  else if (e.key === " ") { e.preventDefault(); RP.playing ? pause() : play(); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); seekTo(RP.t - 5); }
  else if (e.key === "ArrowRight") { e.preventDefault(); seekTo(RP.t + 5); }
});

plot.addEventListener("click", e => { if (e.target === plot) unpin(); });
stratSel.addEventListener("change", render);
document.querySelectorAll('input[name=mode],input[name=side]').forEach(r=>r.addEventListener("change", render));
groupBox.addEventListener("change", render);
typesBox.querySelectorAll('input[type=checkbox]').forEach(cb=>cb.addEventListener("change", e=>{
  typeState[e.target.dataset.type] = e.target.checked; render();
}));
const ms = document.getElementById("minsup");
ms.addEventListener("input", ()=>{ document.getElementById("minsupVal").textContent = ms.value; render(); });

document.querySelectorAll('input[name=pside]').forEach(r => r.addEventListener("change", () => {
  renderPlayers(); drawPlayerMarks();
}));
renderPlayers();
render();
</script>
</body>
</html>"""
