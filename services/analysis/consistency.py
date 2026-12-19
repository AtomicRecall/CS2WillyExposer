"""Find consistent behaviour across demos: recurring utility and strats.

Pipeline:
  parse demos -> attribute each utility throw to the throwing team/side
              -> bucket its landing into a spatial grid cell
              -> (A) group identical (team, side, type, cell) across rounds
                 = "this team throws this smoke here again and again"
              -> (B) fingerprint each round by its set of cells and cluster
                 rounds with similar fingerprints = recurring strats.

Positions are Hammer units. A grid cell is (x//size, y//size, z//zsize); the
z bucket keeps multi-level maps (Nuke, Vertigo) from merging sites stacked
vertically. "support" always counts distinct (demo, round) occurrences, so a
pattern seen many times in one round does not look consistent on its own.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from services.parser.parse_demo import (
    MAP_TAKES,
    DemoResult,
    area_of_place,
    parse_demos,
)

DEFAULT_CELL = 200.0
DEFAULT_ZCELL = 128.0
DEFAULT_SIM = 0.4


@dataclass
class UtilRecord:
    map_name: str
    demo: str
    round_no: int
    is_pistol: bool
    team: Optional[str]
    side: Optional[str]  # 'T' / 'CT' — which side the thrower was on that round
    thrower: Optional[str]
    type: str
    cell: tuple[int, int, int]
    x: float
    y: float
    z: float
    time_in_round: Optional[float]
    throw_time: Optional[float] = None
    throw_pos: Optional[list[float]] = None  # thrower's feet at release
    trajectory: list[list[float]] = field(default_factory=list, repr=False)
    blinded: list[dict] = field(default_factory=list)  # flashes: who it blinded, for how long


@dataclass
class RoundMeta:
    map_name: str
    demo: str
    round_no: int
    is_pistol: bool
    t_team: Optional[str]
    ct_team: Optional[str]
    winner_team: Optional[str]
    site: Optional[str]
    # T side's main exec (seconds after freeze end) and the living CTs' positions then.
    exec_time: Optional[float] = None
    exec_kind: Optional[str] = None
    exec_site: Optional[str] = None  # "A"/"B": the site the T exec hit
    ct_positions: list[dict] = field(default_factory=list, repr=False)
    player_samples: list[dict] = field(default_factory=list, repr=False)  # spot + weapon, 20s in
    # Each side's buy ("T"/"CT" -> {buy, equip, spent, money, share, ...}) and the
    # round's CT stacks (parser StackEvents).
    economy: dict = field(default_factory=dict)
    ct_stacks: list = field(default_factory=list, repr=False)
    takes: list = field(default_factory=list, repr=False)  # parser TakeEvents
    retake: Optional[object] = field(default=None, repr=False)  # parser RetakeEvent
    # For the viewer's 2D round replay (filled when the demos were parsed with
    # replay=True): sampled player frames plus the round's raw events.
    replay: Optional[dict] = field(default=None, repr=False)
    util: list = field(default_factory=list, repr=False)  # parser UtilEvents, both teams
    kills: list = field(default_factory=list, repr=False)  # parser KillEvents
    damage: list = field(default_factory=list, repr=False)  # parser HurtEvents
    shots: list = field(default_factory=list, repr=False)  # parser ShotEvents (replay only)
    bomb: Optional[object] = field(default=None, repr=False)  # parser BombEvent
    defuse_time: Optional[float] = None
    explode_time: Optional[float] = None
    winner_side: Optional[str] = None
    reason: Optional[str] = None


def _cell(x: float, y: float, z: float, size: float, zsize: float) -> tuple[int, int, int]:
    return (int(math.floor(x / size)), int(math.floor(y / size)), int(math.floor(z / zsize)))


def build_records(
    results: Iterable[DemoResult],
    cell_size: float = DEFAULT_CELL,
    z_size: float = DEFAULT_ZCELL,
) -> tuple[list[UtilRecord], dict[tuple[str, int], RoundMeta]]:
    """Flatten parsed demos into utility records + per-round metadata."""
    records: list[UtilRecord] = []
    round_meta: dict[tuple[str, int], RoundMeta] = {}

    for res in results:
        s = res.summary
        if s is None:
            continue
        demo = Path(s.path).name
        # Map a player name to its clan (team) for this demo.
        name_to_clan: dict[str, str] = {}
        for clan, players in (s.teams or {}).items():
            for p in players:
                name_to_clan[p] = clan

        for r in s.rounds:
            round_meta[(demo, r.round_no)] = RoundMeta(
                map_name=s.map_name or "?",
                demo=demo,
                round_no=r.round_no,
                is_pistol=r.is_pistol,
                t_team=r.t_team,
                ct_team=r.ct_team,
                winner_team=r.winner_team,
                site=r.bomb.site if r.bomb else None,
                exec_time=r.exec_time,
                exec_kind=r.exec_kind,
                exec_site=r.exec_site,
                ct_positions=r.ct_positions,
                player_samples=r.player_samples,
                economy=r.economy,
                ct_stacks=r.ct_stacks,
                takes=r.takes,
                retake=r.retake,
                replay=r.replay,
                util=r.util,
                kills=r.kills,
                damage=r.damage,
                shots=r.shots,
                bomb=r.bomb,
                defuse_time=r.defuse_time,
                explode_time=r.explode_time,
                winner_side=r.winner_side,
                reason=str(r.reason) if r.reason is not None else None,
            )
            for u in r.util:
                if u.x is None or u.y is None or u.z is None:
                    continue
                clan = name_to_clan.get(u.thrower) if u.thrower else None
                if clan is not None and clan == r.t_team:
                    side = "T"
                elif clan is not None and clan == r.ct_team:
                    side = "CT"
                else:
                    side = None
                records.append(
                    UtilRecord(
                        map_name=s.map_name or "?",
                        demo=demo,
                        round_no=r.round_no,
                        is_pistol=r.is_pistol,
                        team=clan,
                        side=side,
                        thrower=u.thrower,
                        type=u.type,
                        cell=_cell(u.x, u.y, u.z, cell_size, z_size),
                        x=u.x,
                        y=u.y,
                        z=u.z,
                        time_in_round=u.time_in_round,
                        throw_time=u.throw_time,
                        throw_pos=u.throw_pos,
                        trajectory=u.trajectory,
                        blinded=u.blinded,
                    )
                )
    return records, round_meta


@dataclass
class UtilPattern:
    map_name: str
    team: str
    side: Optional[str]
    type: str
    cell: tuple[int, int, int]
    support: int  # distinct (demo, round) count
    demos: int
    centroid: tuple[float, float, float]
    avg_time: Optional[float]
    pistol_support: int
    throwers: dict[str, int] = field(default_factory=dict)  # name -> rounds thrown
    rounds: list[tuple[str, int]] = field(default_factory=list)  # (demo, round_no)
    # every individual throw behind this pattern (for drill-down views)
    items: list[UtilRecord] = field(default_factory=list, repr=False)


def consistent_utility(
    records: list[UtilRecord], min_support: int = 3, team: Optional[str] = None
) -> list[UtilPattern]:
    """Group throws by (map, team, side, type, cell); keep recurring ones."""
    groups: dict[tuple, list[UtilRecord]] = defaultdict(list)
    for rec in records:
        if rec.team is None:
            continue
        if team is not None and rec.team != team:
            continue
        groups[(rec.map_name, rec.team, rec.side, rec.type, rec.cell)].append(rec)

    patterns: list[UtilPattern] = []
    for (map_name, tm, side, typ, cell), items in groups.items():
        rounds = {(i.demo, i.round_no) for i in items}
        if len(rounds) < min_support:
            continue
        times = [i.time_in_round for i in items if i.time_in_round is not None]
        patterns.append(
            UtilPattern(
                map_name=map_name,
                team=tm,
                side=side,
                type=typ,
                cell=cell,
                support=len(rounds),
                demos=len({i.demo for i in items}),
                centroid=(
                    round(statistics.median(i.x for i in items), 1),
                    round(statistics.median(i.y for i in items), 1),
                    round(statistics.median(i.z for i in items), 1),
                ),
                avg_time=round(statistics.median(times), 1) if times else None,
                pistol_support=len({(i.demo, i.round_no) for i in items if i.is_pistol}),
                throwers=dict(
                    Counter(
                        name
                        for name, _ in {(i.thrower, (i.demo, i.round_no)) for i in items if i.thrower}
                    ).most_common()
                ),
                rounds=sorted(rounds),
                items=items,
            )
        )
    patterns.sort(key=lambda p: (p.support, p.demos), reverse=True)
    return patterns


@dataclass
class Strat:
    map_name: str
    team: str
    side: Optional[str]
    support: int  # rounds in the cluster
    demos: int
    rounds: list[tuple[str, int]]
    sites: dict[str, int]
    pistol: int
    wins: int  # rounds in the cluster won by `team`
    signature_cells: list[tuple[int, int, int]]  # cells shared by most rounds


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


# CT setups: two rounds are the same setup when the CTs held mostly the same
# spots at the T exec. 0.6 means 4 of 5 spots match (players may be swapped).
SETUP_SIM = 0.6
SETUP_MIN_ALIVE = 3  # fewer living CTs at the exec says too little about the setup


def setup_fingerprint(ct_positions: list[dict]) -> set:
    """The spots the CTs held, as a set like {"Ramp#1", "BombsiteA#1", "BombsiteA#2"}.

    Player names are deliberately left out. Two CTs in the same spot count
    twice, so "two on A" differs from "one on A".
    """
    places = [p.get("place") for p in ct_positions if p.get("place") and not p.get("dead")]
    if len(places) < SETUP_MIN_ALIVE:
        return set()
    return {f"{pl}#{k}" for pl, n in Counter(places).items() for k in range(1, n + 1)}


def find_strats(
    records: list[UtilRecord],
    round_meta: dict[tuple[str, int], RoundMeta],
    min_support: int = 2,
    sim_threshold: float = DEFAULT_SIM,
    team: Optional[str] = None,
) -> list[Strat]:
    """Cluster rounds (per map/team/side) into recurring strats.

    Rounds join the same cluster when their utility fingerprints are similar.
    CT rounds also join when the CTs held mostly the same spots at the T exec
    (see ``setup_fingerprint``), whoever held which spot, so a setup run with
    players swapped around still lands in the same pile.
    """
    # (map, team, side) -> {(demo, round): set(cells)}
    util_cells: dict[tuple, dict[tuple[str, int], set]] = defaultdict(lambda: defaultdict(set))
    for rec in records:
        if rec.team is None:
            continue
        if team is not None and rec.team != team:
            continue
        util_cells[(rec.map_name, rec.team, rec.side)][(rec.demo, rec.round_no)].add(rec.cell)

    # CT rounds: the spots held at the T exec (player-agnostic). A CT round
    # with a known layout but no utility still gets a place to be clustered.
    spots_of: dict[tuple[str, int], set] = {}
    for rk, meta in round_meta.items():
        if meta.ct_team is None or (team is not None and meta.ct_team != team):
            continue
        fp = setup_fingerprint(meta.ct_positions)
        if fp:
            spots_of[rk] = fp
            util_cells[(meta.map_name, meta.ct_team, "CT")].setdefault(rk, set())

    strats: list[Strat] = []
    for (map_name, tm, side), cells_of in util_cells.items():
        members = list(cells_of.items())  # [((demo, round), cells)]
        n = len(members)
        if n < min_support:
            continue

        # Union-find over rounds whose fingerprints are similar enough.
        parent = list(range(n))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(n):
            for j in range(i + 1, n):
                same_util = (members[i][1] or members[j][1]) and \
                    _jaccard(members[i][1], members[j][1]) >= sim_threshold
                si, sj = spots_of.get(members[i][0]), spots_of.get(members[j][0])
                same_spots = side == "CT" and si and sj and _jaccard(si, sj) >= SETUP_SIM
                if same_util or same_spots:
                    parent[find(i)] = find(j)

        clusters: dict[int, list[int]] = defaultdict(list)
        for i in range(n):
            clusters[find(i)].append(i)

        for idxs in clusters.values():
            if len(idxs) < min_support:
                continue
            rkeys = [members[i][0] for i in idxs]
            # Cells shared by a majority of rounds in the cluster = the signature.
            cell_counts: dict[tuple, int] = defaultdict(int)
            for i in idxs:
                for c in members[i][1]:
                    cell_counts[c] += 1
            need = math.ceil(len(idxs) / 2)
            signature = sorted(c for c, cnt in cell_counts.items() if cnt >= need)

            sites: dict[str, int] = defaultdict(int)
            pistol = 0
            wins = 0
            for rk in rkeys:
                meta = round_meta.get(rk)
                if meta:
                    if meta.winner_team == tm:
                        wins += 1
                    if meta.site:
                        sites[str(meta.site)] += 1
                    if meta.is_pistol:
                        pistol += 1

            strats.append(
                Strat(
                    map_name=map_name,
                    team=tm,
                    side=side,
                    support=len(idxs),
                    demos=len({rk[0] for rk in rkeys}),
                    rounds=sorted(rkeys),
                    sites=dict(sites),
                    pistol=pistol,
                    wins=wins,
                    signature_cells=signature,
                )
            )

    strats.sort(key=lambda s: (s.support, s.demos), reverse=True)
    return strats


# CT defense: utility a CT throws from REACT_FROM to REACT_TO seconds after
# the T exec starts counts as a reaction to it.
REACT_FROM = -1.0
REACT_TO = 20.0
# A reaction is "consistent" when it follows at least this share of the execs
# onto the site (and at least 2 of them).
REACT_MIN_SHARE = 0.2
# A round only counts as a CT defense when the T side executed into CTs: at
# least this many living CTs were on the executed site (its MAP_AREAS area,
# e.g. Ramp or Heaven count) when the exec started. An exec onto an empty or
# lightly held site is a T hit, not something the CTs defended.
DEFENSE_MIN_ON_SITE = 2


def cts_on_site(m: "RoundMeta") -> int:
    """Living CTs in the exec site's area at the exec (from ct_positions).

    For a take zone (e.g. "Ramp") the callout is matched exactly; otherwise the
    MAP_AREAS area of the callout is used.
    """
    if m.exec_site is not None and m.exec_site not in ("A", "B") \
            and m.exec_site in MAP_TAKES.get(m.map_name, {}):
        return sum(
            1 for p in m.ct_positions or []
            if not p.get("dead") and p.get("place") == m.exec_site
        )
    return sum(
        1 for p in m.ct_positions or []
        if not p.get("dead") and area_of_place(m.map_name, p.get("place")) == m.exec_site
    )


@dataclass
class Defense:
    """How a team's CTs answer T execs onto one site, across rounds."""

    map_name: str
    team: str
    side: str  # always "CT" (lets it share code with Strat)
    site: str  # the exec target, "A" / "B"
    support: int  # rounds with an exec onto this site
    demos: int
    rounds: list[tuple[str, int]]
    wins: int
    sites: dict[str, int]  # where the bomb actually went
    pistol: int
    # Reaction utility repeated across execs: [((type, cell), throws)], most common first
    reactions: list[tuple[tuple, list[UtilRecord]]] = field(default_factory=list, repr=False)


def find_defenses(
    records: list[UtilRecord],
    round_meta: dict[tuple[str, int], RoundMeta],
    min_support: int = 2,
    team: Optional[str] = None,
) -> list[Defense]:
    """Group a team's CT rounds by which site the T side executed onto, and
    find the CT utility thrown in reaction that repeats from exec to exec.

    Only rounds where at least DEFENSE_MIN_ON_SITE living CTs were on the
    executed site at the exec count. Where the CTs stood is carried by each
    round's ct_positions; the viewer works out which spots repeat.
    """
    groups: dict[tuple, list[tuple[str, int]]] = defaultdict(list)
    for rk, m in round_meta.items():
        if m.ct_team is None or m.exec_time is None:
            continue
        if m.exec_site not in ("A", "B") and m.exec_site not in MAP_TAKES.get(m.map_name, {}):
            continue
        if team is not None and m.ct_team != team:
            continue
        need_on = 1 if m.exec_site in MAP_TAKES.get(m.map_name, {}) else DEFENSE_MIN_ON_SITE  # Ramp is held by 1-2 CTs
        if cts_on_site(m) < need_on:
            continue  # the Ts didn't execute into CTs: nothing was defended
        groups[(m.map_name, m.ct_team, m.exec_site)].append(rk)

    by_round: dict[tuple, list[UtilRecord]] = defaultdict(list)
    for rec in records:
        if rec.side == "CT":
            by_round[(rec.team, rec.demo, rec.round_no)].append(rec)

    out: list[Defense] = []
    for (map_name, tm, site), rkeys in groups.items():
        if len(rkeys) < min_support:
            continue
        rkeys = sorted(rkeys)
        cells: dict[tuple, list[UtilRecord]] = defaultdict(list)
        for demo, rno in rkeys:
            ex = round_meta[(demo, rno)].exec_time
            for rec in by_round.get((tm, demo, rno), []):
                t = rec.throw_time if rec.throw_time is not None else rec.time_in_round
                if t is not None and ex + REACT_FROM <= t <= ex + REACT_TO:
                    cells[(rec.type, rec.cell)].append(rec)
        need = max(2, math.ceil(len(rkeys) * REACT_MIN_SHARE))
        reactions = sorted(
            ((c, items) for c, items in cells.items()
             if len({(i.demo, i.round_no) for i in items}) >= need),
            key=lambda ci: -len({(i.demo, i.round_no) for i in ci[1]}),
        )
        metas = [round_meta[rk] for rk in rkeys]
        sites: dict[str, int] = defaultdict(int)
        for m in metas:
            sites[m.site or "none"] += 1
        out.append(
            Defense(
                map_name=map_name, team=tm, side="CT", site=site,
                support=len(rkeys), demos=len({d for d, _ in rkeys}), rounds=rkeys,
                wins=sum(1 for m in metas if m.winner_team == tm),
                sites=dict(sites), pistol=sum(1 for m in metas if m.is_pistol),
                reactions=reactions,
            )
        )
    out.sort(key=lambda d: d.support, reverse=True)
    return out


@dataclass
class StackPattern:
    """Every CT stack a team played in one map area, across rounds.

    Unlike utility and strats there is no minimum support: a stack seen once
    is still reported, because a single stack is worth knowing about.
    """

    map_name: str
    team: str
    area: str  # "A", "B", "Outside", ...
    support: int  # distinct (demo, round) with a stack here
    demos: int
    rounds: list[tuple[str, int]]
    wins: int  # of those rounds, won by `team`
    sites: dict[str, int]  # where the bomb went in those rounds
    pistol: int
    buys: dict[str, int]  # CT buy ("eco", "half", "force", "full", "pistol") -> stacks
    phases: dict[str, int]  # "before exec" / "after exec" / "after plant" -> stacks
    # [((demo, round), StackEvent)], in round order
    instances: list[tuple[tuple[str, int], object]] = field(default_factory=list, repr=False)


def find_stacks(
    round_meta: dict[tuple[str, int], RoundMeta], team: Optional[str] = None
) -> list[StackPattern]:
    """Group a team's CT stacks by (map, area). Every stack is kept."""
    groups: dict[tuple, list] = defaultdict(list)
    for rk, m in sorted(round_meta.items()):
        if m.ct_team is None or (team is not None and m.ct_team != team):
            continue
        for ev in m.ct_stacks:
            groups[(m.map_name, m.ct_team, ev.area)].append((rk, ev))
    out: list[StackPattern] = []
    for (map_name, tm, area), inst in groups.items():
        rkeys = sorted({rk for rk, _ in inst})
        metas = [round_meta[rk] for rk in rkeys]
        sites: dict[str, int] = defaultdict(int)
        for m in metas:
            sites[m.site or "none"] += 1
        out.append(StackPattern(
            map_name=map_name, team=tm, area=area, support=len(rkeys),
            demos=len({d for d, _ in rkeys}), rounds=rkeys,
            wins=sum(1 for m in metas if m.winner_team == tm), sites=dict(sites),
            pistol=sum(1 for m in metas if m.is_pistol),
            buys=dict(Counter(round_meta[rk].economy.get("CT", {}).get("buy") or "unknown"
                              for rk, _ in inst)),
            phases=dict(Counter(ev.phase for _, ev in inst)),
            instances=inst,
        ))
    out.sort(key=lambda p: (p.support, p.demos), reverse=True)
    return out


# T takes: a take is TAKE_MIN_UTIL+ T grenades in one take zone in the first
# TAKE_WINDOW seconds of the round (see _find_takes), or the Ts control the zone
# with no utility (see _find_hold_takes). Grouped per team and area,
# no minimum support: every take is listed, like CT stacks.


@dataclass
class TakePattern:
    """Every T take of one map area, across rounds."""

    map_name: str
    team: str
    area: str  # the take zone name (e.g. "Ramp")
    support: int  # distinct (demo, round) with a take here
    demos: int
    rounds: list[tuple[str, int]]
    wins: int  # rounds won by `team`
    pistol: int
    # [((demo, round), TakeEvent)], in round order
    instances: list[tuple[tuple[str, int], object]] = field(default_factory=list, repr=False)


def find_takes(
    round_meta: dict[tuple[str, int], RoundMeta], team: Optional[str] = None
) -> list[TakePattern]:
    """Group a team's T takes by (map, area). Every take is kept."""
    groups: dict[tuple, list] = defaultdict(list)
    for rk, m in sorted(round_meta.items()):
        if m.t_team is None or (team is not None and m.t_team != team):
            continue
        for ev in m.takes:
            groups[(m.map_name, m.t_team, ev.area)].append((rk, ev))
    out: list[TakePattern] = []
    for (map_name, tm, area), inst in groups.items():
        rkeys = sorted({rk for rk, _ in inst})
        metas = [round_meta[rk] for rk in rkeys]
        out.append(TakePattern(
            map_name=map_name, team=tm, area=area, support=len(rkeys),
            demos=len({d for d, _ in rkeys}), rounds=rkeys,
            wins=sum(1 for m in metas if m.winner_team == tm),
            pistol=sum(1 for m in metas if m.is_pistol),
            instances=inst,
        ))
    out.sort(key=lambda p: (p.support, p.demos), reverse=True)
    return out


# Retake utility: CT utility thrown from RETAKE_UTIL_BEFORE seconds before a
# retake starts to its end. It "repeats" when it lands in the same cell in 2+
# retakes onto the site and at least REACT_MIN_SHARE of them.
RETAKE_UTIL_BEFORE = 3.0


@dataclass
class RetakePattern:
    """How a team plays after the bomb goes down on one site, across rounds.

    No minimum support: every retake (and every save) is kept, because
    retakes are rare and each one says something.
    """

    map_name: str
    team: str
    site: str  # "A" / "B"
    support: int  # rounds with a retake onto this site
    demos: int
    rounds: list[tuple[str, int]]  # the retake rounds
    wins: int  # retakes that ended in a defuse
    outcomes: dict[str, int]  # "defused" / "exploded" / "cts died" -> rounds
    odds: dict[str, int]  # "3v2" (CTs v Ts when it started) -> rounds
    entries: dict[str, int]  # raw callout the CTs came from -> CTs
    together: int  # retakes where 2+ CTs went in within RETAKE_TOGETHER seconds
    buys: dict[str, int]  # CT buy -> retakes
    saves: list[tuple[str, int]]  # planted rounds on this site where the CTs saved
    stacked: list[tuple[str, int]] = field(default_factory=list)  # held a CT stack instead
    instances: list[tuple[tuple[str, int], object]] = field(default_factory=list, repr=False)
    # Repeated CT utility during the retakes: [((type, cell), [UtilRecord])]
    utility: list[tuple[tuple, list[UtilRecord]]] = field(default_factory=list, repr=False)


def find_retakes(
    records: list[UtilRecord],
    round_meta: dict[tuple[str, int], RoundMeta],
    team: Optional[str] = None,
) -> list[RetakePattern]:
    """Group a team's post-plant CT rounds by bomb site: retakes and saves."""
    groups: dict[tuple, list] = defaultdict(list)
    saves: dict[tuple, list] = defaultdict(list)
    stacked: dict[tuple, list] = defaultdict(list)
    for rk, m in sorted(round_meta.items()):
        rt = m.retake
        if rt is None or m.ct_team is None or (team is not None and m.ct_team != team):
            continue
        key = (m.map_name, m.ct_team, rt.site)
        if rt.kind == "retake":
            groups[key].append((rk, rt))
        else:
            (stacked if rt.kind == "stack" else saves)[key].append(rk)
    by_round: dict[tuple, list[UtilRecord]] = defaultdict(list)
    for rec in records:
        if rec.side == "CT":
            by_round[(rec.team, rec.demo, rec.round_no)].append(rec)
    out: list[RetakePattern] = []
    for key in sorted(set(groups) | set(saves) | set(stacked)):
        map_name, tm, site = key
        inst = groups.get(key, [])
        cells: dict[tuple, list[UtilRecord]] = defaultdict(list)
        entries: Counter = Counter()
        for (demo, rno), rt in inst:
            for rec in by_round.get((tm, demo, rno), []):
                t = rec.throw_time if rec.throw_time is not None else rec.time_in_round
                if t is not None and rt.start_time - RETAKE_UTIL_BEFORE <= t <= rt.end_time:
                    cells[(rec.type, rec.cell)].append(rec)
            for c in rt.cts:
                if c["joined"] and c["entry"]:
                    entries[c["entry"]] += 1
        need = max(2, math.ceil(len(inst) * REACT_MIN_SHARE))
        utility = sorted(
            ((c, items) for c, items in cells.items()
             if len({(i.demo, i.round_no) for i in items}) >= need),
            key=lambda ci: -len({(i.demo, i.round_no) for i in ci[1]}),
        )
        rkeys = [rk for rk, _ in inst]
        out.append(RetakePattern(
            map_name=map_name, team=tm, site=site, support=len(inst),
            demos=len({d for d, _ in rkeys}), rounds=rkeys,
            wins=sum(1 for _, rt in inst if rt.outcome == "defused"),
            outcomes=dict(Counter(rt.outcome for _, rt in inst)),
            odds=dict(Counter(f"{rt.ct_alive}v{rt.t_alive}" for _, rt in inst)),
            entries=dict(entries.most_common()),
            together=sum(1 for _, rt in inst if rt.together),
            buys=dict(Counter(round_meta[rk].economy.get("CT", {}).get("buy") or "unknown" for rk in rkeys)),
            saves=saves.get(key, []), stacked=stacked.get(key, []), instances=inst, utility=utility,
        ))
    out.sort(key=lambda p: (p.support, len(p.saves) + len(p.stacked)), reverse=True)
    return out


def analyze(
    demo_paths: list[str],
    *,
    min_util_support: int = 3,
    min_strat_support: int = 2,
    sim_threshold: float = DEFAULT_SIM,
    cell_size: float = DEFAULT_CELL,
    z_size: float = DEFAULT_ZCELL,
    team: Optional[str] = None,
) -> dict:
    """End-to-end: parse the demos and return consistency findings."""
    results = parse_demos(demo_paths)
    records, round_meta = build_records(results, cell_size=cell_size, z_size=z_size)

    # Which teams appear, and in how many demos (the target team recurs most).
    team_demos: dict[str, set[str]] = defaultdict(set)
    for res in results:
        if res.summary:
            for clan in (res.summary.teams or {}):
                team_demos[clan].add(Path(res.summary.path).name)

    return {
        "results": results,
        "team_demos": {t: len(ds) for t, ds in team_demos.items()},
        "utility": consistent_utility(records, min_support=min_util_support, team=team),
        "strats": find_strats(
            records,
            round_meta,
            min_support=min_strat_support,
            sim_threshold=sim_threshold,
            team=team,
        ),
        "stacks": find_stacks(round_meta, team=team),
        "retakes": find_retakes(records, round_meta, team=team),
        "takes": find_takes(round_meta, team=team),
    }
