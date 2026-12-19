# PLAN: T takes without utility = Ts control the zone (fights / duels count)

## Goal
A T "take" of a zone (de_nuke "Ramp") today needs 2+ T grenades landing in it (`_find_takes`). New: Ts also take a zone when they win control of it with no utility, by fighting the CTs off it. Control = 2+ living Ts in the zone and no living CT in it, for 5+ seconds in a row, the run starting within `TAKE_WINDOW` (45 s), and a CT stood in the zone earlier that round (so it was taken from the CTs, not just walked into). A round can pass by utility, by control, or both: one `TakeEvent` per zone per round either way.

Verified (Claude), MarsVsBeyLimit round 6: one CT on Ramp 8-18 s, then 2-4 Ts alone on Ramp 18-31 s, no T util there, so no take today; it must become a take. Rounds 2 and 3 of that demo pass too (round 3: Ts kill 3 CTs on Ramp, then hold it).

## Files
- services/parser/parse_demo.py (edit: take constants ~line 95-96; `TakeEvent` ~352-361; new `_find_hold_takes` after `_find_takes` ~1075-1116; call it after `sampled = _sample_frames(...)` ~line 906)
- services/analysis/__main__.py (edit: takes print ~line 99-108)
- services/analysis/consistency.py (comment only: take header ~line 566-568)
- services/viewer/build.py (Python `_take_display` ~551-596; `_HTML` JS: optgroup label ~1600, empty message ~2536)
- AGENTS.md (§4.1 near `MAP_TAKES` ~line 190; §5 `TakeEvent` ~243-245), README.md (take line), Brain.md + STATE.md (one line each)

## Steps
Read first: AGENTS.md §7 only. parse_demo.py 89-105, 350-362, 900-910, 1075-1116, 1411-1478 (`_sample_frames`: frame i is i*dt s after freeze end, `{steamid: (name, side, x, y, z, place)}`, living players only). build.py 551-596. analysis/__main__.py 95-110.
1. parse_demo.py constants under `TAKE_WINDOW`: `TAKE_HOLD_TS = 2  # living Ts in the zone with no CT in it` and `TAKE_HOLD_SECONDS = 5.0  # that long in a row = the Ts control the zone`.
2. `TakeEvent`: docstring "A T-side take of a zone: TAKE_MIN_UTIL+ T grenades in it, or the Ts control it (see _find_hold_takes)". Make `entered` / `held` real (comments: entered = a living T was in the zone within 10 s of the take time; held = the control rule passed). Add at the end with defaults: `hold_start: Optional[float] = None` (s into round the control run began), `hold_time: float = 0.0` (run length, s), `holders: list[str] = field(default_factory=list)` (T names in the zone during the run), `ct_kills: int = 0` (CTs who died in the zone from freeze end to run end).
3. New `_find_hold_takes(rounds, map_name, sampled)` with `by_round, dt = sampled`. Per round, frames `fr = by_round.get(id(r), [])`; per zone of `MAP_TAKES.get(map_name)` (use `take_zone_of(map_name, x, y, z) == zone`):
   - per frame i: `ts` = T entries in zone, `cts` = CT entries in zone.
   - ct_seen: first frame index with any CT in zone.
   - CT deaths in zone: a CT steamid in zone in frame i-1 and missing from frame i entirely.
   - runs: maximal consecutive frames with `len(ts) >= TAKE_HOLD_TS and not cts`. Keep a run if `len * dt >= TAKE_HOLD_SECONDS`, its start `i0*dt <= TAKE_WINDOW`, and ct_seen is not None and `ct_seen < i0`. Take the first kept run.
   - If kept: `hold_start = i0*dt`, `hold_time = len*dt`, `holders` = sorted names of Ts in zone over the run, `ct_kills` = CT deaths in zone with frame index <= run end. If `r.takes` already has a take with that `area`: set on it `held=True, entered=True` and those four fields. Else append `TakeEvent(area=zone, time=hold_start, util=0, types=[], throwers=[], entered=True, held=True, hold_start=..., hold_time=..., holders=..., ct_kills=...)`.
   - For util takes without control: `entered` = any T in zone in frames with `t.time <= i*dt <= t.time + 10`.
   - Finally `r.takes.sort(key=lambda t: t.time)`.
   Call `_find_hold_takes(kept, map_name, sampled)` right after `sampled = _sample_frames(parser, kept, tickrate)`. It uses the sampled frames only: no new tick queries.
4. analysis/__main__.py: per instance line: util part `f"{ev.util} util ({', '.join(ev.types)})"` if `ev.util` else `"no util"`; if `ev.held` append `f", held {ev.hold_time:.0f}s from {ev.hold_start:.0f}s by {len(ev.holders)} T, {ev.ct_kills} CT killed in it"`. Fix the empty message to "(no takes: no zone with 2+ T grenades or T control in the first 45s)".
5. consistency.py comment above `TakePattern`: say a take is util (TAKE_MIN_UTIL+ grenades) or control (`_find_hold_takes`). No code change.
6. build.py `_take_display`: build `round_plan` from `tp.instances` (`for (demo, rno), ev in tp.instances`, key `f"{demo}#{rno}"`): `f"T take: {tp.area} · " + ("taken by fights, no util" if not ev.util else f"{ev.util} util") + (f" · held {ev.hold_time:.0f}s, {ev.ct_kills} CT killed" if ev.held else "")`. Add `"round_plan": round_plan` to the entry. Label: `f"{plan} — {tp.support} round(s) ({n_util} with util, {n_fight} by fights only), {tp.demos} demo(s), won {winpct}%"` where n_util / n_fight count instances with `ev.util > 0` / `ev.util == 0`.
7. `_HTML` JS: optgroup label -> `"T takes — Ts take an area from the CTs, with utility or by fights (every one)"`; empty message for kind "take" -> `"No take utility: taken by fights."`.
8. Docs: AGENTS §4.1 `TAKE_HOLD_TS`, `TAKE_HOLD_SECONDS` and `_find_hold_takes` rule (2-3 lines); §5 `TakeEvent` new/real fields; README take line (util or control). Brain.md "Recent changes" and STATE.md "Done log": one line each.

## Constraints
- No new `parse_ticks` call: reuse the `_sample_frames` result. Don't change `TAKE_MIN_UTIL`, `TAKE_WINDOW`, `MAP_TAKES`, `_find_takes` util logic, `exec_site`, stacks or retakes.
- Attribute by clan (t_team) as now; support stays distinct (demo, round).
- `_HTML` stays a plain string (never an f-string). `__IMG_SRC__`, `__REPLAYS__`, `__DATA__` appear exactly once. No new `<img>`/`<svg>` elements.
- No new dependencies, no tests. Don't touch replay/smoke/fire code.

## Acceptance check
`.venv\Scripts\python scripts\check_viewer.py --expect "taken by fights" --expect "by fights (every one)"`
