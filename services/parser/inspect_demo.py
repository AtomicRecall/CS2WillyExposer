"""Raw introspection of a demo: header, available events, and sample rows.

This bypasses all normalization and shows exactly what demoparser2 returns for a
given demo, so you can confirm event names and column names before trusting the
normalized summary. Guards against API/field drift by design.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from demoparser2 import DemoParser

# Events worth sampling when present.
INTERESTING_EVENTS = [
    "round_start",
    "round_freeze_end",
    "round_end",
    "bomb_planted",
    "bomb_defused",
    "player_death",
    "smokegrenade_detonate",
    "flashbang_detonate",
    "hegrenade_detonate",
    "inferno_startburn",
    "decoy_detonate",
]


def inspect_demo(demo_path: str | Path, sample_rows: int = 3) -> dict[str, Any]:
    path = Path(demo_path)
    if not path.exists():
        raise FileNotFoundError(f"Demo not found: {path}")

    parser = DemoParser(str(path))

    header = parser.parse_header() or {}
    try:
        available = sorted(parser.list_game_events())
    except Exception as exc:  # noqa: BLE001
        available = [f"<error listing events: {exc}>"]

    event_samples: dict[str, Any] = {}
    for name in INTERESTING_EVENTS:
        if name not in available:
            continue
        try:
            df = parser.parse_event(name)
        except Exception as exc:  # noqa: BLE001
            event_samples[name] = {"error": str(exc)}
            continue
        if df is None or len(df) == 0:
            event_samples[name] = {"rows": 0, "columns": []}
            continue
        event_samples[name] = {
            "rows": int(len(df)),
            "columns": list(df.columns),
            "sample": df.head(sample_rows).to_dict(orient="records"),
        }

    # Grenade trajectories are a separate call.
    grenades: dict[str, Any]
    try:
        gdf = parser.parse_grenades()
        if gdf is not None and len(gdf) > 0:
            grenades = {
                "rows": int(len(gdf)),
                "columns": list(gdf.columns),
                "sample": gdf.head(sample_rows).to_dict(orient="records"),
            }
        else:
            grenades = {"rows": 0, "columns": []}
    except Exception as exc:  # noqa: BLE001
        grenades = {"error": str(exc)}

    return {
        "path": str(path),
        "header": header,
        "available_events": available,
        "event_samples": event_samples,
        "grenades": grenades,
    }
