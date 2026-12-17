"""World (Hammer unit) -> radar pixel transforms per map.

CS2 radar overview images map world X/Y to pixels with a linear transform:
    px = (world_x - pos_x) / scale
    py = (pos_y - world_y) / scale        # Y is flipped (north is up)
calibrated for a native square radar (usually 1024 px); we scale to the actual
image size.

Some maps (notably Nuke) are multi-level and draw the lower level as a separate
inset with its OWN transform. For those we pick the transform by altitude (Z):
positions at or below ``split_z`` use the ``lower`` calibration, the rest use
``default``. Values below were calibrated against the bundled assets/nuke.png by
overlaying real player positions (see scratchpad calibration).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class RadarCalibration:
    pos_x: float
    pos_y: float
    scale: float
    native: float = 1024.0


@dataclass
class MapRadar:
    default: RadarCalibration
    lower: Optional[RadarCalibration] = None
    split_z: float = -550.0  # z at/below this uses the lower-level transform


MAP_RADAR: dict[str, MapRadar] = {
    # Fitted against assets/nuke.png by maximizing, over ~27k player positions
    # and ~880 utility landings, the fraction that lands on playable (non-black)
    # pixels, plus bomb plants inside the orange site zones and freeze-time
    # spawn positions inside the green spawn outlines. Upper level -> main
    # building; lower level (B site / ramp bottom) -> the top-left inset.
    "de_nuke": MapRadar(
        default=RadarCalibration(pos_x=-3787.6, pos_y=3907.7, scale=7.82, native=1024.0),
        lower=RadarCalibration(pos_x=-1064.4, pos_y=1466.6, scale=7.70, native=1024.0),
        split_z=-550.0,
    ),
}


def _calibration(map_name: str, z: Optional[float]) -> Optional[RadarCalibration]:
    mr = MAP_RADAR.get(map_name)
    if mr is None:
        return None
    use_lower = mr.lower is not None and z is not None and z <= mr.split_z
    return mr.lower if use_lower else mr.default


def level_of(map_name: str, z: Optional[float]) -> str:
    """'lower' if this height is drawn on the map's lower-level inset, else 'upper'."""
    mr = MAP_RADAR.get(map_name)
    if mr is not None and mr.lower is not None and z is not None and z <= mr.split_z:
        return "lower"
    return "upper"


def units_to_pixels(map_name: str, units: float, z: Optional[float], img_w: int) -> Optional[float]:
    """Convert a world distance (Hammer units) to image pixels at that level."""
    cal = _calibration(map_name, z)
    if cal is None:
        return None
    return round(units / cal.scale * (img_w / cal.native), 1)


def world_to_pixel(
    map_name: str, x: float, y: float, z: Optional[float], img_w: int, img_h: int
) -> tuple[float, float] | None:
    cal = _calibration(map_name, z)
    if cal is None:
        return None
    px = (x - cal.pos_x) / cal.scale * (img_w / cal.native)
    py = (cal.pos_y - y) / cal.scale * (img_h / cal.native)
    return (round(px, 1), round(py, 1))
