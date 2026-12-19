"""Core demo parsing: demoparser2 -> normalized round/event structures.

This module is deliberately defensive about column names. demoparser2's exact
event fields can vary between demo versions, so instead of hardcoding every
column we look up a value from a list of candidate names and skip gracefully
when a field is absent. Use ``inspect_demo`` (services/parser/inspect_demo.py)
to see the raw columns a given demo actually provides.
"""

from __future__ import annotations

import math
from collections import defaultdict
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from demoparser2 import DemoParser

# Game-event names we care about. We only parse the ones a demo actually has
# (intersected with list_game_events()).
UTIL_EVENTS: dict[str, str] = {
    # event name in demo -> normalized utility type
    "smokegrenade_detonate": "smoke",
    "flashbang_detonate": "flash",
    "hegrenade_detonate": "he",
    "inferno_startburn": "molotov",  # molotov/incendiary ignition
    "decoy_started": "decoy",
    "decoy_detonate": "decoy",
}

ROUND_END_EVENT = "round_end"
ROUND_OFFICIALLY_ENDED_EVENT = "round_officially_ended"
FREEZE_END_EVENT = "round_freeze_end"
BOMB_PLANTED_EVENT = "bomb_planted"
DEATH_EVENT = "player_death"
BLIND_EVENT = "player_blind"
HURT_EVENT = "player_hurt"
SHOT_EVENT = "fire_bullets"  # has the eye origin and view angles (weapon_fire has neither)

# Candidate column names (demoparser2 varies these between versions / events).
X_COLS = ("x", "X")
Y_COLS = ("y", "Y")
Z_COLS = ("z", "Z")
TICK_COLS = ("tick",)
# Side codes used by Source engines: 2 = Terrorist, 3 = Counter-Terrorist.
SIDE_NAMES = {2: "T", 3: "CT"}

# The demo's bomb_planted `site` is a per-map engine entity id, not A/B. We map
# a plant to a letter by classifying its position against each map's two
# bombsite reference centroids (world Hammer units, X/Y/Z). Add a map by
# planting on each site in a demo and reading the centroids (see README).
# de_nuke verified from a real demo: A is the upper site, B the lower.
MAP_SITES: dict[str, dict[str, tuple[float, float, float]]] = {
    "de_nuke": {"A": (557.0, -861.0, -407.0), "B": (398.0, -936.0, -770.0)},
}

# Which part of the map each callout belongs to: names CT setups ("A stack",
# "B setup", ...) and decides what counts as one area for CT stack detection.
# Keys are the raw engine callouts (last_place_name). B includes Ramp and the
# lower level; Outside is the yard and the rooftops around it. Edit freely: a
# callout not listed is its own area. (services/viewer/places.py reuses this.)
MAP_AREAS: dict[str, dict[str, str]] = {
    "de_nuke": {
        **dict.fromkeys(
            ["BombsiteA", "Hut", "HutRoof", "Heaven", "Hell", "Rafters", "Squeaky",
             "Trophy", "Vending", "Lobby", "Mini", "Admin"], "A"),
        **dict.fromkeys(
            ["BombsiteB", "Ramp", "Secret", "Tunnels", "Vents", "Decon", "Observation",
             "Control", "LockerRoom"], "B"),
        **dict.fromkeys(["Outside", "Garage", "Silo", "Roof", "Crane", "Catwalk"], "Outside"),
        "CTSpawn": "CT spawn",
        "TSpawn": "T spawn",
    },
}


def area_of_place(map_name: Optional[str], place: Optional[str]) -> Optional[str]:
    """'A', 'B', 'Outside', ... for a raw callout; an unlisted callout is its own area."""
    if not place:
        return None
    if place in ("BombsiteA", "BombsiteB"):
        return place[-1]
    return MAP_AREAS.get(map_name or "", {}).get(place, place)


# Takes: T utility thrown to deny a map area to the CTs. A zone is
# (x, y, radius_xy, z_min, z_max): a point inside the circle (and within the
# height band) is "in" the zone. de_nuke's Ramp.
MAP_TAKES: dict[str, dict[str, tuple[float, float, float, float, float]]] = {
    "de_nuke": {"Ramp": (655.0, 240.0, 450.0, -660.0, -330.0)},
}
TAKE_MIN_UTIL = 2     # T grenades landing in the zone to count as an attempt
TAKE_WINDOW = 45.0    # seconds after freeze end: a take is an early-round action
TAKE_HOLD_TS = 2      # living Ts in the zone with no CT in it
TAKE_HOLD_SECONDS = 5.0  # that long in a row = the Ts control the zone


def take_zone_of(map_name: Optional[str], x: float, y: float, z: float) -> Optional[str]:
    """The zone name whose circle holds (x, y, z), or None."""
    for zone, (zx, zy, radius, z_min, z_max) in MAP_TAKES.get(map_name or "", {}).items():
        if z_min <= z <= z_max and math.hypot(x - zx, y - zy) <= radius:
            return zone
    return None


def _pick(row: pd.Series, candidates: tuple[str, ...]) -> Any:
    """Return the first present, non-null value among candidate column names."""
    for name in candidates:
        if name in row and pd.notna(row[name]):
            return row[name]
    return None


def _has_cols(df: Optional[pd.DataFrame]) -> bool:
    return df is not None and not df.empty


@dataclass
class UtilEvent:
    type: str
    tick: Optional[int]
    time_in_round: Optional[float]
    thrower: Optional[str]
    thrower_steamid: Optional[str]
    x: Optional[float]
    y: Optional[float]
    z: Optional[float]
    # Throw details, from the grenade projectile matched to this event.
    throw_tick: Optional[int] = None
    throw_time: Optional[float] = None  # seconds after freeze time ended
    throw_pos: Optional[list[float]] = None  # thrower's feet [x, y, z] at release
    trajectory: list[list[float]] = field(default_factory=list)  # [[x, y, z], ...] in flight
    # Flashes only: everyone it blinded, longest first:
    # {name, steamid, duration (s), who: "enemy" | "team" | "self"}
    blinded: list[dict[str, Any]] = field(default_factory=list)
    # Smokes and fires: when the cloud faded / the fire went out (smokegrenade_expired,
    # inferno_expire), e.g. early when an HE clears a smoke or a smoke puts out a fire.
    end_tick: Optional[int] = None
    end_time: Optional[float] = None
    # Smokes: "T"/"CT" side of the player who bought it (original owner) at release; None if unknown.
    owner_side: Optional[str] = None
    # Fires: "incendiary" | "molotov" (weapon in hand at release); None if unknown.
    fire_kind: Optional[str] = None


# Events that end a lingering grenade, by util type (matched on entityid).
EXPIRE_EVENTS = {"smoke": "smokegrenade_expired", "molotov": "inferno_expire"}

# Round replay sampling (parse_demo(..., replay=True)): every player's
# position, view direction, health and weapon REPLAY_HZ times per second,
# from freeze end to REPLAY_TAIL seconds after the round ended.
REPLAY_HZ = 4
REPLAY_TAIL = 3.0


# Projectile entity classes from parse_grenades(), by our util type.
PROJECTILE_TYPES = {
    "smoke": "CSmokeGrenadeProjectile",
    "flash": "CFlashbangProjectile",
    "he": "CHEGrenadeProjectile",
    "molotov": "CMolotovProjectile",  # molotov and incendiary share this class
    "decoy": "CDecoyProjectile",
}
MAX_PATH_POINTS = 48


@dataclass
class _Flight:
    kind: str
    steamid: str
    ticks: Any  # numpy int array
    xyz: Any  # numpy (n, 3) array


def _load_flights(parser: DemoParser) -> dict[int, list[_Flight]]:
    """Projectile paths keyed by grenade entity id, in flight order.

    The engine recycles entity ids, so one id can cover several grenades over a
    match: each id's rows are split into separate flights at gaps in the ticks.
    """
    try:
        g = parser.parse_grenades()
    except Exception:
        return {}
    if g is None or g.empty:
        return {}
    g = g[g["grenade_type"].astype(str).str.endswith("Projectile")].dropna(subset=["x", "y", "z"])
    flights: dict[int, list[_Flight]] = {}
    for eid, grp in g.groupby("grenade_entity_id"):
        grp = grp.sort_values("tick")
        ticks = grp["tick"].to_numpy(dtype=int)
        xyz = grp[["x", "y", "z"]].to_numpy(dtype=float)
        kinds = grp["grenade_type"].astype(str).to_numpy()
        sids = grp["steamid"].astype(str).to_numpy()
        cuts = [0, *(i + 1 for i in range(len(ticks) - 1) if ticks[i + 1] - ticks[i] > 8), len(ticks)]
        flights[int(eid)] = [
            _Flight(kind=kinds[a], steamid=sids[a], ticks=ticks[a:b], xyz=xyz[a:b])
            for a, b in zip(cuts, cuts[1:])
        ]
    return flights


def _load_blinds(parser: DemoParser) -> dict[tuple[int, int], list[dict[str, Any]]]:
    """player_blind rows grouped by (flash entity id, tick), longest blind first."""
    try:
        df = parser.parse_event(BLIND_EVENT, player=["team_num"])
    except Exception:  # noqa: BLE001
        return {}
    if df is None or df.empty or "entityid" not in df:
        return {}
    out: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for _, row in df.iterrows():
        ent, tick, dur = row.get("entityid"), row.get("tick"), _as_float(row.get("blind_duration"))
        if ent is None or pd.isna(ent) or tick is None or dur is None:
            continue
        victim, thrower = _steamid_of(row, "user"), _steamid_of(row, "attacker")
        if victim is not None and victim == thrower:
            who = "self"
        else:
            vt, at = _pick(row, ("user_team_num",)), _pick(row, ("attacker_team_num",))
            who = "team" if (vt is not None and vt == at) else "enemy"
        out.setdefault((int(ent), int(tick)), []).append(
            {"name": _name_of(row, "user"), "steamid": victim, "duration": round(dur, 2), "who": who}
        )
    for lst in out.values():
        lst.sort(key=lambda b: -b["duration"])
    return out


def _match_flight(
    flights: dict[int, list[_Flight]], entity_id: Any, util_type: str, steamid: Optional[str],
    tick: Optional[int], pos: tuple[Optional[float], Optional[float], Optional[float]],
) -> Optional[tuple[_Flight, int]]:
    """Find the projectile for a util event. Returns (flight, index of its last point).

    Smoke/flash/HE events carry the projectile's entity id. Molotov fires
    (inferno_startburn) carry the fire's id instead, so those fall back to the
    same thrower's projectile whose flight ended closest in time and space.
    """
    want = PROJECTILE_TYPES.get(util_type)
    f = None
    if entity_id is not None and pd.notna(entity_id) and tick is not None:
        for cand in flights.get(int(entity_id), []):
            # the flight that was in the air at (or just before) the event tick
            if cand.kind == want and cand.ticks[0] <= tick <= cand.ticks[-1] + 64:
                f = cand
                break
    if f is None:
        if tick is None or steamid is None:
            return None
        best = None
        for cand in (c for lst in flights.values() for c in lst):
            if cand.kind != want or cand.steamid != steamid:
                continue
            gap = tick - int(cand.ticks[-1])
            if -16 <= gap <= 64:  # flight ends at (or just before) the event
                d = gap
                if None not in pos:
                    end = cand.xyz[-1]
                    d += ((end[0] - pos[0]) ** 2 + (end[1] - pos[1]) ** 2) ** 0.5 / 50.0
                if best is None or d < best[0]:
                    best = (d, cand)
        if best is None:
            return None
        f = best[1]
    # Smokes keep their entity after landing: cut the path at the event tick.
    last = len(f.ticks) - 1
    if tick is not None:
        last = max(0, int((f.ticks <= tick).sum()) - 1)
    return f, last


def _downsample(xyz, last: int) -> list[list[float]]:
    pts = xyz[: last + 1]
    if len(pts) > MAX_PATH_POINTS:
        step = (len(pts) - 1) / (MAX_PATH_POINTS - 1)
        pts = pts[[round(i * step) for i in range(MAX_PATH_POINTS)]]
    return [[round(float(a), 1) for a in p] for p in pts]


@dataclass
class KillEvent:
    tick: Optional[int]
    time_in_round: Optional[float]
    attacker: Optional[str]
    attacker_side: Optional[str]
    victim: Optional[str]
    victim_side: Optional[str]
    weapon: Optional[str]
    headshot: Optional[bool]
    noscope: Optional[bool] = None
    thrusmoke: Optional[bool] = None
    attacker_blind: Optional[bool] = None
    penetrated: Optional[bool] = None
    attacker_in_air: Optional[bool] = None
    dominated: Optional[bool] = None
    revenge: Optional[bool] = None


@dataclass
class HurtEvent:
    """One player_hurt: damage from anything (guns, fire, HE, the bomb, falling)."""
    tick: Optional[int]
    time_in_round: Optional[float]
    victim: Optional[str]
    attacker: Optional[str]  # None for world damage (falling, the bomb)
    weapon: Optional[str]  # "ak47", "inferno", "hegrenade", "planted_c4", "" (fall), ...
    damage: int  # health taken
    health: int  # health left after the hit
    hitgroup: Optional[str]


@dataclass
class ShotEvent:
    """One gunshot (fire_bullets): where the shooter's eye was and where they aimed.

    Knives, grenades and the bomb are left out. ``hit`` is the player this
    shot damaged (a player_hurt from the same shooter within a tick), if any.
    """
    tick: int
    time_in_round: Optional[float]
    shooter: Optional[str]
    weapon_id: int  # item definition index
    x: float  # eye position
    y: float
    z: float
    feet_z: float  # for picking the map level (Nuke)
    yaw: float
    pitch: float
    hit: Optional[str] = None


# fire_bullets item definition indexes that are not guns: knives (42, 59, 500+),
# grenades (43-48), the bomb (49) and the healthshot (57).
_NOT_GUNS = {42, 43, 44, 45, 46, 47, 48, 49, 57, 59}


@dataclass
class BombEvent:
    tick: Optional[int]
    time_in_round: Optional[float]
    planter: Optional[str]
    site: Optional[str]  # "A"/"B" when the map is known, else the raw site id as a string
    site_raw: Optional[Any]  # raw engine entity id from the event
    x: Optional[float]
    y: Optional[float]
    z: Optional[float]


@dataclass
class TakeEvent:
    """A T-side take of a zone: TAKE_MIN_UTIL+ T grenades in it, or the Ts
    control it (see _find_hold_takes)."""
    area: str  # the zone name (e.g. "Ramp")
    time: float  # seconds after freeze end: the first qualifying grenade
    util: int  # count of qualifying grenades
    types: list[str]  # the util types thrown
    throwers: list[str]  # who threw them
    entered: bool  # a living T was in the zone within 10s of the take time
    held: bool  # the control rule passed (see _find_hold_takes)
    hold_start: Optional[float] = None  # seconds into the round the control run began
    hold_time: float = 0.0  # control run length, s
    holders: list[str] = field(default_factory=list)  # T names in the zone during the run
    ct_kills: int = 0  # CTs who died in the zone from freeze end to run end


@dataclass
class StackEvent:
    """CT players stacked in one area: STACK_MIN_PLAYERS+ living CTs in the
    same map area (MAP_AREAS) for STACK_MIN_SECONDS+. See _find_stacks."""
    side: str  # "CT"
    area: str  # "A", "B", "Outside", ... (area_of_place)
    start_tick: int
    end_tick: int
    start_time: float  # seconds after freeze end
    end_time: float
    duration: float
    size: int  # most players in the area at once
    phase: str  # "before exec" | "after plant", by when the stack formed ("after exec" ones are dropped)
    # Who stacked (in the area for at least half the stack), where they stood
    # (median position, most common callout) and what they held when it formed:
    # {name, steamid, x, y, z, place, weapon, equip}
    players: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RetakeEvent:
    """What the CTs did after the bomb was planted (see _find_retakes).

    kind "retake": CTs went for the bomb and fought for it or tried to defuse.
    kind "stack": they held a CT stack after the plant and never went for it.
    kind "save": CTs were alive at the plant but didn't go for it. Rounds with
    no CT alive at the plant get no RetakeEvent.
    """
    site: str  # "A"/"B" (or the raw site id on unknown maps)
    kind: str  # "retake" | "stack" | "save"
    outcome: str  # "defused" | "exploded" | "cts died" | "unknown"
    plant_time: float  # seconds after freeze end
    start_time: Optional[float]  # first CT going for the bomb or defuse attempt; None otherwise
    end_time: float  # defuse, explosion or round end
    time_left: Optional[float]  # bomb seconds left when the retake started
    ct_alive: int  # CTs alive when the retake started (at the plant for a save)
    t_alive: int  # Ts alive then
    together: Optional[bool]  # 2+ CTs went for it within RETAKE_TOGETHER seconds
    # Every CT alive at the plant: {name, steamid, joined (went for the bomb),
    # commit (s, when they went) | None, arrive (s, reached the site) | None,
    # entry (raw callout they were in when they went) | None, x, y, z, place
    # (where they were when the retake started, or at the plant for a save),
    # died (s) | None, dist (units from the bomb at the plant), closest (units),
    # stacked (part of a CT stack after the plant),
    # path [[x, y, z], ...] (plant to death / end, STACK_HZ a second)}
    cts: list[dict[str, Any]] = field(default_factory=list)
    # bomb_begindefuse after the plant: {name, time (first), last (latest start),
    # taps (starts folded together: fakes / re-tries), kit, done (this one defused it)}
    defuses: list[dict[str, Any]] = field(default_factory=list)
    kills: int = 0  # Ts killed by CTs during the retake
    deaths: int = 0  # CTs killed by Ts during it
    stack_area: Optional[str] = None  # area of a CT stack held after the plant, if any


@dataclass
class RoundInfo:
    round_no: int  # match round number (1-based, after warmup rounds are dropped)
    raw_round_no: int  # position in the raw demo (includes knife/restart)
    freeze_end_tick: Optional[int]
    end_tick: Optional[int]
    winner_side: Optional[str]
    reason: Optional[Any]
    is_pistol: bool
    bomb: Optional[BombEvent]
    util: list[UtilEvent] = field(default_factory=list)
    kills: list[KillEvent] = field(default_factory=list)
    damage: list[HurtEvent] = field(default_factory=list)
    # Gunshots, only with parse_demo(..., replay=True) (there are thousands).
    shots: list[ShotEvent] = field(default_factory=list, repr=False)
    # Team identity (clan names), resolved per round so the half-swap is handled.
    winner_team: Optional[str] = None
    t_team: Optional[str] = None
    ct_team: Optional[str] = None
    # The T side's main exec this round (see _exec_moments) and where the
    # living CT players stood at that moment.
    exec_tick: Optional[int] = None
    exec_time: Optional[float] = None
    exec_kind: Optional[str] = None  # "utility" (T util burst) or "plant" (fallback)
    exec_site: Optional[str] = None  # "A"/"B": site planted, else where the exec utility landed
    # {name, steamid, x, y, z, place}; place = the engine callout (last_place_name, e.g. "Ramp").
    # CTs already dead at the exec are included with dead=True and x/y/z/place
    # where they died, plus died (seconds into the round), killer and weapon.
    ct_positions: list[dict[str, Any]] = field(default_factory=list)
    # Every living player PROFILE_AT seconds into the round: where they play
    # and what they bought. {name, steamid, side, x, y, z, place, weapon}
    player_samples: list[dict[str, Any]] = field(default_factory=list)
    # Each side's buy this round, "T"/"CT" -> {buy: "pistol"|"eco"|"half"|"force"|"full",
    # equip (avg equipment value per player), spent (team $ spent this round),
    # money (team $ before buying), share (spent / money), primaries, players}.
    # See _team_economy.
    economy: dict[str, dict[str, Any]] = field(default_factory=dict)
    # CT stacks this round (see _find_stacks), in order.
    ct_stacks: list[StackEvent] = field(default_factory=list)
    # T-side takes this round (see _find_takes), in order.
    takes: list[TakeEvent] = field(default_factory=list)
    # What the CTs did after the plant (see _find_retakes); None with no plant
    # or no CT alive at it.
    retake: Optional[RetakeEvent] = None
    # Bomb outcome after a plant (seconds after freeze end), when the demo has it.
    defuse_time: Optional[float] = None
    explode_time: Optional[float] = None
    # Only with parse_demo(..., replay=True): the whole round sampled for the
    # 2D replay, see _replay_frames.
    replay: Optional[dict[str, Any]] = field(default=None, repr=False)


@dataclass
class DemoSummary:
    path: str
    map_name: Optional[str]
    tickrate: float
    header: dict[str, Any]
    available_events: list[str]
    total_rounds: int
    rounds: list[RoundInfo]
    teams: dict[str, list[str]] = field(default_factory=dict)  # clan name -> player names

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def counts(self) -> dict[str, int]:
        util = sum(len(r.util) for r in self.rounds)
        kills = sum(len(r.kills) for r in self.rounds)
        plants = sum(1 for r in self.rounds if r.bomb is not None)
        pistols = sum(1 for r in self.rounds if r.is_pistol)
        return {
            "rounds": len(self.rounds),
            "pistol_rounds": pistols,
            "util_events": util,
            "kills": kills,
            "bomb_plants": plants,
        }


def _safe_parse_event(parser: DemoParser, name: str) -> Optional[pd.DataFrame]:
    try:
        df = parser.parse_event(name)
    except Exception:
        return None
    if df is None or len(df) == 0:
        return None
    return df


def _tickrate_from_header(header: dict[str, Any]) -> float:
    for key in ("tickrate", "tick_rate", "playback_tickrate"):
        val = header.get(key)
        if val:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    # CS2 demos are typically recorded at 64 tick regardless of server rate.
    return 64.0


def _time_in_round(tick: Optional[int], freeze_end: Optional[int], tickrate: float) -> Optional[float]:
    if tick is None or freeze_end is None or tickrate <= 0:
        return None
    return round(max(0.0, (float(tick) - float(freeze_end)) / tickrate), 2)


def _name_of(row: pd.Series, who: str) -> Optional[str]:
    return _pick(row, (f"{who}_name", who))


def _steamid_of(row: pd.Series, who: str) -> Optional[str]:
    val = _pick(row, (f"{who}_steamid", f"{who}_steamid64", f"{who}_xuid"))
    return str(val) if val is not None else None


def _side_of(row: pd.Series, who: str) -> Optional[str]:
    code = _pick(row, (f"{who}_team_num", f"{who}_team"))
    try:
        return SIDE_NAMES.get(int(code)) if code is not None else None
    except (TypeError, ValueError):
        return None


def parse_demo(demo_path: str | Path, skip_warmup: int = 2, replay: bool = False) -> DemoSummary:
    """Parse a .dem into a normalized, JSON-serializable summary.

    ``skip_warmup`` drops the first N raw rounds before numbering the match.
    On Faceit these are round 1 (knife round) and round 2 (server restart), so
    the default is 2 and match round 1 is the real first pistol round.

    ``replay=True`` also samples every round for the viewer's 2D replay
    (RoundInfo.replay). It is off by default: it adds a large tick query and a
    lot of data the text summary doesn't need.
    """
    path = Path(demo_path)
    if not path.exists():
        raise FileNotFoundError(f"Demo not found: {path}")

    parser = DemoParser(str(path))

    header = parser.parse_header() or {}
    tickrate = _tickrate_from_header(header)
    map_name = header.get("map_name") or header.get("map")

    try:
        available_events = sorted(parser.list_game_events())
    except Exception:
        available_events = []

    # --- Round skeleton ---
    # round_freeze_end fires exactly once per round (including the knife round
    # and the post-knife restart), so it is the reliable per-round anchor. Each
    # round spans [this freeze_end, next freeze_end). round_end carries the
    # winner ('T'/'CT' as a STRING) and reason; we match it into a round by
    # tick window rather than by position, because round_end has fewer rows
    # (a junk round-0 row, and no row for the restart). round_officially_ended
    # has duplicate ticks and is only a fallback for the end tick.
    freeze_df = _safe_parse_event(parser, FREEZE_END_EVENT)
    end_df = _safe_parse_event(parser, ROUND_END_EVENT)
    off_df = _safe_parse_event(parser, ROUND_OFFICIALLY_ENDED_EVENT)

    freeze_ticks: list[int] = []
    if _has_cols(freeze_df):
        freeze_ticks = sorted(int(t) for t in freeze_df["tick"].tolist())

    # Authoritative round conclusions: drop the junk row (tick 0 / null winner).
    end_records: list[dict[str, Any]] = []
    if _has_cols(end_df):
        for _, row in end_df.iterrows():
            tick = _pick(row, TICK_COLS)
            winner = _pick(row, ("winner",))
            if tick is None or int(tick) <= 0 or winner is None:
                continue
            end_records.append(
                {"tick": int(tick), "winner": str(winner), "reason": _pick(row, ("reason",))}
            )
    end_records.sort(key=lambda r: r["tick"])

    off_ticks: list[int] = []
    if _has_cols(off_df):
        off_ticks = sorted({int(t) for t in off_df["tick"].tolist()})

    rounds: list[RoundInfo] = []
    n = len(freeze_ticks)
    for i in range(n):
        start = freeze_ticks[i]
        nxt = freeze_ticks[i + 1] if i + 1 < n else None
        hi = nxt if nxt is not None else float("inf")

        rec = next((r for r in end_records if start <= r["tick"] < hi), None)
        if rec is not None:
            end_tick = rec["tick"]
            winner_side = rec["winner"]  # already 'T' / 'CT'
            reason = rec["reason"]
        else:
            off_in = [t for t in off_ticks if start <= t < hi]
            end_tick = off_in[0] if off_in else nxt
            winner_side = None
            reason = None

        rounds.append(
            RoundInfo(
                round_no=0,  # assigned after warmup rounds are dropped
                raw_round_no=i + 1,
                freeze_end_tick=start,
                end_tick=end_tick,
                winner_side=winner_side,
                reason=reason,
                is_pistol=False,  # assigned after renumbering
                bomb=None,
            )
        )

    # Helper: map an arbitrary tick to a round index (by freeze/end boundaries).
    def round_index_for_tick(tick: Optional[int]) -> Optional[int]:
        if tick is None or not rounds:
            return None
        for idx, r in enumerate(rounds):
            start = r.freeze_end_tick if r.freeze_end_tick is not None else -1
            stop = r.end_tick if r.end_tick is not None else float("inf")
            if start <= tick <= stop:
                return idx
        # Fallback: nearest round whose start precedes the tick.
        candidates = [idx for idx, r in enumerate(rounds)
                      if r.freeze_end_tick is not None and r.freeze_end_tick <= tick]
        return candidates[-1] if candidates else None

    # --- Utility events (with the projectile's flight path + thrower position) ---
    flights = _load_flights(parser)
    blinds = _load_blinds(parser)
    expires = _load_expires(parser, available_events)
    need_pos: list[tuple[UtilEvent, str]] = []  # events still needing the thrower's feet position
    for ev_name, util_type in UTIL_EVENTS.items():
        if available_events and ev_name not in available_events:
            continue
        df = _safe_parse_event(parser, ev_name)
        if not _has_cols(df):
            continue
        for _, row in df.iterrows():
            tick = _pick(row, TICK_COLS)
            tick = int(tick) if tick is not None else None
            idx = round_index_for_tick(tick)
            if idx is None:
                continue
            r = rounds[idx]
            ev = UtilEvent(
                type=util_type,
                tick=tick,
                time_in_round=_time_in_round(tick, r.freeze_end_tick, tickrate),
                thrower=_name_of(row, "user"),
                thrower_steamid=_steamid_of(row, "user"),
                x=_as_float(_pick(row, X_COLS)),
                y=_as_float(_pick(row, Y_COLS)),
                z=_as_float(_pick(row, Z_COLS)),
            )
            match = _match_flight(
                flights, _pick(row, ("entityid", "entity_id")), util_type,
                ev.thrower_steamid, tick, (ev.x, ev.y, ev.z),
            )
            if match is not None:
                f, last = match
                ev.throw_tick = int(f.ticks[0])
                ev.throw_time = _time_in_round(ev.throw_tick, r.freeze_end_tick, tickrate)
                ev.trajectory = _downsample(f.xyz, last)
                if ev.thrower_steamid:
                    need_pos.append((ev, ev.thrower_steamid))
            if util_type == "flash" and tick is not None:
                ent = _pick(row, ("entityid", "entity_id"))
                if ent is not None:
                    # player_blind fires on the detonation tick (allow a tick of slack)
                    ev.blinded = next(
                        (blinds[(int(ent), t)] for t in (tick, tick + 1, tick - 1) if (int(ent), t) in blinds), []
                    )
            if util_type in expires and tick is not None:
                ent = _pick(row, ("entityid", "entity_id"))
                if ent is not None:
                    later = [t for t in expires[util_type].get(int(ent), []) if t >= tick]
                    if later:
                        ev.end_tick = later[0]
                        ev.end_time = _time_in_round(ev.end_tick, r.freeze_end_tick, tickrate)
            r.util.append(ev)

    # Thrower's feet position at release: one batched tick query for all throws.
    if need_pos:
        try:
            pos_df = parser.parse_ticks(["X", "Y", "Z"], ticks=sorted({e.throw_tick for e, _ in need_pos}))
            lookup = {
                (int(t), str(s)): [round(float(x), 1), round(float(y), 1), round(float(z), 1)]
                for t, s, x, y, z in pos_df[["tick", "steamid", "X", "Y", "Z"]].itertuples(index=False)
            }
        except Exception:
            lookup = {}
        for ev, sid in need_pos:
            ev.throw_pos = lookup.get((ev.throw_tick, str(sid)))
            if ev.throw_pos is None and ev.trajectory:
                ev.throw_pos = list(ev.trajectory[0])  # fall back to the release point

    # Smoke colour follows the original owner (buyer): sample the thrower just before release.
    # Fires also carry which grenade it was (incendiary vs molotov), same batched query.
    held = [(e, sid) for e, sid in need_pos if e.type in ("smoke", "molotov") and e.throw_tick is not None]
    if held:
        back = (1, 4, 16, 32)
        try:
            own_df = parser.parse_ticks(
                ["active_weapon_original_owner", "active_weapon_name", "team_num"],
                ticks=sorted({e.throw_tick - d for e, _ in held for d in back if e.throw_tick - d > 0}))
            rows = {(int(t), str(s)): (str(o) if o is not None else None, str(w), tn)
                    for t, s, o, w, tn in own_df[["tick", "steamid", "active_weapon_original_owner",
                                                  "active_weapon_name", "team_num"]].itertuples(index=False)}
        except Exception:
            rows = {}
        for ev, sid in held:
            for d in back:
                hit = rows.get((ev.throw_tick - d, str(sid)))
                if not hit:
                    continue
                wname = hit[1].lower()
                if ev.type == "smoke":
                    if "smoke" in wname and hit[0] and hit[0] not in ("nan", "None", "0"):
                        owner = rows.get((ev.throw_tick - d, hit[0]))
                        tn = owner[2] if owner else None
                        ev.owner_side = "T" if tn == 2 else "CT" if tn == 3 else None
                        break
                elif "incend" in wname:
                    ev.fire_kind = "incendiary"
                    break
                elif "molotov" in wname:
                    ev.fire_kind = "molotov"
                    break

    # --- Bomb plants (with A/B classification by plant position) ---
    if not available_events or BOMB_PLANTED_EVENT in available_events:
        df = _safe_parse_event(parser, BOMB_PLANTED_EVENT)
        if _has_cols(df):
            plant_rows = [
                {
                    "tick": int(_pick(row, TICK_COLS)),
                    "site_raw": _pick(row, ("site",)),
                    "planter": _name_of(row, "user"),
                    "steamid": _steamid_of(row, "user"),
                }
                for _, row in df.iterrows()
                if _pick(row, TICK_COLS) is not None
            ]
            # One batched tick lookup for every planter position, then classify.
            positions = _plant_positions(parser, plant_rows)
            site_labels = _label_sites(positions, plant_rows, map_name)

            for p in plant_rows:
                idx = round_index_for_tick(p["tick"])
                if idx is None:
                    continue
                r = rounds[idx]
                pos = positions.get((p["tick"], p["steamid"]))
                r.bomb = BombEvent(
                    tick=p["tick"],
                    time_in_round=_time_in_round(p["tick"], r.freeze_end_tick, tickrate),
                    planter=p["planter"],
                    site=site_labels.get(p["site_raw"], str(p["site_raw"])),
                    site_raw=p["site_raw"],
                    x=pos[0] if pos else None,
                    y=pos[1] if pos else None,
                    z=pos[2] if pos else None,
                )

    # --- Bomb defused / exploded ---
    for ev_name, attr in (("bomb_defused", "defuse_time"), ("bomb_exploded", "explode_time")):
        if available_events and ev_name not in available_events:
            continue
        df = _safe_parse_event(parser, ev_name)
        if not _has_cols(df):
            continue
        for _, row in df.iterrows():
            tick = _pick(row, TICK_COLS)
            idx = round_index_for_tick(int(tick)) if tick is not None else None
            if idx is not None:
                r = rounds[idx]
                setattr(r, attr, _time_in_round(int(tick), r.freeze_end_tick, tickrate))

    # --- Kills ---
    if not available_events or DEATH_EVENT in available_events:
        df = _safe_parse_event(parser, DEATH_EVENT)
        if _has_cols(df):
            for _, row in df.iterrows():
                tick = _pick(row, TICK_COLS)
                tick = int(tick) if tick is not None else None
                idx = round_index_for_tick(tick)
                if idx is None:
                    continue
                r = rounds[idx]
                r.kills.append(
                    KillEvent(
                        tick=tick,
                        time_in_round=_time_in_round(tick, r.freeze_end_tick, tickrate),
                        attacker=_name_of(row, "attacker"),
                        attacker_side=_side_of(row, "attacker"),
                        victim=_name_of(row, "user"),
                        victim_side=_side_of(row, "user"),
                        weapon=_pick(row, ("weapon",)),
                        headshot=_as_bool(_pick(row, ("headshot",))),
                        noscope=_as_bool(_pick(row, ("noscope",))),
                        thrusmoke=_as_bool(_pick(row, ("thrusmoke",))),
                        attacker_blind=_as_bool(_pick(row, ("attackerblind",))),
                        penetrated=_as_bool(_pick(row, ("penetrated",))),
                        attacker_in_air=_as_bool(_pick(row, ("attackerinair",))),
                        dominated=_as_bool(_pick(row, ("dominated",))),
                        revenge=_as_bool(_pick(row, ("revenge",))),
                    )
                )

    # --- Damage (player_hurt) ---
    if not available_events or HURT_EVENT in available_events:
        df = _safe_parse_event(parser, HURT_EVENT)
        if _has_cols(df):
            for _, row in df.iterrows():
                tick = _pick(row, TICK_COLS)
                tick = int(tick) if tick is not None else None
                idx = round_index_for_tick(tick)
                if idx is None:
                    continue
                r = rounds[idx]
                dmg = _as_float(_pick(row, ("dmg_health",))) or 0.0
                hp = _as_float(_pick(row, ("health",)))
                if dmg <= 0 and hp is None:
                    continue
                w = _pick(row, ("weapon",))
                r.damage.append(HurtEvent(
                    tick=tick,
                    time_in_round=_time_in_round(tick, r.freeze_end_tick, tickrate),
                    victim=_name_of(row, "user"),
                    attacker=_name_of(row, "attacker"),
                    weapon=str(w) if w is not None else "",
                    damage=int(dmg),
                    health=int(hp) if hp is not None else 0,
                    hitgroup=_pick(row, ("hitgroup",)),
                ))

    # --- Gunshots (fire_bullets), for the replay's tracers ---
    if replay and (not available_events or SHOT_EVENT in available_events):
        df = _safe_parse_event(parser, SHOT_EVENT)
        if _has_cols(df):
            # (shooter steamid, tick) -> victim name, from gun damage
            hurt_by: dict[tuple[str, int], str] = {}
            hdf = _safe_parse_event(parser, HURT_EVENT)
            if _has_cols(hdf):
                for _, row in hdf.iterrows():
                    sid, tick = _steamid_of(row, "attacker"), _pick(row, TICK_COLS)
                    if sid and tick is not None:
                        hurt_by.setdefault((sid, int(tick)), _name_of(row, "user"))
            for _, row in df.iterrows():
                tick, wid = _pick(row, TICK_COLS), _pick(row, ("item_def_index",))
                if tick is None or wid is None or pd.isna(wid):
                    continue
                wid = int(wid)
                if wid in _NOT_GUNS or wid >= 500:
                    continue
                vals = [_as_float(_pick(row, (c,))) for c in
                        ("origin_x", "origin_y", "origin_z", "ent_origin_z", "angles_y", "angles_x")]
                if None in vals:
                    continue
                tick = int(tick)
                idx = round_index_for_tick(tick)
                if idx is None:
                    continue
                r = rounds[idx]
                sid = _steamid_of(row, "user")
                hit = next((hurt_by[(sid, t)] for t in (tick, tick + 1, tick - 1) if (sid, t) in hurt_by), None)
                x, y, z, fz, yaw, pitch = vals
                r.shots.append(ShotEvent(
                    tick=tick, time_in_round=_time_in_round(tick, r.freeze_end_tick, tickrate),
                    shooter=_name_of(row, "user"), weapon_id=wid,
                    x=round(x, 1), y=round(y, 1), z=round(z, 1), feet_z=round(fz, 1),
                    yaw=round(yaw, 1), pitch=round(pitch, 1), hit=hit,
                ))

    # Drop warmup rounds (knife + restart on Faceit) and number the real match.
    kept = rounds[skip_warmup:] if skip_warmup < len(rounds) else []
    total_match = len(kept)
    for j, r in enumerate(kept):
        r.round_no = j + 1
        r.is_pistol = _is_pistol_round(r.round_no, total_match)

    # Resolve team (clan) names and the winning team for each kept round.
    teams = _resolve_teams(parser, kept)
    _exec_moments(parser, kept, tickrate, map_name)
    _sample_players(parser, kept, tickrate)
    _team_economy(parser, kept, tickrate)
    sampled = _sample_frames(parser, kept, tickrate)
    _find_hold_takes(kept, map_name, sampled)
    _find_stacks(parser, kept, tickrate, map_name, sampled)
    _find_retakes(parser, kept, tickrate, map_name, sampled, available_events)
    if replay:
        _replay_frames(parser, kept, tickrate)

    return DemoSummary(
        path=str(path),
        map_name=map_name,
        tickrate=tickrate,
        header=header,
        available_events=available_events,
        total_rounds=total_match,
        rounds=kept,
        teams=teams,
    )


def find_demo_files(path: str | Path, recursive: bool = False) -> list[Path]:
    """Return .dem files for a path that may be a single file or a directory.

    A single .dem path returns just that file. A directory returns its .dem
    files (recursively with ``recursive=True``), sorted for stable ordering.
    """
    p = Path(path)
    if p.is_file():
        return [p]
    if p.is_dir():
        pattern = "**/*.dem" if recursive else "*.dem"
        return sorted(f for f in p.glob(pattern) if f.is_file())
    raise FileNotFoundError(f"Not a file or directory: {p}")


@dataclass
class DemoResult:
    """Outcome of parsing one demo in a batch: a summary, or an error string."""

    path: str
    summary: Optional[DemoSummary]
    error: Optional[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "summary": self.summary.to_dict() if self.summary else None,
            "error": self.error,
        }


def parse_demos(
    paths: list[str | Path], skip_warmup: int = 2, replay: bool = False
) -> list[DemoResult]:
    """Parse several demos sequentially, capturing per-file errors.

    One demo that fails to parse does not abort the batch; its error is recorded
    in the returned ``DemoResult`` and the rest continue.
    """
    results: list[DemoResult] = []
    for path in paths:
        try:
            summary = parse_demo(path, skip_warmup=skip_warmup, replay=replay)
            results.append(DemoResult(path=str(path), summary=summary, error=None))
        except Exception as exc:  # noqa: BLE001 - want to keep going on any failure
            results.append(DemoResult(path=str(path), summary=None, error=str(exc)))
    return results


def _is_pistol_round(round_no: int, total_rounds: int) -> bool:
    """Pistol rounds are the first round of each half.

    Faceit CS2 is MR12 (first & second half pistols at rounds 1 and 13). We also
    accept the MR15 second-half pistol (round 16) so older demos still flag it.
    Overtime pistols are not detected here (analysis phase can refine this).
    """
    if round_no == 1:
        return True
    if round_no == 13:  # MR12 second half
        return True
    if round_no == 16 and total_rounds > 24:  # MR15 second half
        return True
    return False


def _as_float(val: Any) -> Optional[float]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _as_bool(val: Any) -> Optional[bool]:
    if val is None:
        return None
    try:
        return bool(val)
    except (TypeError, ValueError):
        return None


def _mode(values: list[Any]) -> Optional[Any]:
    vals = [v for v in values if v is not None and (not isinstance(v, float) or pd.notna(v))]
    if not vals:
        return None
    try:
        return statistics.mode(vals)
    except statistics.StatisticsError:
        return vals[0]


def _resolve_teams(parser: DemoParser, rounds: list["RoundInfo"]) -> dict[str, list[str]]:
    """Fill winner_team / t_team / ct_team per round and return clan rosters.

    Samples team_num (2=T, 3=CT) and team_clan_name at each round's freeze tick.
    Clan names are stable all match while sides swap at half, so sampling per
    round gives the correct side->team mapping for every round.
    """
    ticks = sorted({r.freeze_end_tick for r in rounds if r.freeze_end_tick is not None})
    if not ticks:
        return {}
    try:
        df = parser.parse_ticks(["team_num", "team_clan_name"], ticks=ticks)
    except Exception:  # noqa: BLE001
        return {}

    # Per tick, the clan name on each side (mode over that side's players).
    per_tick_side: dict[int, dict[int, Optional[str]]] = {}
    # Clan -> set of player names, for the roster listing.
    rosters: dict[str, set[str]] = {}
    for tick, grp in df.groupby("tick"):
        side_clan: dict[int, Optional[str]] = {}
        for team_num, tgrp in grp.groupby("team_num"):
            if int(team_num) not in (2, 3):
                continue
            clan = _mode([c for c in tgrp["team_clan_name"].tolist()])
            side_clan[int(team_num)] = clan
            if clan:
                rosters.setdefault(str(clan), set()).update(
                    str(n) for n in tgrp["name"].tolist() if n is not None
                )
        per_tick_side[int(tick)] = side_clan

    for r in rounds:
        mapping = per_tick_side.get(r.freeze_end_tick or -1, {})
        r.t_team = mapping.get(2)
        r.ct_team = mapping.get(3)
        if r.winner_side == "T":
            r.winner_team = r.t_team
        elif r.winner_side == "CT":
            r.winner_team = r.ct_team

    return {clan: sorted(names) for clan, names in rosters.items()}


# The T exec is a chain of T utility pops, each within EXEC_GAP seconds of the
# last. On a planted round it is the chain that leads into the plant (ending at
# most EXEC_BEFORE_PLANT seconds before it), which skips early-round default
# utility. On an unplanted round it is the biggest chain (>= EXEC_MIN_UTIL
# grenades, ties go to the later one) starting at least EXEC_EARLIEST seconds
# into the round, since the first few seconds are default utility. The exec moment is the chain's first
# pop, when the CTs are still holding their setup.
EXEC_GAP = 5.0
EXEC_BEFORE_PLANT = 15.0
EXEC_MIN_UTIL = 3
EXEC_EARLIEST = 15.0
EXEC_SITE_RANGE = 1800.0  # unplanted execs: utility this close to a site counts as hitting it


def _find_takes(
    rounds: list["RoundInfo"],
    map_name: Optional[str],
    tickrate: float,
    side_of: dict,
) -> None:
    """Fill r.takes for each round: T-side area grabs.

    A take is TAKE_MIN_UTIL+ T grenades landing in the same take zone within
    TAKE_WINDOW seconds of freeze end. No extra tick queries: it reuses the
    same T-util filter as _exec_moments.
    """
    for r in rounds:
        t_util = [
            u for u in r.util
            if u.tick is not None and u.thrower_steamid
            and side_of.get((r.freeze_end_tick, str(u.thrower_steamid))) == 2
        ]
        by_zone: dict[str, list[UtilEvent]] = {}
        for u in t_util:
            if u.time_in_round is None or u.time_in_round > TAKE_WINDOW:
                continue
            if None in (u.x, u.y, u.z):
                continue
            zone = take_zone_of(map_name, u.x, u.y, u.z)
            if zone is not None:
                by_zone.setdefault(zone, []).append(u)
        takes: list[TakeEvent] = []
        for zone, utils in by_zone.items():
            if len(utils) < TAKE_MIN_UTIL:
                continue
            utils.sort(key=lambda u: u.time_in_round)
            takes.append(TakeEvent(
                area=zone,
                time=utils[0].time_in_round,
                util=len(utils),
                types=sorted({u.type for u in utils}),
                throwers=sorted({u.thrower for u in utils if u.thrower}),
                entered=False,
                held=False,
            ))
        r.takes = takes


def _find_hold_takes(
    rounds: list["RoundInfo"],
    map_name: Optional[str],
    sampled: tuple[dict[int, list[dict[str, tuple]]], float],
) -> None:
    """Fill takes that are control-based instead of util-based.

    Control = 2+ living Ts in the zone and no living CT in it, for
    TAKE_HOLD_SECONDS+ in a row, the run starting within TAKE_WINDOW, and a
    CT stood in the zone earlier that round (so it was taken from the CTs,
    not just walked into). No extra tick queries: reuses the frames from
    _sample_frames. Also fills `entered` on util takes.
    """
    by_round, dt = sampled
    if not by_round or not dt:
        return
    zones = MAP_TAKES.get(map_name or "", {})
    for r in rounds:
        fr = by_round.get(id(r), [])
        if not fr:
            continue
        for zone in zones:
            frames_ts: list[list[str]] = []
            frames_cts: list[list[str]] = []
            for fr_ in fr:
                ts, cts = [], []
                for sid, (name, side, x, y, z, place) in fr_.items():
                    if take_zone_of(map_name, x, y, z) != zone:
                        continue
                    if side == "T":
                        ts.append(name)
                    elif side == "CT":
                        cts.append(sid)
                frames_ts.append(ts)
                frames_cts.append(cts)
            ct_seen = next((i for i, c in enumerate(frames_cts) if c), None)
            ct_deaths = [
                i for i in range(1, len(fr))
                for sid, (name, side, x, y, z, place) in fr[i - 1].items()
                if side == "CT"
                and take_zone_of(map_name, x, y, z) == zone
                and sid not in fr[i]
            ]
            runs: list[tuple[int, int]] = []
            i = 0
            while i < len(frames_ts):
                if len(frames_ts[i]) >= TAKE_HOLD_TS and not frames_cts[i]:
                    j = i
                    while (j + 1 < len(frames_ts)
                           and len(frames_ts[j + 1]) >= TAKE_HOLD_TS
                           and not frames_cts[j + 1]):
                        j += 1
                    runs.append((i, j))
                    i = j + 1
                else:
                    i += 1
            for i0, i1 in runs:
                if (i1 - i0) * dt < TAKE_HOLD_SECONDS:
                    continue
                if i0 * dt > TAKE_WINDOW:
                    continue
                if ct_seen is None or ct_seen >= i0:
                    continue
                hold_start = i0 * dt
                hold_time = (i1 - i0) * dt
                holders = sorted({n for i in range(i0, i1 + 1) for n in frames_ts[i]})
                ct_kills = sum(1 for d in ct_deaths if d <= i1)
                existing = next((t for t in r.takes if t.area == zone), None)
                if existing is not None:
                    existing.held = True
                    existing.entered = True
                    existing.hold_start = hold_start
                    existing.hold_time = hold_time
                    existing.holders = holders
                    existing.ct_kills = ct_kills
                else:
                    r.takes.append(TakeEvent(
                        area=zone,
                        time=hold_start,
                        util=0,
                        types=[],
                        throwers=[],
                        entered=True,
                        held=True,
                        hold_start=hold_start,
                        hold_time=hold_time,
                        holders=holders,
                        ct_kills=ct_kills,
                    ))
                break  # first kept run only
        # util takes without control: a living T in the zone within 10s of the take time
        for t in r.takes:
            if t.held or t.util <= 0:
                continue
            for i, fr_ in enumerate(fr):
                if t.time <= i * dt <= t.time + 10.0:
                    if any(side == "T" and take_zone_of(map_name, x, y, z) == t.area
                           for sid, (name, side, x, y, z, place) in fr_.items()):
                        t.entered = True
                        break
        r.takes.sort(key=lambda t: t.time)


def _exec_moments(
    parser: DemoParser, rounds: list["RoundInfo"], tickrate: float, map_name: Optional[str] = None
) -> None:
    """Fill exec_tick/exec_time/exec_kind and ct_positions for each round.

    Rounds with no T utility burst fall back to the bomb plant; rounds with
    neither get no exec. Two batched tick queries: one for who was on which
    side (at freeze end), one for every CT's position at every exec tick.
    """
    freeze = sorted({r.freeze_end_tick for r in rounds if r.freeze_end_tick is not None})
    if not freeze:
        return
    try:
        sides = parser.parse_ticks(["team_num"], ticks=freeze)
        side_of = {(int(t), str(s)): int(n) for t, s, n in sides[["tick", "steamid", "team_num"]].itertuples(index=False)}
    except Exception:  # noqa: BLE001
        return

    gap, lead = EXEC_GAP * tickrate, EXEC_BEFORE_PLANT * tickrate
    sites = MAP_SITES.get(map_name or "")
    for r in rounds:
        t_util = [
            u for u in r.util
            if u.tick is not None and u.thrower_steamid
            and side_of.get((r.freeze_end_tick, str(u.thrower_steamid))) == 2
        ]
        _find_takes([r], map_name, tickrate, side_of)
        ticks = sorted(u.tick for u in t_util)
        chosen: Optional[list[int]] = None
        chains: list[list[int]] = []
        for t in ticks:
            if chains and t - chains[-1][-1] <= gap:
                chains[-1].append(t)
            else:
                chains.append([t])
        plant = r.bomb.tick if r.bomb is not None else None
        if plant is not None:
            lead_in = [c for c in chains if c[0] <= plant and plant - lead <= c[-1]]
            if lead_in:
                chosen = lead_in[-1]
                r.exec_tick, r.exec_kind = chosen[0], "utility"
            else:
                r.exec_tick, r.exec_kind = plant, "plant"
        else:
            start = (r.freeze_end_tick or 0) + EXEC_EARLIEST * tickrate
            big = [c for c in chains if len(c) >= EXEC_MIN_UTIL and c[0] >= start]
            if big:
                chosen = max(big, key=lambda c: (len(c), c[0]))
                r.exec_tick = chosen[0]
                r.exec_kind = "utility"
        if r.exec_tick is not None:
            r.exec_time = _time_in_round(r.exec_tick, r.freeze_end_tick, tickrate)
        # Which site the exec hit: where the bomb went, else the take zone the
        # exec utility landed in, else the site nearest the median landing of
        # the exec's utility (if it is near either site).
        if r.exec_tick is not None:
            if r.bomb is not None and r.bomb.site in ("A", "B"):
                r.exec_site = r.bomb.site
            elif chosen:
                lands = [(u.x, u.y, u.z) for u in t_util
                         if u.tick in set(chosen) and None not in (u.x, u.y, u.z)]
                if lands:
                    c = tuple(statistics.median(p[i] for p in lands) for i in range(3))
                    zone = take_zone_of(map_name, c[0], c[1], c[2])
                    if zone is not None:
                        r.exec_site = zone
                    elif sites:
                        site = min(sites, key=lambda k: math.dist(c, sites[k]))
                        if math.dist(c, sites[site]) <= EXEC_SITE_RANGE:
                            r.exec_site = site

    exec_ticks = sorted({r.exec_tick for r in rounds if r.exec_tick is not None})
    if not exec_ticks:
        return
    try:
        pos = parser.parse_ticks(["X", "Y", "Z", "team_num", "is_alive", "last_place_name"], ticks=exec_ticks)
    except Exception:  # noqa: BLE001
        return
    # Where and when each player died: (steamid) -> [(tick, row)], for CTs
    # who are already dead at the exec.
    deaths: dict[str, list[tuple[int, Any]]] = {}
    try:
        ddf = parser.parse_event(DEATH_EVENT, player=["X", "Y", "Z", "last_place_name"])
        for _, d in ddf.iterrows():
            sid = _steamid_of(d, "user")
            if sid is not None and _pick(d, TICK_COLS) is not None:
                deaths.setdefault(sid, []).append((int(_pick(d, TICK_COLS)), d))
    except Exception:  # noqa: BLE001
        pass
    freeze_of = {r.exec_tick: r.freeze_end_tick for r in rounds if r.exec_tick is not None}

    by_tick: dict[int, list[dict[str, Any]]] = {}
    for row in pos.itertuples(index=False):
        if int(row.team_num) != 3:
            continue
        if not bool(row.is_alive):
            start = freeze_of.get(int(row.tick)) or 0
            hit = [d for t, d in deaths.get(str(row.steamid), []) if start <= t <= int(row.tick)]
            if not hit:
                continue  # not in this round (e.g. disconnected) — nothing to show
            d = hit[-1]
            dx, dy, dz = (_as_float(d.get(c)) for c in ("user_X", "user_Y", "user_Z"))
            if None in (dx, dy, dz):
                continue
            by_tick.setdefault(int(row.tick), []).append(
                {"name": row.name, "steamid": str(row.steamid), "dead": True,
                 "x": round(dx, 1), "y": round(dy, 1), "z": round(dz, 1),
                 "place": str(d.get("user_last_place_name") or "") or None,
                 "died": _time_in_round(int(d["tick"]), start, tickrate),
                 "killer": _name_of(d, "attacker"), "weapon": d.get("weapon")}
            )
            continue
        x, y, z = _as_float(row.X), _as_float(row.Y), _as_float(row.Z)
        if None in (x, y, z):
            continue
        by_tick.setdefault(int(row.tick), []).append(
            {"name": row.name, "steamid": str(row.steamid),
             "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
             "place": str(row.last_place_name or "") or None}
        )
    for r in rounds:
        if r.exec_tick is not None:
            r.ct_positions = by_tick.get(r.exec_tick, [])


# Player profiles: sample everyone this far into the round (setups are taken,
# buys are in hand).
PROFILE_AT = 20.0
PRIMARY_WEAPONS = {
    "AK-47", "M4A4", "M4A1-S", "FAMAS", "Galil AR", "AUG", "SG 553", "AWP", "SSG 08",
    "SCAR-20", "G3SG1", "MAC-10", "MP9", "MP7", "MP5-SD", "UMP-45", "P90", "PP-Bizon",
    "Nova", "XM1014", "Sawed-Off", "MAG-7", "M249", "Negev",
}
PISTOLS = {
    "Glock-18", "USP-S", "P2000", "P250", "Five-SeveN", "Tec-9", "CZ75-Auto",
    "Desert Eagle", "Dual Berettas", "R8 Revolver",
}


def _main_weapon(inventory: Any) -> Optional[str]:
    """The gun a player is playing with: their primary, else their pistol."""
    if inventory is None or isinstance(inventory, (str, float)):
        return None
    items = [str(i) for i in inventory]
    for i in items:
        if i in PRIMARY_WEAPONS:
            return i
    for i in items:
        if i in PISTOLS:
            return i
    return None


def _sample_players(parser: DemoParser, rounds: list["RoundInfo"], tickrate: float) -> None:
    """Fill player_samples: each living player's spot and weapon PROFILE_AT in."""
    want: dict[int, "RoundInfo"] = {}
    for r in rounds:
        if r.freeze_end_tick is None:
            continue
        t = int(r.freeze_end_tick + PROFILE_AT * tickrate)
        if r.end_tick is not None and t > r.end_tick:
            continue  # round already over
        want[t] = r
    if not want:
        return
    try:
        df = parser.parse_ticks(
            ["X", "Y", "Z", "team_num", "is_alive", "last_place_name", "inventory"], ticks=sorted(want)
        )
    except Exception:  # noqa: BLE001
        return
    for row in df.itertuples(index=False):
        r = want.get(int(row.tick))
        side = SIDE_NAMES.get(int(row.team_num)) if pd.notna(row.team_num) else None
        if r is None or side is None or not bool(row.is_alive):
            continue
        x, y, z = _as_float(row.X), _as_float(row.Y), _as_float(row.Z)
        if None in (x, y, z):
            continue
        r.player_samples.append(
            {"name": row.name, "steamid": str(row.steamid), "side": side,
             "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
             "place": str(row.last_place_name or "") or None,
             "weapon": _main_weapon(row.inventory)}
        )


# --- Team economy -------------------------------------------------------------
# Each side's buy is read a few times during buy time (seconds after freeze
# end): money spent is cumulative, and the best equipment value per player is
# kept (grenades thrown later lower it). Classification, per team:
#   pistol: the team had pistol-round money (at most PISTOL_MONEY a player).
#           Read from the money, not RoundInfo.is_pistol: that flag is wrong in
#           overtime and when a demo's warmup isn't the usual two rounds. The
#           loss bonus never leaves a whole team this poor in any other round.
#   full:   average equipment value >= FULL_BUY_EQUIP (rifles, armour, utility)
#   eco:    average equipment < ECO_EQUIP and either at most ECO_MAX_PRIMARIES
#           players with a primary gun (bad guns) or under ECO_MAX_SHARE of
#           their money spent (next to nothing put into the round)
#   force:  spent >= FORCE_SPEND_SHARE of the money they had: everything on one round
#   half:   the rest: a partial buy, about half of what a force would spend
BUY_SAMPLE_AT = (0.05, 10.0, 20.0)
FULL_BUY_EQUIP = 3800
PISTOL_MONEY = 1000
ECO_EQUIP = 2000
ECO_MAX_PRIMARIES = 1
ECO_MAX_SHARE = 0.25
FORCE_SPEND_SHARE = 0.6


def _classify_buy(money: float, equip: float, share: float, primaries: int) -> str:
    """money and equip are per player, share is spent / money."""
    if money <= PISTOL_MONEY:
        return "pistol"
    if equip >= FULL_BUY_EQUIP:
        return "full"
    if equip < ECO_EQUIP and (primaries <= ECO_MAX_PRIMARIES or share < ECO_MAX_SHARE):
        return "eco"
    if share >= FORCE_SPEND_SHARE:
        return "force"
    return "half"


def _team_economy(parser: DemoParser, rounds: list["RoundInfo"], tickrate: float) -> None:
    """Fill RoundInfo.economy for both sides from one batched tick query."""
    want: dict[int, "RoundInfo"] = {}
    for r in rounds:
        if r.freeze_end_tick is None:
            continue
        for sec in BUY_SAMPLE_AT:
            t = int(r.freeze_end_tick + max(1, sec * tickrate))
            if r.end_tick is None or t <= r.end_tick:
                want[t] = r
    if not want:
        return
    try:
        df = parser.parse_ticks(
            ["team_num", "balance", "cash_spent_this_round", "current_equip_value", "inventory"],
            ticks=sorted(want),
        )
    except Exception:  # noqa: BLE001
        return
    # (round, steamid) -> {side, equip (max), spent / balance (latest), primary}
    per: dict[tuple[int, str], dict[str, Any]] = {}
    for row in df.sort_values("tick").itertuples(index=False):
        r = want.get(int(row.tick))
        side = SIDE_NAMES.get(int(row.team_num)) if pd.notna(row.team_num) else None
        if r is None or side is None:
            continue
        p = per.setdefault((id(r), str(row.steamid)), {"r": r, "side": side, "equip": 0, "primary": False})
        p["side"] = side
        p["equip"] = max(p["equip"], int(_as_float(row.current_equip_value) or 0))
        p["spent"] = int(_as_float(row.cash_spent_this_round) or 0)
        p["balance"] = int(_as_float(row.balance) or 0)
        inv = row.inventory if isinstance(row.inventory, (list, tuple)) else (
            list(row.inventory) if row.inventory is not None and not isinstance(row.inventory, float) else [])
        if any(str(i) in PRIMARY_WEAPONS for i in inv):
            p["primary"] = True
    teams: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for (rid, _), p in per.items():
        teams.setdefault((rid, p["side"]), []).append(p)
    for (rid, side), ps in teams.items():
        r = ps[0]["r"]
        spent = sum(p.get("spent", 0) for p in ps)
        money = spent + sum(p.get("balance", 0) for p in ps)
        equip = sum(p["equip"] for p in ps) / len(ps)
        share = spent / money if money else 0.0
        primaries = sum(1 for p in ps if p["primary"])
        r.economy[side] = {
            "buy": _classify_buy(money / len(ps), equip, share, primaries),
            "equip": int(round(equip)), "spent": spent, "money": money,
            "share": round(share, 2), "primaries": primaries, "players": len(ps),
        }


# --- CT stacks --------------------------------------------------------------------
# A stack is STACK_MIN_PLAYERS or more living CTs in the same map area
# (MAP_AREAS: A, B, Outside, ...) for at least STACK_MIN_SECONDS. Positions are
# sampled STACK_HZ times a second; a dip below the minimum shorter than
# STACK_GAP seconds (someone stepping over a callout line) doesn't break it.
# Spawn areas are ignored: everyone starts there. A stack is voided by T contact
# inside STACK_CONTACT_WINDOW (see _stack_contacted). A stack must form before
# the T exec; groups that form after it are defenses (rotations) and are dropped.
STACK_HZ = 2
STACK_MIN_PLAYERS = 4
STACK_MIN_SECONDS = 10.0
STACK_GAP = 2.0
STACK_IGNORE_AREAS = {"CT spawn", "T spawn"}
STACK_CONTACT_WINDOW = 45.0  # seconds into the round; T contact before this voids a stack
STACK_CONTACT_UTIL_RANGE = 500.0  # units: T flash/he/molotov landing this close to a stacker is contact


def _sample_frames(
    parser: DemoParser, rounds: list["RoundInfo"], tickrate: float
) -> tuple[dict[int, list[dict[str, tuple]]], float]:
    """Every living player STACK_HZ times a second, freeze end to round end.

    One batched tick query. Returns ({id(round): [frame, ...]}, dt) where a
    frame is {steamid: (name, side, x, y, z, raw place)} and frame i is i*dt
    seconds after freeze end. Shared by _find_stacks and _find_retakes.
    """
    step = max(1, int(round(tickrate / STACK_HZ)))
    dt = step / tickrate
    tick_round: dict[int, tuple["RoundInfo", int]] = {}
    out: dict[int, list[dict[str, tuple]]] = {}
    for r in rounds:
        if r.freeze_end_tick is None:
            continue
        stop = r.end_tick if r.end_tick is not None else r.freeze_end_tick + int(115 * tickrate)
        ticks = range(r.freeze_end_tick, stop + 1, step)
        for i, t in enumerate(ticks):
            tick_round[t] = (r, i)
        out[id(r)] = [{} for _ in ticks]
    if not tick_round:
        return {}, dt
    try:
        df = parser.parse_ticks(
            ["X", "Y", "Z", "team_num", "is_alive", "last_place_name"], ticks=sorted(tick_round)
        )
    except Exception:  # noqa: BLE001
        return {}, dt
    for row in df.itertuples(index=False):
        hit = tick_round.get(int(row.tick))
        side = SIDE_NAMES.get(int(row.team_num)) if pd.notna(row.team_num) else None
        if hit is None or side is None or not bool(row.is_alive):
            continue
        x, y, z = _as_float(row.X), _as_float(row.Y), _as_float(row.Z)
        if None in (x, y, z):
            continue
        r, i = hit
        place = row.last_place_name if isinstance(row.last_place_name, str) else ""
        out[id(r)][i][str(row.steamid)] = (row.name, side, x, y, z, place)
    return out, dt


def _stack_contacted(r: "RoundInfo", t_names: set[str], t_sids: set[str],
                     start: float, end: float, players: list[dict]) -> bool:
    """True when Ts shot or threw utility at the stackers inside the first
    STACK_CONTACT_WINDOW seconds, during [start, end] of the stack."""
    hi = min(end, STACK_CONTACT_WINDOW)
    if start >= STACK_CONTACT_WINDOW or hi < start:
        return False
    names = {p["name"] for p in players}
    for d in r.damage:  # any T damage to a stacker (guns, HE, fire)
        if (d.time_in_round is not None and start <= d.time_in_round <= hi
                and d.victim in names and d.attacker in t_names):
            return True
    for k in r.kills:  # a stacker killed by a T
        if (k.time_in_round is not None and start <= k.time_in_round <= hi
                and k.victim in names and k.attacker in t_names):
            return True
    for u in r.util:  # T flash / HE / molotov landing near a stacker
        if (u.type in ("flash", "he", "molotov") and u.thrower_steamid in t_sids
                and u.time_in_round is not None and start <= u.time_in_round <= hi
                and None not in (u.x, u.y, u.z)
                and any(math.dist((u.x, u.y, u.z), (p["x"], p["y"], p["z"])) <= STACK_CONTACT_UTIL_RANGE
                        for p in players)):
            return True
    return False


def _find_stacks(
    parser: DemoParser, rounds: list["RoundInfo"], tickrate: float, map_name: Optional[str],
    sampled: tuple[dict[int, list[dict[str, tuple]]], float],
) -> None:
    """Fill RoundInfo.ct_stacks. Run after _exec_moments (phase uses the exec).

    Uses the frames from _sample_frames, then one batched tick query for the
    stackers' guns and equipment value when each stack formed.
    """
    by_round, dt = sampled
    step = max(1, int(round(tickrate / STACK_HZ)))
    # round -> frame -> area -> [(steamid, name, x, y, z, place)]
    frames: dict[int, dict[int, dict[str, list[tuple]]]] = {}
    for r in rounds:
        for i, fr in enumerate(by_round.get(id(r), [])):
            for sid, (name, side, x, y, z, place) in fr.items():
                if side != "CT":
                    continue
                area = area_of_place(map_name, place)
                if area is None or area in STACK_IGNORE_AREAS:
                    continue
                frames.setdefault(id(r), {}).setdefault(i, {}).setdefault(area, []).append(
                    (sid, name, x, y, z, place))

    gap = int(round(STACK_GAP / dt))
    found: list[tuple["RoundInfo", StackEvent]] = []
    for r in rounds:
        fr = frames.get(id(r))
        if not fr:
            continue
        t_frames = by_round.get(id(r), [])
        t_names = {v[0] for f in t_frames for v in f.values() if v[1] == "T"}
        t_sids = {s for f in t_frames for s, v in f.items() if v[1] == "T"}
        stacked: dict[str, list[int]] = {}
        for i, areas in fr.items():
            for area, ps in areas.items():
                if len(ps) >= STACK_MIN_PLAYERS:
                    stacked.setdefault(area, []).append(i)
        for area, idxs in stacked.items():
            runs: list[list[int]] = []
            for i in sorted(idxs):
                if runs and i - runs[-1][-1] <= gap + 1:
                    runs[-1].append(i)
                else:
                    runs.append([i])
            for run in runs:
                if (run[-1] - run[0]) * dt < STACK_MIN_SECONDS:
                    continue
                seen: dict[str, list[tuple]] = {}
                for i in run:
                    for p in fr[i][area]:
                        seen.setdefault(p[0], []).append(p)
                players = []
                for sid, ps in seen.items():
                    if len(ps) * 2 < len(run):
                        continue  # passed through, not part of the stack
                    players.append({
                        "name": ps[0][1], "steamid": sid,
                        "x": round(statistics.median(p[2] for p in ps), 1),
                        "y": round(statistics.median(p[3] for p in ps), 1),
                        "z": round(statistics.median(p[4] for p in ps), 1),
                        "place": _mode([p[5] for p in ps]) or None,
                        "weapon": None, "equip": None,
                    })
                start_tick = r.freeze_end_tick + run[0] * step
                end_tick = r.freeze_end_tick + run[-1] * step
                st = _time_in_round(start_tick, r.freeze_end_tick, tickrate) or 0.0
                et = _time_in_round(end_tick, r.freeze_end_tick, tickrate) or st
                if _stack_contacted(r, t_names, t_sids, st, et, players):
                    continue
                plant = r.bomb.time_in_round if r.bomb is not None else None
                if plant is not None and st >= plant:
                    phase = "after plant"
                elif r.exec_time is not None and st >= r.exec_time:
                    phase = "after exec"
                else:
                    phase = "before exec"
                if phase == "after exec":
                    continue  # formed after the T exec: a rotation/defense, not a stack
                if r.exec_time is None and _stack_contacted(r, t_names, t_sids, 0.0, st, players):
                    continue  # no exec found, but Ts were already on them before it formed
                ev = StackEvent(
                    side="CT", area=area, start_tick=start_tick, end_tick=end_tick,
                    start_time=st,
                    end_time=et,
                    duration=round((run[-1] - run[0]) * dt, 1),
                    size=max(len(fr[i][area]) for i in run),
                    phase=phase,
                    players=sorted(players, key=lambda p: p["name"] or ""),
                )
                found.append((r, ev))
    if not found:
        return
    # What each stacker held when the stack formed (picked-up guns included).
    try:
        gear = parser.parse_ticks(["inventory", "current_equip_value"],
                                  ticks=sorted({ev.start_tick for _, ev in found}))
        held = {(int(t), str(s)): (inv, eq) for t, s, inv, eq in
                gear[["tick", "steamid", "inventory", "current_equip_value"]].itertuples(index=False)}
    except Exception:  # noqa: BLE001
        held = {}
    for r, ev in found:
        for p in ev.players:
            inv, eq = held.get((ev.start_tick, p["steamid"]), (None, None))
            p["weapon"] = _main_weapon(inv)
            p["equip"] = int(eq) if eq is not None and pd.notna(eq) else None
        r.ct_stacks.append(ev)
    for r in rounds:
        r.ct_stacks.sort(key=lambda e: e.start_tick)


# --- CT retakes -------------------------------------------------------------------
# After a plant, each CT alive at it "goes for the bomb" (commits) when they
# get RETAKE_CLOSE_IN units closer to it than they were at the plant, reach the
# site (its own callout, BombsiteA/B, or RETAKE_SITE_RANGE units of the bomb),
# or are killed by a T within RETAKE_FIGHT_RANGE of it. The round is a
# "retake" when a CT committed and there was a fight (a CT kill or a CT killed
# by a T after the plant), a defuse attempt or a defuse; otherwise the CTs
# "save" (gave the round up, hid, or died only to the bomb). The retake starts
# at the first commit or defuse attempt. CTs committing within
# RETAKE_TOGETHER seconds of each other went in together. Plants after the
# round already ended are skipped. Distances are 3D Hammer units.
#
# A CT stack is not a retake. While a CT is part of a CT stack (from its start,
# or the plant, to STACK_GAP after its end) moving around inside it or dying in
# it doesn't count; only stepping onto the site or starting a defuse does.
# Once the stack breaks up, "closer" is measured from where they were then.
# A death only counts when the CT had already closed in by RETAKE_CLOSE_IN / 2,
# and nothing counts once there's no time left to defuse with a kit
# (RETAKE_MIN_LEFT). A round where the CTs held a stack after the plant and
# never went for the bomb is kind "stack", not "save".
RETAKE_CLOSE_IN = 250.0
RETAKE_SITE_RANGE = 350.0
RETAKE_FIGHT_RANGE = 1000.0
RETAKE_TOGETHER = 5.0
BOMB_TIMER = 40.0
RETAKE_MIN_LEFT = 5.0  # a kit defuse
_WORLD_KILLS = {"planted_c4", "world", "worldent", "trigger_hurt", None, ""}


def _find_retakes(
    parser: DemoParser, rounds: list["RoundInfo"], tickrate: float, map_name: Optional[str],
    sampled: tuple[dict[int, list[dict[str, tuple]]], float], available_events: list[str],
) -> None:
    """Fill RoundInfo.retake for every planted round with a CT alive at the plant."""
    by_round, dt = sampled
    defuse_rows: list[tuple[int, Optional[str], bool]] = []
    if not available_events or "bomb_begindefuse" in available_events:
        df = _safe_parse_event(parser, "bomb_begindefuse")
        if _has_cols(df):
            for _, row in df.iterrows():
                tick = _pick(row, TICK_COLS)
                if tick is not None:
                    defuse_rows.append((int(tick), _name_of(row, "user"), bool(_as_bool(_pick(row, ("haskit",))))))
    for r in rounds:
        b, frames = r.bomb, by_round.get(id(r))
        if b is None or b.time_in_round is None or None in (b.x, b.y, b.z) or not frames:
            continue
        plant, bomb = b.time_in_round, (b.x, b.y, b.z)
        ends = [t for t in (r.defuse_time, r.explode_time,
                            _time_in_round(r.end_tick, r.freeze_end_tick, tickrate)) if t is not None]
        end = min(ends) if ends else plant + BOMB_TIMER
        if end <= plant:
            continue  # planted after the round was already over
        i0 = min(len(frames) - 1, int(math.ceil(plant / dt)))
        i1 = min(len(frames) - 1, int(end / dt))
        site_place = f"Bombsite{b.site}" if b.site in ("A", "B") else None

        def on_site(x, y, z, place):
            return (site_place is not None and place == site_place) or \
                math.dist((x, y, z), bomb) <= RETAKE_SITE_RANGE

        cts = {sid: v for sid, v in frames[i0].items() if v[1] == "CT"}
        if not cts:
            continue  # nobody left to retake
        sides = {v[0]: v[1] for fr in frames[i0:i1 + 1] for v in fr.values()}
        # Fights after the plant: (time, victim, killer was CT, victim was CT)
        fights = []
        for k in r.kills:
            if k.time_in_round is None or k.time_in_round < plant or k.time_in_round > end + 0.5:
                continue
            if (k.weapon or "") in _WORLD_KILLS or not k.attacker:
                continue
            vs = k.victim_side or sides.get(k.victim)
            as_ = k.attacker_side or sides.get(k.attacker)
            if vs and as_ and vs != as_:
                fights.append((k.time_in_round, k.victim, as_ == "CT", vs == "CT"))
        # CT stacks overlapping the post-plant time: steamid -> [(from, to)]
        stacked: dict[str, list[tuple[float, float]]] = defaultdict(list)
        stack_areas: list[str] = []
        for st in r.ct_stacks:
            if st.end_time + STACK_GAP < plant or st.start_time > end:
                continue
            stack_areas.append(st.area)
            for sp in st.players:
                if sp.get("steamid"):
                    stacked[str(sp["steamid"])].append((max(st.start_time, plant), st.end_time + STACK_GAP))
        last_go = plant + BOMB_TIMER - RETAKE_MIN_LEFT  # after this a defuse can't make it
        died_at: dict[str, float] = {}
        for k in r.kills:
            if k.victim and k.time_in_round is not None and k.time_in_round >= plant - 0.5:
                died_at.setdefault(k.victim, k.time_in_round)
        info: dict[str, dict[str, Any]] = {}
        for sid, (name, _, x, y, z, place) in cts.items():
            d0 = math.dist((x, y, z), bomb)
            c = {"name": name, "steamid": sid, "joined": False, "commit": None, "arrive": None,
                 "entry": None, "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
                 "place": place or None, "died": died_at.get(name), "dist": round(d0), "closest": round(d0),
                 "path": []}
            last_off = None if on_site(x, y, z, place) else (place or None)  # last callout off the site
            windows = stacked.get(str(sid), [])
            c["stacked"] = bool(windows)
            base, was_here, was_in = d0, on_site(x, y, z, place), False
            for i in range(i0, i1 + 1):
                t = round(i * dt, 2)
                v = frames[i].get(sid)
                if v is None or (c["died"] is not None and t > c["died"]):
                    continue
                _, _, px, py, pz, pl = v
                c["path"].append([round(px), round(py), round(pz)])
                d = math.dist((px, py, pz), bomb)
                c["closest"] = min(c["closest"], round(d))
                here = on_site(px, py, pz, pl)
                in_stack = any(a <= t <= z_ for a, z_ in windows)
                if was_in and not in_stack:
                    base = d  # the stack broke up: measure from here
                if c["commit"] is None and t <= last_go:
                    # In a stack only stepping onto the site counts (not being there already).
                    went = (here and not was_here) if in_stack else (here or d <= base - RETAKE_CLOSE_IN)
                    if went:
                        c["commit"], c["entry"] = t, (last_off if here else (pl or last_off))
                if not here and pl:
                    last_off = pl
                if here and c["arrive"] is None:
                    c["arrive"] = t
                was_here, was_in = here, in_stack
            if c["commit"] is None and c["died"] is not None and c["path"] and c["died"] <= last_go \
                    and not any(a <= c["died"] <= z_ for a, z_ in windows):
                last = c["path"][-1]
                d = math.dist(last, bomb)
                fought = any(f[1] == name and f[3] for f in fights)
                if fought and d <= RETAKE_FIGHT_RANGE and d <= base - RETAKE_CLOSE_IN / 2:
                    c["commit"] = c["died"]  # killed going for it
            c["joined"] = c["commit"] is not None
            info[sid] = c
        # Defuse attempts; one player's back-to-back attempts (taps, fakes) fold
        # into one with a tap count.
        defuses: list[dict[str, Any]] = []
        for tick, name, kit in sorted(defuse_rows):
            t = _time_in_round(tick, r.freeze_end_tick, tickrate)
            if t is None or not (plant <= t <= end + 0.5) or (r.end_tick is not None and tick > r.end_tick):
                continue
            if defuses and defuses[-1]["name"] == name:
                defuses[-1]["taps"] += 1
                defuses[-1]["last"] = t
            else:
                defuses.append({"name": name, "time": t, "last": t, "taps": 1, "kit": kit, "done": False})
        if r.defuse_time is not None and defuses:
            defuses[-1]["done"] = True
        commits = [c["commit"] for c in info.values() if c["commit"] is not None]
        is_retake = bool(commits) and bool(fights or defuses or r.defuse_time is not None)
        if defuses and not commits:
            is_retake = True  # a defuse attempt is going for it, whatever the positions said
        starts = commits + [d["time"] for d in defuses]
        start = max(plant, min(starts)) if is_retake else None
        if r.defuse_time is not None:
            outcome = "defused"
        elif r.explode_time is not None:
            outcome = "exploded"
        elif r.winner_side == "T":
            outcome = "cts died"
        else:
            outcome = "unknown"
        at = start if start is not None else plant
        alive_at = frames[min(len(frames) - 1, int(round(at / dt)))]
        for sid, c in info.items():
            v = alive_at.get(sid)
            if v is not None:  # where they were when the retake started (the plant for a save)
                c["x"], c["y"], c["z"], c["place"] = round(v[2], 1), round(v[3], 1), round(v[4], 1), v[5] or None
            if not is_retake:
                c["joined"], c["commit"], c["entry"] = False, None, None
        kills = sum(1 for f in fights if f[2] and start is not None and f[0] >= start - 1)
        deaths = sum(1 for f in fights if f[3] and start is not None and f[0] >= start - 1)
        r.retake = RetakeEvent(
            site=b.site or "?",
            kind="retake" if is_retake else ("stack" if stack_areas else "save"), outcome=outcome,
            stack_area=stack_areas[0] if stack_areas else None,
            plant_time=plant, start_time=start, end_time=round(end, 2),
            time_left=round(BOMB_TIMER - (start - plant), 1) if start is not None else None,
            ct_alive=sum(1 for v in alive_at.values() if v[1] == "CT"),
            t_alive=sum(1 for v in alive_at.values() if v[1] == "T"),
            together=(max(commits) - min(commits) <= RETAKE_TOGETHER)
            if is_retake and len(commits) >= 2 else None,
            cts=sorted(info.values(), key=lambda c: (c["commit"] is None, c["commit"] or 0, c["name"] or "")),
            defuses=defuses, kills=kills, deaths=deaths,
        )


def _load_expires(parser: DemoParser, available_events: list[str]) -> dict[str, dict[int, list[int]]]:
    """Expiry ticks of lingering grenades: util type -> entityid -> sorted ticks."""
    out: dict[str, dict[int, list[int]]] = {}
    for util_type, ev_name in EXPIRE_EVENTS.items():
        if available_events and ev_name not in available_events:
            continue
        df = _safe_parse_event(parser, ev_name)
        if not _has_cols(df) or "entityid" not in df:
            continue
        by_ent: dict[int, list[int]] = {}
        for ent, tick in df[["entityid", "tick"]].itertuples(index=False):
            if pd.notna(ent) and pd.notna(tick):
                by_ent.setdefault(int(ent), []).append(int(tick))
        out[util_type] = {k: sorted(v) for k, v in by_ent.items()}
    return out


def _replay_frames(parser: DemoParser, rounds: list["RoundInfo"], tickrate: float) -> None:
    """Fill RoundInfo.replay: the whole round sampled for the 2D replay.

    One batched tick query over every round. Per round:
    {"dt": seconds per frame, "n": frames, "end": round end (s),
     "players": [{name, steamid, side, pos: [[x, y, z, yaw], ...] (one per
       frame, None before the player shows up), hp: [...], wpn: [...]}]}
    Frame i is i*dt seconds after freeze end. A dead player's position stays
    where they died.
    """
    step = max(1, int(round(tickrate / REPLAY_HZ)))
    tick_round: dict[int, tuple["RoundInfo", int]] = {}
    nframes: dict[int, int] = {}
    for r in rounds:
        if r.freeze_end_tick is None:
            continue
        stop = r.end_tick if r.end_tick is not None else r.freeze_end_tick + int(115 * tickrate)
        stop += int(REPLAY_TAIL * tickrate)
        ticks = range(r.freeze_end_tick, stop + 1, step)
        for i, t in enumerate(ticks):
            tick_round[t] = (r, i)
        nframes[id(r)] = len(ticks)
    if not tick_round:
        return
    try:
        df = parser.parse_ticks(
            ["X", "Y", "Z", "yaw", "health", "team_num", "active_weapon_name", "inventory"], ticks=sorted(tick_round)
        )
    except Exception:  # noqa: BLE001
        return
    per_round: dict[int, dict[str, dict[str, Any]]] = {}
    for row in df.itertuples(index=False):
        hit = tick_round.get(int(row.tick))
        if hit is None:
            continue
        r, i = hit
        side = SIDE_NAMES.get(int(row.team_num)) if pd.notna(row.team_num) else None
        if side is None:
            continue  # spectators / unassigned
        x, y, z = _as_float(row.X), _as_float(row.Y), _as_float(row.Z)
        if None in (x, y, z):
            continue
        n = nframes[id(r)]
        players = per_round.setdefault(id(r), {})
        sid = str(row.steamid)
        p = players.get(sid)
        if p is None:
            p = players[sid] = {"name": row.name, "steamid": sid, "side": side,
                                "pos": [None] * n, "hp": [0] * n, "wpn": [None] * n, "inv": [None] * n}
        yaw = _as_float(row.yaw) or 0.0
        p["pos"][i] = [round(x), round(y), round(z), round(yaw)]
        p["hp"][i] = int(row.health) if pd.notna(row.health) else 0
        w = row.active_weapon_name
        p["wpn"][i] = str(w) if w is not None and not (isinstance(w, float) and pd.isna(w)) else None
        inv = row.inventory
        if isinstance(inv, (list, tuple)):
            p["inv"][i] = [str(x) for x in inv]
        elif inv is not None and not (isinstance(inv, float) and pd.isna(inv)):
            p["inv"][i] = [str(inv)]
        else:
            p["inv"][i] = []
    for r in rounds:
        players = per_round.get(id(r))
        if not players:
            continue
        for p in players.values():
            # Once dead, stay where they died (the pawn may be moved or missing).
            last, dead = None, False
            for i, pos in enumerate(p["pos"]):
                if dead or pos is None:
                    p["pos"][i] = last
                    p["hp"][i] = 0
                    continue
                last = pos
                if p["hp"][i] <= 0:
                    dead = True
        r.replay = {
            "dt": step / tickrate,
            "n": nframes[id(r)],
            "end": _time_in_round(r.end_tick, r.freeze_end_tick, tickrate) if r.end_tick else None,
            "players": sorted(players.values(), key=lambda p: (p["side"], p["name"] or "")),
        }


def _plant_positions(
    parser: DemoParser, plant_rows: list[dict[str, Any]]
) -> dict[tuple[int, Optional[str]], tuple[float, float, float]]:
    """Batch-look up each planter's X/Y/Z at the plant tick.

    Keyed by (tick, steamid-as-str) so a plant can retrieve its own position.
    """
    ticks = sorted({p["tick"] for p in plant_rows})
    if not ticks:
        return {}
    try:
        tk = parser.parse_ticks(["X", "Y", "Z"], ticks=ticks)
    except Exception:  # noqa: BLE001
        return {}
    out: dict[tuple[int, Optional[str]], tuple[float, float, float]] = {}
    for _, row in tk.iterrows():
        x, y, z = _as_float(row.get("X")), _as_float(row.get("Y")), _as_float(row.get("Z"))
        if None in (x, y, z):
            continue
        sid = row.get("steamid")
        sid_str = str(int(sid)) if sid is not None and pd.notna(sid) else None
        out[(int(row["tick"]), sid_str)] = (x, y, z)
    return out


def _label_sites(
    positions: dict[tuple[int, Optional[str]], tuple[float, float, float]],
    plant_rows: list[dict[str, Any]],
    map_name: Optional[str],
) -> dict[Any, str]:
    """Map each raw site id to "A"/"B" for a known map.

    Groups plant positions by raw site id, takes a per-site median centroid
    (robust to a stray position), and assigns the letter of the nearest of the
    map's two reference bombsite centroids. Returns {} for unknown maps so the
    caller can fall back to the raw id.
    """
    refs = MAP_SITES.get(map_name or "")
    if not refs:
        return {}

    by_site: dict[Any, list[tuple[float, float, float]]] = {}
    for p in plant_rows:
        pos = positions.get((p["tick"], p["steamid"]))
        if pos is not None:
            by_site.setdefault(p["site_raw"], []).append(pos)

    labels: dict[Any, str] = {}
    for site_raw, pts in by_site.items():
        centroid = (
            statistics.median(x for x, _, _ in pts),
            statistics.median(y for _, y, _ in pts),
            statistics.median(z for _, _, z in pts),
        )
        labels[site_raw] = min(refs, key=lambda letter: math.dist(centroid, refs[letter]))
    return labels
