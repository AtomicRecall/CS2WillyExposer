"""Name map positions with CS2's own callouts (Outside, Ramp, Heaven, ...).

Every player carries ``last_place_name`` (the nav-mesh callout they stand in).
We sample player positions + callouts through each demo and name any world
point by its nearest sample. Z is included in the distance so stacked areas
(e.g. Nuke's A site above B site) keep their own names.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Optional

import numpy as np
from demoparser2 import DemoParser

from services.parser.parse_demo import MAP_AREAS

SAMPLE_EVERY = 128  # ticks (~2 s)
Z_WEIGHT = 1.5  # vertical distance counts more: floors are close in Z, far apart in play


def pretty_place(name: str) -> str:
    """'BombsiteA' -> 'A site', 'CTSpawn' -> 'CT spawn', 'LockerRoom' -> 'Locker room'."""
    special = {"BombsiteA": "A site", "BombsiteB": "B site", "TSpawn": "T spawn", "CTSpawn": "CT spawn"}
    if name in special:
        return special[name]
    words = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+", name)
    if not words:
        return name
    out = " ".join(words)
    return out[0].upper() + out[1:].lower()


class PlaceIndex:
    def __init__(self) -> None:
        self._xyz: dict[str, np.ndarray] = {}
        self._names: dict[str, np.ndarray] = {}

    @classmethod
    def from_demos(cls, demo_paths: list[str]) -> "PlaceIndex":
        pts: dict[str, list] = defaultdict(list)
        names: dict[str, list] = defaultdict(list)
        for path in demo_paths:
            try:
                p = DemoParser(str(path))
                map_name = p.parse_header().get("map_name")
                fe = sorted(int(t) for t in p.parse_event("round_freeze_end")["tick"].tolist())
                if not fe or not map_name:
                    continue
                df = p.parse_ticks(
                    ["X", "Y", "Z", "last_place_name"],
                    ticks=list(range(fe[0], fe[-1] + 6400, SAMPLE_EVERY)),
                )
            except Exception:  # a broken demo just contributes no samples
                continue
            df = df[df["last_place_name"].astype(str).str.len() > 0]
            pts[map_name].append(df[["X", "Y", "Z"]].to_numpy(dtype=float))
            names[map_name].append(df["last_place_name"].astype(str).to_numpy())
        idx = cls()
        for m in pts:
            idx._xyz[m] = np.vstack(pts[m])
            idx._names[m] = np.concatenate(names[m])
        return idx

    def name(self, map_name: str, x: float, y: float, z: Optional[float]) -> Optional[str]:
        xyz = self._xyz.get(map_name)
        if xyz is None or not len(xyz):
            return None
        d = (xyz[:, 0] - x) ** 2 + (xyz[:, 1] - y) ** 2
        if z is not None:
            d = d + (Z_WEIGHT * (xyz[:, 2] - z)) ** 2
        # vote among the nearest few samples so one stray sample can't decide
        near = np.argpartition(d, min(7, len(d) - 1))[:7]
        vals, counts = np.unique(self._names[map_name][near], return_counts=True)
        return pretty_place(str(vals[np.argmax(counts)]))


# Which part of the map each callout belongs to (A, B, Outside, ...) lives in
# the parser, which also uses it to detect CT stacks. Edit it there.
_AREA_BY_PRETTY = {m: {pretty_place(k): v for k, v in a.items()} for m, a in MAP_AREAS.items()}


def area_of(map_name: str, place: Optional[str]) -> str:
    """'A', 'B', 'Outside', ... for a (pretty) callout; A/B site always map to A/B."""
    if not place:
        return "?"
    if place in ("A site", "B site"):
        return place[0]
    return _AREA_BY_PRETTY.get(map_name, {}).get(place, place)
