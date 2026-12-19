# AGENTS.md: guide for AI agents working on CS2WillyExposer

Read this before you change anything. It covers what the project does, how
data flows from a `.dem` file to the page you look at, every module and
function, the data contract between the Python side and the browser side, and
the gotchas that have already cost time.

`README.md` is the user-facing description of the features. This file is the
engineering map. When you add or change a feature, update both.

---

## 1. What this is

CS2WillyExposer is an anti-strat ("stratbook") tool for Counter-Strike 2. Give
it a folder of match demos (`.dem`) of one team, usually Faceit matches, and it
finds what that team does **again and again**:

- **Consistent utility:** smokes, flashes, molotovs and HEs that land in the
  same spot across many rounds.
- **Strats:** T-side round plans. Rounds are grouped by how similar their
  utility is.
- **CT setups:** CT rounds grouped by utility, or by which spots the CTs held
  when the T side executed. Who held which spot doesn't matter.
- **CT defenses:** for each bomb site, how the CTs react when the Ts execute
  onto it: where they stand and what utility they throw back.
- **CT stacks:** every time 4+ CTs held one area for 10s+ (and the Ts were not on them in the first 45 s), with the CT buy
  (pistol / eco / half / force / full). Shown even when seen only once.
- **CT retakes:** for each bomb site, what the CTs do after the plant: who
  goes for the bomb, from where, with what odds, how it ends (defused,
  exploded, all CTs died), and the rounds they saved instead. Shown even when
  seen only once.
- **Player profiles:** where each player plays, whether they AWP, and which
  off-meta guns they buy and where they use them.

All of it is shown in a single self-contained HTML page, the "viewer". The page
draws everything on a radar image of the map.

Today only **de_nuke** is calibrated (see §8, adding a map).

### Current state vs. the plan

Built and working:

- `services/parser`: demo parsing.
- `services/analysis`: pattern finding.
- `services/viewer`: HTML generation.

Scaffolded for later but **not used by anything yet**:

- `packages/schema`: SQLAlchemy base, settings, session.
- Most of the dependencies in the root `pyproject.toml`: FastAPI, discord.py,
  httpx, scikit-learn, polars.
- `.env.example`: Faceit key, Postgres, Discord token.

The intended later phases are Faceit ingest, a database, an API, a web GUI
and a Discord bot. None of them exist. The README mentions a plan file under
`.claude/plans/`, but it isn't in the repo.

There are **no tests** yet. Git holds one "Initial commit"; everything else is
uncommitted work.

---

## 2. Environment and commands

- Windows, PowerShell (Git Bash is also available). Python 3.12 venv at `.venv`.
- Runtime deps actually used: `demoparser2`, `pandas`, `numpy`. Install them
  with `.venv\Scripts\python -m pip install -r services\parser\requirements.txt`.
  numpy comes in with pandas.
- Demos live in `demos/`. `*.dem`, `data/` and `viewer.html` are gitignored.
  Two demos are present locally: `demos/shiton.dem` and
  `demos/1-4902ace4-…-1-1.dem`. Both are de_nuke, and the most-seen team in
  them is "counterstrike Team".

Run everything from the repo root:

```powershell
# Build the viewer (the main deliverable). Writes viewer.html.
.venv\Scripts\python -m services.viewer demos --image assets\nuke.png
#   options: --team "Name"  --map de_nuke  --min-support 2  --out file.html  --debug  -r
#            --no-replay  (leave out the 2D round replays: a much smaller page)

# Text report of consistent utility + strats
.venv\Scripts\python -m services.analysis demos [--team "Name"] [--json out.json]

# Parser: readable per-round dump, or raw demoparser2 columns
.venv\Scripts\python -m services.parser summary demos\shiton.dem [--json out.json]
.venv\Scripts\python -m services.parser inspect demos\shiton.dem
```

A viewer build parses every demo **twice**, once in `parse_demos` and once in
`PlaceIndex.from_demos`, and has no cache. Expect several seconds per demo.
With replays on (the default), two demos give a ~3.7 MB page and take ~15s.

---

## 3. Architecture and data flow

```
 .dem files
    │
    ▼
services/parser/parse_demo.py          (demoparser2 → plain dataclasses)
  parse_demos() → [DemoResult{summary: DemoSummary}]
  DemoSummary.rounds: [RoundInfo]  ← util (+trajectory, blinds, expiry), kills,
                                     bomb (+defuse/explode), teams per side,
                                     T exec, CT positions at the exec, player
                                     samples at 20s, team buys (economy),
                                     CT stacks, CT retake, replay frames (opt-in)
    │
    ▼
services/analysis/consistency.py       (cross-demo pattern finding)
  build_records() → UtilRecord list (one per throw, team/side attributed)
                  + RoundMeta dict keyed (demo_filename, round_no)
  consistent_utility() → UtilPattern     (same type + grid cell, many rounds)
  find_strats()        → Strat           (clusters of similar rounds)
  find_defenses()      → Defense         (CT reactions per exec site)
  find_stacks()        → StackPattern    (every CT stack, per area, no min support)
  find_retakes()       → RetakePattern   (every retake + save, per site, no min support)
    │
    ▼
services/viewer/build.py               (Python → one JSON blob → HTML template)
  build_viewer() builds `data` dict:
     all / pistol  ← _points_for          (consistency circles)
     strats        ← _strat_display + _defense_display + _retake_display
                     + _stack_display
     players       ← _player_profiles
     round_ctx     ← _round_context
     replay_keys   ← keys of the replays below
  replays (separate) ← _replay_display  (2D round replay, per round)
  data is pasted into _HTML at "__DATA__", replays at "__REPLAYS__"
  (a JSON script block with id "replays", parsed on first use);
  the radar PNG is base64-pasted at "__IMG_SRC__"
    │
    ▼
viewer.html                            (static page, vanilla JS, no server)
  const DATA = {...}; render() draws SVG on top of the radar <img>
```

### How the front end talks to the back end

**It doesn't, at runtime.** There is no server and no API, and the page makes
no fetch calls. The only link between the two is a **build-time, one-way JSON
handoff**:

1. `build_viewer()` computes everything in Python.
2. It converts world coordinates to **radar pixel coordinates** (in image
   pixels of the supplied PNG).
3. It serializes the result as `DATA`.
4. It string-replaces `__IMG_SRC__`, then splits once on `__REPLAYS__` and
   `__DATA__` and inserts the JSON with `_json_for_script` (which escapes
   `</` so a name can't close the script tag).

The browser only filters, draws and handles hover/click on that baked data.

So **any new information the page shows has to be added to `data` in
`build_viewer()`** or to one of the `_…_display` / `_…_profiles` helpers it
calls. Then the JS reads it from `DATA`. Changing a threshold in Python means
rebuilding the HTML.

Coordinates: Python sends pixel coordinates `x, y` in the radar image's pixel
space (`img_w × img_h`). The SVG has `viewBox="0 0 1000 1000"`, so the JS scales
with `sx = 1000/DATA.img_w` and `sy = 1000/DATA.img_h`. Always draw at
`x*sx, y*sy`.

---

## 4. Module and function reference

### 4.1 `services/parser/parse_demo.py`: demo → `DemoSummary`

Every demoparser2 access is defensive: columns are looked up from candidate
names, and a failed event parse returns `None`. Use `inspect` mode to see the
real columns of a demo before relying on a new field.

**Constants**

- `UTIL_EVENTS`: maps demo event names to util types: `smoke`, `flash`, `he`,
  `molotov` (from `inferno_startburn`) and `decoy`.
- Event names: `ROUND_END_EVENT`, `FREEZE_END_EVENT`, `BOMB_PLANTED_EVENT`,
  `DEATH_EVENT`, `BLIND_EVENT`.
- `SIDE_NAMES = {2:"T", 3:"CT"}`.
- `MAP_SITES`: per-map world centroid of bomb sites A and B, used to turn
  plants into A/B letters and to place unplanted execs.
- `MAP_AREAS`: per-map raw callout → area (`A`, `B`, `Outside`, …).
  `area_of_place(map, raw_place)` reads it (A/B sites always map to A/B, an
  unlisted callout is its own area). It lives here because stack detection
  needs it; `places.py` imports it for setup names.
- `MAP_TAKES`: per-map take zones (`{zone: (x, y, radius_xy, z_min, z_max)}`).
  `take_zone_of(map, x, y, z)` returns the zone whose circle holds the point,
  else None. `TAKE_MIN_UTIL = 2` and `TAKE_WINDOW = 45.0`s.
  `TAKE_HOLD_TS = 2` (living Ts in the zone with no CT in it) and
  `TAKE_HOLD_SECONDS = 5.0` (that long in a row = control, see `_find_hold_takes`).
- Team buy, see `_team_economy`: `BUY_SAMPLE_AT = (0.05, 10, 20)`s,
  `PISTOL_MONEY = 1000`, `FULL_BUY_EQUIP = 3800`, `ECO_EQUIP = 2000`,
  `ECO_MAX_PRIMARIES = 1`, `ECO_MAX_SHARE = 0.25`, `FORCE_SPEND_SHARE = 0.6`.
- CT stacks, see `_find_stacks`: `STACK_HZ = 2`, `STACK_MIN_PLAYERS = 4`,
  `STACK_MIN_SECONDS = 10`, `STACK_GAP = 2`s, `STACK_IGNORE_AREAS` (spawns),
  `STACK_CONTACT_WINDOW = 45.0`s (T contact in the first 45 s of the round
  voids the stack), `STACK_CONTACT_UTIL_RANGE = 500.0` units (a T flash/HE/
  molotov landing this close to a stacker counts as contact).
- CT retakes, see `_find_retakes`: `RETAKE_CLOSE_IN = 250` units (closer to
  the bomb than at the plant = going for it), `RETAKE_SITE_RANGE = 350` (3D,
  "on site", besides the `BombsiteA/B` callout), `RETAKE_FIGHT_RANGE = 1000`
  (killed by a T this close counts as going for it, if they had also closed
  in by `RETAKE_CLOSE_IN / 2`), `RETAKE_TOGETHER = 5`s, `BOMB_TIMER = 40`s,
  `RETAKE_MIN_LEFT = 5`s (a kit defuse: nothing after that counts),
  `_WORLD_KILLS` (bomb / world deaths aren't fights).
  **A CT stack is never a retake:** while a CT is in a post-plant-overlapping
  CT stack (its start or the plant, to `STACK_GAP` after its end), moving
  inside it or dying in it doesn't count; only stepping onto the site (not
  already standing there) or a defuse attempt does. When the stack breaks up,
  "closer" is measured from where they were then. Example: shiton R3, five
  CTs sat in a B stack in Tunnels/Decon until they were hunted down, so it's
  kind `"stack"`, not a retake.
- `PROJECTILE_TYPES`: util type → grenade projectile entity class.
- `MAX_PATH_POINTS = 48`: flight-path downsampling.
- Exec detection, see `_exec_moments`: `EXEC_GAP = 5`s, `EXEC_BEFORE_PLANT = 15`s,
  `EXEC_MIN_UTIL = 3`, `EXEC_EARLIEST = 15`s, `EXEC_SITE_RANGE = 1800` units.
- Player samples: `PROFILE_AT = 20`s, plus the `PRIMARY_WEAPONS` and
  `PISTOLS` sets. Weapon names are inventory display names such as `"AK-47"`.
- `EXPIRE_EVENTS`: smoke → `smokegrenade_expired`, molotov → `inferno_expire`,
  matched to the start event on `entityid`.
- Replay sampling: `REPLAY_HZ = 4` frames per second, `REPLAY_TAIL = 3`s after
  the round end.

**Dataclasses**, which are the parser's output contract:

- `UtilEvent`
  - `type, tick, time_in_round, thrower, thrower_steamid, x, y, z`: the
    landing or detonation point.
  - `throw_tick, throw_time, throw_pos`: the thrower's feet at release.
  - `trajectory`: `[[x,y,z],…]`.
  - `blinded`: flashes only, `[{name, steamid, duration, who: enemy|team|self}]`,
    longest first.
  - `end_tick, end_time`: smokes and fires only, when it faded or went out
    (early if an HE cleared it or a smoke put it out). None if unknown.
  - `owner_side`: smokes only, `"T"`/`"CT"` of the player who bought it
    (original owner) at release, or None. Sampled from the thrower just before
    release via `active_weapon_original_owner`.
  - `fire_kind`: fires only, `"incendiary"`/`"molotov"` (the grenade in the
    thrower's hand at release), or None. Same batched query as `owner_side`.
- `KillEvent`, `BombEvent`.
- `TakeEvent`: one T-side take of a zone. `area` (zone name), `time` (first
  qualifying grenade, or the control-run start for a control take, seconds into
  the round), `util` (count; 0 for a control take), `types`, `throwers`,
  `entered` (a living T in the zone within 10s of the take time) and `held`
  (the control rule passed), `hold_start`/`hold_time` (control-run start and
  length, s), `holders` (T names in the zone during the run), `ct_kills`
  (CTs who died in the zone from freeze end to run end).
- `StackEvent`: one CT stack. `side` ("CT"), `area`, `start_tick, end_tick,
  start_time, end_time, duration`, `size` (most CTs in the area at once),
  `phase` (`"before exec"` / `"after exec"` / `"after plant"`, by when it
  formed) and `players`: `{name, steamid, x,y,z` (median), `place` (raw,
  most common), `weapon` (`_main_weapon` when it formed), `equip}`.
- `RetakeEvent`: what the CTs did after the plant. `site, kind`
  (`"retake"`: a CT went for the bomb **and** there was a CT-vs-T kill, a
  defuse attempt or a defuse, or anyone started a defuse; `"stack"`: no
  retake and a CT stack was held after the plant; else `"save"`), `outcome`
  (`defused` / `exploded` / `cts died` / `unknown`), `plant_time,
  start_time` (first commit or defuse start; None if no retake),
  `stack_area` (area of a post-plant CT stack, or None), `end_time, time_left`
  (bomb timer left at the start), `ct_alive, t_alive` (at the start, or at
  the plant for a save), `together` (all commits within `RETAKE_TOGETHER`),
  `cts` (every CT alive at the plant: `{name, steamid, joined, commit,
  arrive, entry, x,y,z, place, died, dist, closest, stacked, path}`; `entry` is the
  last off-site callout before they went; x/y/z/place are at the start),
  `defuses` (`{name, time, last, taps, kit, done}`, one player's back-to-back
  `bomb_begindefuse` folded together), `kills, deaths` (CT-vs-T only).
- `HurtEvent`: one `player_hurt`, damage from anything: `tick,
  time_in_round, victim, attacker` (None for world damage), `weapon`
  (`"ak47"`, `"inferno"`, `"hegrenade"`, `"planted_c4"`, `""` for falling),
  `damage` (health taken), `health` (left after), `hitgroup`.
- `ShotEvent`: one gunshot from `fire_bullets` (`weapon_fire` has no
  position): `tick, time_in_round, shooter, weapon_id` (item def index),
  `x,y,z` (eye), `feet_z` (for the map level), `yaw, pitch`, and `hit` (the
  victim of a `player_hurt` from the same shooter within a tick). Knives,
  grenades, the bomb and the healthshot are dropped (`_NOT_GUNS`, ids ≥ 500). `BombEvent.site` is `"A"`/`"B"` for known maps,
  otherwise the raw id as a string.
- `RoundInfo`, one per real round after warmup is dropped:
  - `round_no, raw_round_no, freeze_end_tick, end_tick, winner_side, reason, is_pistol`
  - `bomb, util, kills, damage` ([HurtEvent]), `shots` ([ShotEvent], only
    with `replay=True`: there are thousands)
  - `winner_team, t_team, ct_team`: clan names, resolved per round so the
    half-time side swap is handled.
  - `exec_tick, exec_time, exec_kind` (`"utility"` or `"plant"`) and
    `exec_site` (`"A"`/`"B"`/a take zone name/None).
  - `ct_positions`: every CT at the exec. A living CT is
    `{name, steamid, x,y,z, place}`; a CT already dead has `dead: True`,
    x/y/z/place **where they died**, and `died, killer, weapon`.
  - `player_samples`: each living player at `PROFILE_AT`,
    `{name, steamid, side, x,y,z, place, weapon}`.
  - `place` is the raw engine callout (`last_place_name`), e.g. `"BombsiteA"`
    or `"Ramp"`.
  - `defuse_time, explode_time`: from `bomb_defused` / `bomb_exploded`.
  - `economy`: `{"T"|"CT": {buy, equip, spent, money, share, primaries,
    players}}`. `buy` is `pistol|eco|half|force|full`; `equip` is the
    average best equipment value per player, `spent`/`money` are team
    totals, `share = spent / money`.
  - `ct_stacks`: `[StackEvent]` in time order.
  - `takes`: `[TakeEvent]` in time order (see `_find_takes` and `_find_hold_takes`).
  - `retake`: `RetakeEvent` for a planted round with a CT alive at the
    plant, else None.
  - `replay`: only with `replay=True`, see `_replay_frames`. `None` otherwise.
- `DemoSummary`: `path, map_name, tickrate, header, available_events,
  total_rounds, rounds, teams` (clan → player names). Has `to_dict()` and
  `counts()`.
- `DemoResult`: `path, summary | None, error | None`.

**Public functions**

- `parse_demo(path, skip_warmup=2, replay=False) → DemoSummary`, the core. In order:
  1. Build the round skeleton from `round_freeze_end`, which fires once per
     round, matching `round_end` by tick window.
  2. Util events, each matched to its projectile flight and thrower position.
  3. Flash blinds, matched on `(entityid, tick)`.
  4. Bomb plants, classified A/B by the planter's position.
  5. Kills, then damage (`player_hurt`), then with `replay=True` the
     gunshots (`fire_bullets`).
  6. Drop `skip_warmup` rounds. On Faceit these are the knife round and the
     restart.
  7. Number the rounds and set pistol flags.
  8. `_resolve_teams`, then `_exec_moments`, then `_sample_players`, then
     `_team_economy`, then `_sample_frames` (one shared position query),
     `_find_stacks` (needs the exec for its phase) and `_find_retakes`, then
     (with `replay=True`) `_replay_frames`.
- `parse_demos(paths, skip_warmup, replay=False) → [DemoResult]`. One failing
  demo doesn't stop the batch. The viewer passes `replay=True`; the CLIs don't.
- `find_demo_files(path, recursive)`: a single `.dem` file, or every `.dem` in
  a folder.

**Private helpers**

- `_pick`, `_has_cols`, `_safe_parse_event`, `_as_float`, `_as_bool`, `_mode`:
  defensive accessors.
- `_tickrate_from_header`: defaults to 64.
- `_time_in_round(tick, freeze_end, tickrate)`: seconds since freeze time ended.
- `_name_of`, `_steamid_of`, `_side_of`: read `user_*` / `attacker_*` columns.
- `_load_flights` and `_match_flight`: grenade paths from `parse_grenades()`.
  Entity ids get recycled, so flights are split at gaps in the ticks. Molotov
  fires fall back to matching the thrower and time.
- `_downsample`: trims a flight path to `MAX_PATH_POINTS`.
- `_load_blinds`: `player_blind` rows grouped by `(entityid, tick)`.
- `_is_pistol_round`: rounds 1 and 13 (MR12), and 16 if the match has more
  than 24 rounds.
- `_resolve_teams`: samples `team_num` and `team_clan_name` at every freeze
  tick to fill `t_team`, `ct_team` and `winner_team`, and returns rosters.
- `_exec_moments(parser, rounds, tickrate, map_name)`: finds the T exec.
  1. Group T utility pops into **chains**, where each pop is no more than 5s
     after the previous one.
  2. Planted round: the chain ending within 15s before the plant. If there is
     none, the plant itself (`exec_kind = "plant"`).
  3. Unplanted round: the largest chain (3 or more pops) starting at least 15s
     into the round.
  4. `exec_tick` is the chain's **first** pop.
  5. `exec_site` is the bomb site, or for an unplanted round the take zone the
     exec utility landed in, else the site nearest the median landing of the
     chain's utility.
  6. Then one batched tick query gets every CT's position at every exec tick.
      Dead CTs are resolved to their death position from `player_death`, using
      its `user_X/Y/Z` and `user_last_place_name` columns.
- `_find_takes(rounds, map_name, tickrate, side_of)`: per round, groups T util
  (same filter as `_exec_moments`) in take zones with `time_in_round <=
  TAKE_WINDOW`; a zone with ≥ `TAKE_MIN_UTIL` grenades becomes a `TakeEvent`
  appended to the round. Called from `_exec_moments` after `t_util` is built
  per round. No extra tick queries.
- `_find_hold_takes(rounds, map_name, sampled)`: per round, per zone, finds the
  first run of ≥ `TAKE_HOLD_SECONDS` of 2+ living Ts in the zone with no living
  CT in it (run start within `TAKE_WINDOW`, and a CT in the zone earlier in the
  round). Sets `held=True`/`entered=True` and `hold_start`/`hold_time`/`holders`/
  `ct_kills` on the zone's existing util take, or appends a control-only take
  (`util=0`). Also fills `entered` on util takes. Called after
  `_sample_frames`, reusing its frames; no extra tick queries.
- `_main_weapon(inventory)`: the first primary weapon, else the pistol.
- `_sample_players`: one batched `parse_ticks` call at freeze end + 20s.
- `_team_economy`: one batched `parse_ticks` of `team_num balance
  cash_spent_this_round current_equip_value inventory` at each
  `BUY_SAMPLE_AT` tick. Per player: max equipment value, the latest money
  spent and balance, and whether they had a primary. `_classify_buy(money,
  equip, share, primaries)` (per-player money and equip) decides the buy, in
  the order pistol (money ≤ `PISTOL_MONEY`, not `is_pistol`, which is wrong in
  overtime and in demos with an unusual warmup), full, eco, force, half.
- `_sample_frames`: one batched `parse_ticks` at `STACK_HZ` over every round
  (`X Y Z team_num is_alive last_place_name`), returning `({id(round):
  [frame]}, dt)` where a frame is `{steamid: (name, side, x, y, z, place)}`
  of living players. Shared by `_find_stacks` and `_find_retakes`.
- `_find_retakes`: per planted round, walks the frames from the plant to the
  defuse / explosion / round end, tracks each CT's path and distance to the
  bomb, and builds the `RetakeEvent` (rules under the constants above). Kills
  come from `r.kills`, defuse attempts from `bomb_begindefuse`. Plants after
  the round already ended are skipped.
- `_find_stacks`: uses `_sample_frames`, living CTs grouped per frame by
  `area_of_place`. Frames with ≥ `STACK_MIN_PLAYERS` in one area form runs
  (gaps ≤ `STACK_GAP` merged); a run ≥ `STACK_MIN_SECONDS` is a stack. A
  stacker is in the area for ≥ half the run. A stack is dropped when T
  contact (damage, a stacker killed by a T, or a T flash/HE/molotov within
  `STACK_CONTACT_UTIL_RANGE` of a stacker) happened during the part of the
  stack inside `STACK_CONTACT_WINDOW` (see `_stack_contacted`). A stack that
  formed after the T exec (phase "after exec") is a rotation/defense and is
  dropped, on every area; with no exec found, prior T contact drops it. Only
  "before exec" and "after plant" stacks remain. A second
  batched query (`inventory current_equip_value`) at each stack's start fills
  guns.
- `_load_expires`: expiry ticks per util type and `entityid`.
- `_replay_frames`: one batched `parse_ticks` over every round, every
  `tickrate / REPLAY_HZ` ticks, with `X Y Z yaw health team_num
  active_weapon_name inventory`. Fills `RoundInfo.replay = {dt, n, end, players:[{name,
  steamid, side, pos:[[x,y,z,yaw]|None per frame], hp:[...], wpn:[...], inv:[list of item names per frame]}]}`.
  Once a player dies their position is frozen where they died and hp stays 0.
- `_plant_positions` and `_label_sites`: A/B classification of plants.

### 4.2 `services/parser/inspect_demo.py`, `services/parser/__main__.py`

- `inspect_demo(path, sample_rows)`: dumps the raw header, the event list,
  sample rows from `INTERESTING_EVENTS`, and `parse_grenades()` columns. Use it
  when a field seems missing.
- `__main__`: the `summary` and `inspect` subcommands. Contains
  `_print_summary`, `_print_batch`, `_print_inspect` and `_dump_json`.

### 4.3 `services/analysis/consistency.py`: cross-demo patterns

**Constants**

- `DEFAULT_CELL = 200` and `DEFAULT_ZCELL = 128`: the spatial grid. A cell is
  `(x//200, y//200, z//128)`. The z part keeps stacked sites on Nuke apart.
- `DEFAULT_SIM = 0.4`: Jaccard threshold for utility fingerprints.
- `SETUP_SIM = 0.6`: spot-layout threshold. 0.6 means 4 of 5 spots match.
- `SETUP_MIN_ALIVE = 3`.
- `REACT_FROM = -1` and `REACT_TO = 20`: CT defense reaction window, in
  seconds after the exec.
- `REACT_MIN_SHARE = 0.2`: deliberately low while there are only 2 demos.
  Raise it when there are more.
- `DEFENSE_MIN_ON_SITE = 2`: a round is only a CT defense when at least this
  many living CTs were in the exec site's area (`area_of_place`, so Ramp
  counts for B on Nuke) at the exec. See `cts_on_site`.

**Dataclasses**

- `UtilRecord`: one throw.
  - `map_name, demo` (the file name), `round_no, is_pistol`.
  - `team, side`: attributed via the clan roster.
  - `thrower, type, cell, x,y,z, time_in_round, throw_time, throw_pos,
    trajectory, blinded`.
- `RoundMeta`: one per `(demo, round_no)`.
  - `map_name, demo, round_no, is_pistol, t_team, ct_team, winner_team, site`.
  - `exec_time, exec_kind, exec_site, ct_positions, player_samples`.
  - `economy`, `ct_stacks`, `takes`, `retake`: copied from the parser as is.
  - For the replay: `replay` (the parser's frames), `util` and `kills` (the
    parser's raw `UtilEvent`/`KillEvent` lists, both teams), `damage` and
    `shots` (`HurtEvent`/`ShotEvent`), `bomb`,
    `defuse_time, explode_time, winner_side, reason`.
- `UtilPattern`: `map_name, team, side, type, cell, support` (distinct
  rounds), `demos, centroid, avg_time, pistol_support, throwers, rounds,
  items`.
- `Strat`: `map_name, team, side, support, demos, rounds, sites, pistol,
  wins, signature_cells`.
- `Defense`: `map_name, team, side="CT", site, support, demos, rounds, wins,
  sites, pistol, reactions=[((type, cell), [UtilRecord])]`.
- `TakePattern`: `map_name, team, area, support` (distinct (demo, round)),
  `demos, rounds, wins, pistol`, `instances=[((demo, round), TakeEvent)]`.
- `StackPattern`: `map_name, team, area, support, demos, rounds, wins, sites,
  pistol, buys` (CT buy → stacks), `phases` (phase → stacks),
  `instances=[((demo, round), StackEvent)]`.
- `RetakePattern`: `map_name, team, site, support` (retake rounds), `demos,
  rounds, wins` (defused), `outcomes, odds` ("3v2" → rounds), `entries`
  (callout → CTs who came from it), `together, buys, saves, stacked` (round
  keys of the non-retake rounds: saved / held a CT stack),
  `instances=[((demo, round), RetakeEvent)]`, `utility=[((type, cell),
  [UtilRecord])]` (CT throws from `RETAKE_UTIL_BEFORE` = 3s before the start
  to the end, in 2+ retakes and `REACT_MIN_SHARE` of them).

**Functions**

- `build_records(results, cell_size, z_size) → (records, round_meta)`. This is
  the only bridge from parser output to analysis. If you add a field to
  `RoundInfo` that analysis or the viewer needs, add it to `RoundMeta` here
  too.
- `consistent_utility(records, min_support, team)`: groups by
  `(map, team, side, type, cell)` and keeps groups with at least `min_support`
  distinct rounds.
- `setup_fingerprint(ct_positions)`: the living CTs' spots as a set like
  `{"Ramp#1", "BombsiteA#1", "BombsiteA#2"}`. Player names are left out.
- `find_strats(records, round_meta, min_support, sim_threshold, team)`: per
  `(map, team, side)`, union-find over rounds.
  - Two rounds link when their utility-cell Jaccard is at least `sim`.
  - CT rounds also link when their spot fingerprints match at least
    `SETUP_SIM`.
  - The signature is the cells present in at least half the cluster's rounds.
  - `wins` counts the rounds won by the team.
- `cts_on_site(meta)`: living CTs in `ct_positions` whose callout's area is
  the round's `exec_site`. For a take zone (e.g. `"Ramp"`) the raw callout is
  matched exactly instead.
- `find_defenses(records, round_meta, min_support, team)`: groups a team's CT
  rounds by `exec_site` (A/B or a take zone name), keeping only rounds where
  the Ts executed into CTs
  (`cts_on_site ≥ DEFENSE_MIN_ON_SITE`). Reactions are CT throws in the window, keyed by
  `(type, cell)`, kept when they appear in at least `REACT_MIN_SHARE` of the
  rounds (and at least 2).
- `find_takes(round_meta, team)`: groups a team's T takes by
  `(map, team, area)`. **No minimum support**: every take is kept, by design.
  Takes are attributed by `t_team`, never by side.
- `find_stacks(round_meta, team)`: groups a team's CT stacks by
  `(map, team, area)`. **No minimum support**: every stack is kept, by design.
- `find_retakes(records, round_meta, team)`: groups a team's post-plant CT
  rounds by `(map, team, site)`, retakes and saves. **No minimum support.**
- `analyze(...)`: used by the analysis CLI only. Returns results, team_demos,
  utility, strats, stacks, retakes and takes. The analysis CLI prints them; the
  parser `summary` prints each round's retake or save.
- `_cell`, `_jaccard`: helpers.

`services/analysis/__main__.py` prints the report or JSON, including CT
stacks and T takes. It does not include defenses or player profiles. The parser's
`summary` prints each round's buys and stacks.

### 4.4 `services/viewer/geo.py`: world → radar pixels

- `MAP_RADAR`: per-map `RadarCalibration(pos_x, pos_y, scale, native=1024)`.
  An optional `lower` calibration and `split_z` handle multi-level maps.
- Nuke: positions with z ≤ −550 are drawn on the lower-level inset in the
  top-left of the radar.
- `world_to_pixel(map, x, y, z, img_w, img_h)`: pixel `(x, y)`, or None for an
  unknown map.
- `units_to_pixels`: converts a distance in game units to pixels, for real-size
  utility circles.
- `level_of`: `"lower"` or `"upper"`.
- `_calibration`: picks the calibration for a given z.

### 4.5 `services/viewer/places.py`: callout names and map areas

- `pretty_place("BombsiteA") → "A site"`, `"LockerRoom" → "Locker room"`.
- `PlaceIndex.from_demos(paths)`: samples every player's
  `(X, Y, Z, last_place_name)` every 128 ticks.
  - `.name(map, x, y, z)` returns the nearest callout by a vote over the 7
    nearest samples.
  - Used for utility landings and other points that carry no callout.
- `area_of(map, pretty_place)`: groups pretty callouts into `A`, `B`,
  `Outside`, … for naming setups, from `MAP_AREAS`, which now lives in
  `parse_demo.py` and is imported here. On Nuke, Ramp and the lower level
  count as B. A few assignments are guesses: Admin, Mini, Lobby, Control,
  Locker room and Catwalk.

### 4.6 `services/viewer/build.py`: Python half of the viewer

**Constants**

- `UTIL_RADIUS_UNITS`: real-size circle radius per util type.
- `UTIL_NAME`.
- `REFERENCE_POINTS`: the `--debug` calibration markers.
- `STACK_MIN = 4` and `STACK_SHARE = 0.6`: setup naming.
- `DEFAULT_WEAPONS = {AK-47, M4A4, M4A1-S, AWP, FAMAS, Galil AR}`. Anything
  else counts as off-meta.

**Functions.** The "front end effect" column says which part of the page each
one feeds.

| Function | Produces | Front end effect |
| --- | --- | --- |
| `build_viewer(demo_paths, image_path, team, min_support, map_name, debug)` | The whole HTML string | Entry point. Defaults to the most common map and the team seen in the most demos. Assembles `data`. |
| `_points_for(records, round_meta, map, img_w, img_h, team, min_support, pistol_only, places)` | `DATA.all`, `DATA.pistol` | Real-size circles in the "all consistencies" view, the Consistencies list and tooltips |
| `_throw_list(items, round_meta, map, img_w, img_h)` | `throws[]` on every point | Flight paths, thrower and landing dots when you hover or pin; the pinned list; the context tooltip |
| `_path_px` | Flight path split per map level | Dashed flight lines |
| `_strat_display(records, round_meta, strats, …)` | Entries in `DATA.strats` (strat or CT setup) | Strat dropdown, utility dots, CT position markers, setup panel |
| `_strat_plan(side, sites)` | Name for T strats, and the fallback for CT | Dropdown label |
| `_setup_positions(s, round_meta, …)` | `(markers, spots, players, rounds)` | CT dots and ✕ marks, the "spot: holders" list, the round list with men down |
| `_setup_name(map, markers)` | `"CT A stack"` / `"CT A setup · 3A 2B · holds …"` / `"CT balanced setup …"` | CT setup names |
| `_area_count` | `"3A"`, `"1 Outside"` | Text inside setup names |
| `_defense_display(round_meta, defenses, …)` | Entries in `DATA.strats` with `kind: "defense"`, ids `"d0", "d1", …` | "CT defenses" group in the dropdown and its panel |
| `_take_display(records, round_meta, takes, …)` | Entries in `DATA.strats` with `kind: "take"`, `side: "T"`, ids `"x0", "x1", …`: `area`, `plan` ("T take: Ramp"), `points` (T utility landing in the take zone within `TAKE_WINDOW`, no repeat filter), `rounds`, `wins`, `round_plan` (per round: util count or "taken by fights, no util", plus the control hold); `ct/players/spots/round_info` empty | "T takes" optgroup in the dropdown; rendered like a T strat (`stratRoundChips`). A Ramp CT defense is an ordinary `kind: "defense"` with `exec_site: "Ramp"` |
| `_stack_display(records, round_meta, stacks, …)` | Entries in `DATA.strats` with `kind: "stack"`, ids `"k0", "k1", …` | "CT stacks" group in the dropdown and its panel (`renderStack`); the blue zones and rows on the overview (`currentStacks`, `drawStackZone`, `stackRow`); `round_plan` gives each round's "part of" text |
| `_retake_display(records, round_meta, retakes, …)` | Entries in `DATA.strats` with `kind: "retake"`, ids `"t0", "t1", …` | "CT retakes" group in the dropdown and its panel (`renderRetake`); routes, bombs and start dots on the map (`drawRetake`, `drawPlayers` with `m.retake`); `round_plan` gives each retake / save round's "part of" text (`extra_rounds` adds the saves and stack rounds to `round_ctx`) |
| `_area_label(map, area)` | `"A"` / `"Outside"` / a prettified raw callout | Stack names |
| `_player_profiles(round_meta, map, team, …)` | `DATA.players` | Players panel: spot badges, AWP badge, off-meta guns, ecos, map markers |
| `_weapon_class`, `_top_places` | Helpers | AWP / default / off-meta / pistol colours and spot percentages |
| `_round_context(round_meta, strats, map)` | `DATA.round_ctx` | The "part of: …" and T-exec timing lines in the hover tooltip for a pinned throw |
| `_replay_display(round_meta, map, img_w, img_h)` | The separate replays JSON, keyed `"<demo>#<round>"` | The 2D round replay. Drops players who are never alive (coaches); fills missing kill sides from the roster; projects shot tracers (`SHOT_RANGE`) and drops 0-damage hits; shortens weapon names (`_short_weapon`) and run-length encodes each player's remaining utility counts as icon stems + counts (`hold`, via `_pocket_items`) |
| `_rle`, `_json_for_script` | Helpers | Run-length health/weapon lists; script-safe JSON |
| `_round_outcomes`, `_team_side_round_counts`, `_mode`, `_mmss`, `_short_demo`, `_image_info` | Helpers | Win/plant counts, frequency denominators, `m:ss` times, demo labels, image size |

---

## 5. The `DATA` contract (Python → JS)

Every key the JS reads. Coordinates are radar pixels. Times are `"m:ss"`
strings unless the key ends in `_sec` or is `tsec`.

```jsonc
{
  "map": "de_nuke", "team": "counterstrike Team", "img_w": 1024, "img_h": 1024,
  "teams": {"clan": demos_seen},
  "radii": {"smoke": 144, ...},                  // legend text
  "all":    [Point],                             // consistency circles
  "pistol": [Point],                             // same, pistol rounds only
  "strats": [StratEntry | DefenseEntry],         // dropdown entries
  "players": [PlayerProfile],
  "round_ctx": {"<demo file>#<round>": RoundCtx},
  "replay_keys": ["<demo file>#<round>"],        // rounds that have a replay
  "stack_rule": {"players": 4, "seconds": 10},   // STACK_MIN_PLAYERS / _SECONDS
  "refs": [{"name","x","y"}]                     // only with --debug
}

Point (consistency) = { x, y, r /*px*/, type, team, side, place, title,
  support, demos, time, pistol, denom, freq, throwers:[[name,n]],
  sites:{A,B,none}, wins, world:[x,y,z], throws:[Throw] }

Throw = { key /*"<demo>#<round>", joins round_ctx*/, side, tsec, psec /*popped*/, land:[x,y],
  vs, demo /*short*/, round, pistol, thrown, pop, by, won,
  from:[x,y] /*thrower*/, path:[[[x,y],…]] /*segments*/,
  blinded:[{name,dur,who}] | null /*flash only*/ }

StratEntry = { id /*int*/, kind?: undefined, label, plan, side, support, demos,
  sites, rounds:["<demo>#<round>"], wins,
  points:[{x,y,type,place,title,count,time,throws}],
  ct:[Marker], players:[name], spots:[Spot], round_info:[RoundInfo] }  // these four are [] for T strats

DefenseEntry = same shape + { id:"d<n>", kind:"defense", exec_site:"A"|"B" },
  points also carry count_txt and after ("~3s after the exec starts")

TakeEntry = { id:"x<n>", kind:"take", area, plan /*"T take: Ramp"*/, label, side:"T",
  support, demos, sites, rounds, wins, pistol,
  points /*T utility in the take zone, no repeat filter*/,
  ct/players/spots/round_info empty,
  round_plan:{key: "T take: Ramp · 2 util · held 10s, 1 CT killed"} }

Marker   = { x, y, name, place, key, round, vs, exec, exec_kind, won,
             dead, died, killer }
Spot     = { spot, rounds, of, holders:[[name,n]] }
RoundInfo= { key, round, demo, vs, site, exec, exec_kind, won, alive,
             dead:[{name,died,place}] }

PlayerProfile = { name, sides: { "T"|"CT": {
  rounds, bought, spots:[[place,share]], awp, awp_spots, offmeta,
  offmeta_guns:[{weapon,share,rounds,spots}], eco,
  markers:[{x,y,place,weapon,cls /*awp|default|offmeta|pistol|pistolround*/,round,demo}] } } }

StackEntry = { id:"k<n>", kind:"stack", area, plan /*"CT stack: B"*/, label, side:"CT",
  support, demos, sites, rounds, wins, buys:{buy:n}, phases:{phase:n}, pistol,
  points /*CT util during the stacks repeated in 2+ of them, with count_txt, after*/,
  ct:[Marker + {stack:true, weapon, cls, buy, span}], players, spots,
  round_info:[{ key, round, demo, vs, won, site, pistol, from, to, dur, t0,
    size, phase, exec, exec_kind, exec_site, buy, equip, share, t_buy,
    players:[{name, weapon, cls, place}] }],
  round_plan:{key: "CT stack: B · eco · 0:10–2:06"},
  zone:{x, y, r} /*px, the overview circle*/ | null }

RetakeEntry = { id:"t<n>", kind:"retake", site, plan /*"CT retake on B"*/, label, side:"CT",
  support, demos, sites, rounds, extra_rounds /*saves + stack rounds*/, wins, outcomes:{outcome:n},
  odds:{"3v2":n}, together, buys:{buy:n},
  points /*repeated CT util, with count_txt, after*/,
  ct:[Marker + {retake:true, joined, entry, odds, start, outcome}] /*at the retake start*/,
  paths:[{key, name, joined, segs:[[[x,y],…]], end:[x,y]|null, died}] /*plant → death/end*/,
  bombs:[{x, y, key, round, planted}], players, spots /*came in from: {spot, rounds, of, holders}*/,
  round_info:[{ key, round, demo, vs, won, site, pistol, planted, start, left, odds,
    outcome, together, kills, deaths, buy, defuses:[{by, at, kit, taps, done}],
    players:[{name, joined, entry, commit, arrive, died}] }],
  saves:[{key, round, demo, vs, stack /*area label, or null for a save*/,
    alive, t_alive, planted, outcome, won}],   /*saves and "stack" rounds*/
  round_plan:{key: "CT retake on B · 3v2 · defused"} }

RoundCtx = { in:[{id,plan,kind,side}], t, ct, winner, site,
             exec, exec_sec, exec_kind, exec_site, buy:{T, CT} }

// Not in DATA: the "replays" JSON block, {"<demo file>#<round>": Replay}.
// All times are seconds after freeze end (numbers, not "m:ss").
Replay = { round, demo /*short*/, t, ct, winner, winner_side, reason, pistol,
  dt /*s per frame*/, n /*frames*/, end, exec, exec_site,
  players:[{ name, side, team, f:[x,y,yaw, x,y,yaw, …] /*one triple per frame,
             world yaw in degrees*/, hp:[[frame,hp],…], w:[[frame,weaponIdx],…],
             hold:[[frame, {items: [[iconStem, count], …]}],…] /*remaining utility as icon stems + counts, run-length; guns are not counted here*/,
             death /*frame*/ | null }],
  weapons:[name],                                   // indexed by w
  util:[{ type, by, side, own /*smoke buyer's side "T"|"CT"|null, smokes only*/, fk /*"inc"|"mol"|null, fires only: the grenade in the thrower's hand*/, bl:[[name,dur,who]] | null /*flash; who: enemy|team|self*/, t0 /*thrown*/,
          t1 /*popped*/, t2 /*faded*/, land:[x,y], r /*px*/, path:[[[x,y],…]] }],
  kills:[{ t, by, bys, who, whos, wpn, hs }],
  bomb: { t, site, by, at:[x,y]|null, defused, exploded } | null,
  stacks:[{ t0, t1, area, n }],                     // CT stacks, timeline marks
  retake:{ kind, t0 /*null if no retake*/, site, stack, odds, outcome,
           defuses:[{t, by, kit, taps, done}] } | null,   // timeline marks
  shots:[{ t, by, a:[x,y] /*shooter*/, b:[x,y] /*SHOT_RANGE along the aim*/,
           hit /*victim name*/ | null }],
  damage:[{ t, who, by, dmg /*> 0*/, hp /*left*/, wpn /*"world" if none*/, hs }] }
```

Round keys use the **full demo file name**, e.g. `"shiton.dem#12"`. `demo` in
Throw and RoundInfo is a *shortened display* name; don't use it to join.

---

## 6. Front end (the `_HTML` template in `build.py`)

It's a single raw string `_HTML = r"""…"""` at the bottom of `build.py`. Plain
HTML, CSS and ES2020 JS, with no libraries.

**Layout**

- `header` holds the team name, map and teams seen.
- `.wrap` holds `.mapbox#mapbox` (radar `<img>`, `<svg id="plot">`, the
  replay `<svg id="replay">` and its overlays `#rpTop` (title, clock,
  result, `#rpRoster`), `#rpFeed` (kill feed) and `#rpBar` (timeline
  `#rpSeek` + `#rpMarks`, controls)), the strat `.panel`, and `#playersPanel`.
- At 1100px wide and up, the panels fill the remaining width and the full
  window height, each scrolling inside. Below that they wrap under the map.
- `#tip` is the shared floating tooltip.

**Global state**

- `typeState`: utility type checkboxes.
- `pinned`: the clicked utility whose throws stay drawn.
- `shownPlayer` / `keptPlayer`: player being hovered / clicked in the Players
  panel.
- `stratSel`: the dropdown. Strats go first; defenses go into an `<optgroup>`.

**Render pipeline**

- `render()` is called on load and whenever a filter changes.
  - With a strat selected it calls `renderStrat(s)`, then `drawPlayerMarks()`.
  - Otherwise it uses `current()` (filters `DATA.all` or `DATA.pistol` by
    type and side, groups with `groupNear`, then filters by min support),
    then `drawUtil` per point, `drawRefs`, `restorePinned`, `renderList` and
    `drawPlayerMarks`.
- Grouping nearby utility (the `#groupNear` checkbox, on by default):
  `groupNear(pts)` merges points of the same type, side and team whose
  `world` landings are within `linkDist(type)` (the type's radius from
  `DATA.radii`, at least `GROUP_MIN_UNITS` = 220) and `GROUP_MAX_DZ` = 160 in
  height. Greedy, strongest first; a group stays compact (every member
  within twice the link distance). `mergeGroup(ms)` builds a point with the
  same fields as a consistency Point plus `group: true, members`: throws
  concatenated, `support`/`demos`/`pistol`/`wins` from distinct round keys,
  `sites` from `round_ctx`, `time` from the throws' `psec` median. Groups are
  cached by member ids (`groupCache`) so they are the same object on every
  render, which `restorePinned` and `markPinned` rely on. `drawUtil` draws
  every member circle in the one `.util.grp` group, each attached to the
  group point. The strat views (`drawDot`) are not grouped.
- `renderStrat(s)`: `drawDot` for each `s.points`, `drawPlayers(s)` for the CT
  markers, `restorePinned`, and `renderStratList(s, pts)`.
  `renderStratList` calls `renderSetup(s, el)` for CT entries.
- `plot.innerHTML = ""` wipes the SVG on every render. Anything that must
  survive a re-render has to be redrawn from `render()`. `restorePinned` and
  `drawPlayerMarks` exist for that reason.

**Interaction functions**

- `hoverUtil(p, on, from, now)`: the one hover effect, used by map circles
  and list rows alike. A pinned utility's throw paths only call
  `keepHover(p)` on enter (cancel a pending un-hover if `p` is already lit)
  and `hoverUtil(p, false)` on leave: they must never **start** the
  spotlight, or crossing a thin path dims and undims the whole map. Points remember their
  SVG group (`p._g`) and list row (`p._li`), set in `attach` and
  `wireUtilItem`. It tracks the lit utility in `hovered`; `setHover(p, on,
  from)` does the actual work.
  - Adds `.hot` to the group, `.isolating` to `#plot` (hides every other
    `.util`), `.spot` to `#mapbox` (dims the radar), `.hot` to the row and
    `.hovering` to `#list` (fades the other rows).
  - The hot group shows its `.pulse` ring and `.callout` name
    (`hoverDecor`). It is **not** moved to the front (the others are hidden
    anyway, and moving it re-fires leave/enter: flicker).
  - Previews the hovered utility's throws; on leave the pinned one's throws
    come back. From the map it scrolls the row into view (wide layout only).
  - Leaving is deferred by `UNHOVER_MS` (80ms) and cancelled by the next
    enter, so moving between a group's circles, onto the pinned throw paths
    or straight to another utility never blinks the spotlight off. Pass
    `now = true` to unlight at once (`openReplay`). `render`/`renderStrat`
    reset `hovered` when they wipe `#plot`.
- `attach(circle, point, tipFn, group)`: wires the utility's `<g>` once
  (`grp._wired`), not each circle → `hoverUtil`, tooltip, click calls
  `pin(p)`. A group has several circles; per-circle enter/leave flickered.
- `wireUtilItem(row, p)`: list rows (`.item.u`) → `hoverUtil`, click pins,
  round chips. `markPinned()` marks the pinned row.
- `roundChips(p)`, `stratRoundChips(s)`, `wireChips(el, p)`: the `▶ R#`
  `.rnd.play` chips; click calls `openReplay(key, hlFor(p, key))`.
  `watchThrow(p, t)` does the same for one pinned throw (rows and map paths).
- `drawUtil(p)`: a real-size consistency circle plus the support number.
  `drawDot(p, n, tipFn)` is the strat-view dot.
- `drawThrows(p, focus)` draws one `<g class="thr">` per throw: path, wide
  invisible hit-stroke, landing dot, thrower dot and a name label.
  - The throws are hoverable only when `p` is pinned. Hovering calls
    `focusThrow(i)` (a class toggle, no redraw) and
    `throwContextTip(p, t)`, which reads `DATA.round_ctx[t.key]`.
- `showPinned()`: the pinned throw list. Its rows also call `focusThrow`.
- `throwLine`, `blindLine`, `flashSummary`, `throwsTip`, `details`,
  `showTip`, `showStratTip`: tooltip and list text.
- `drawPlayers(s)`: CT markers, a dot if alive and an ✕ if dead before the
  exec. Hover calls `focusRound(key)`, which fades other rounds' markers.
  The round chips in `renderSetup` do the same.
- `renderPlayers()` builds the Players panel.
  - Spot badges, plus a second spot if it's played at least
    `ALT_SPOT_MIN` (20%) of rounds.
  - A scope "AWP" badge only when `awp ≥ AWPER_MIN` (30%).
  - Off-meta guns with where they're played, and the eco share.
- CT stacks: `currentStacks()` (overview stacks under the side and pistol
  filters, **never** the min-support filter), `drawStackZone(e)`,
  `stackRow(e)`, `hoverStack(e, on)` (stackers' dots in `#stkmarks`),
  `openStack(s)` (selects it in the dropdown), `stackTip`, `stackLine`,
  `renderStack(s, el)` and `buyBadge` / `buyBadges` (`BUYCOL`, `BUYNAME`).
  Don't move a hovered zone to the front on hover: re-appending the node
  under the pointer makes Chrome send the click to the parent.
- CT retakes: `drawRetake(s)` (dashed routes per CT, dotted if they didn't
  go for it, ✕ where they died, red bomb squares; all `.plr` with
  `data-key` so `focusRound` fades other rounds), `retakeLine`,
  `renderRetake(s, el)` (summary, "came in from", one row per retake, the
  saves), `OUTCOME_NAME`. The replay timeline marks the retake start and
  each defuse attempt.
- `drawPlayerMarks()` draws the hovered or kept player's 20s samples
  coloured by `WCOL`. `pside()` is the panel's T/CT toggle.
- Helpers:
  - `svgEl`, `esc` (always escape demo-derived strings), `placeTip`, `pct`,
    `spotsTxt`, `wl`, `execTxt`.
  - `playerColor(s, name)`: a stable colour from `s.players` order.

**Smoke fill**: a smoke floods the open floor around where it popped and
stops at walls (like the game), drawn as puffs inside a masked shape.
`walkMask()` reads the radar image (`<img alt="map">`) into an `Uint8Array` of
floor pixels (any pixel brighter than `WALK_MIN`). `smokeFill(cx, cy, r)`
floods the floor with a Dijkstra (16-way, no cutting wall corners) up to
`SMOKE_FILL` x the cloud's area and never past `SMOKE_REACH` radii of walk
distance; it returns `{cells, dists, done, ww, ox, oy, D}` (cells in distance
order). Distances are near-Euclidean, and the cloud's edge is lumpy: pixels
are ranked by walk distance divided by a gentle bumpy factor around the pop
(`SMOKE_LUMP`, fraction of radius), so on open floor the cloud is a lumpy
circle. `SMOKE_FILL` (1.5) and `SMOKE_REACH` (3.0) are fixed. `smokeImages(F, col)` builds the mask image, the edge image and
`SMOKE_STAGES` stage images (prefixes of `cells`, each a soft blurred white
shape; the last stage is the full fill). The mask `<image>`'s href is swapped
to the next stage over `SMOKE_BLOOM` seconds, so the bloom grows along the
floor; the edge image shows only once the bloom is done. Filled smokes draw
soft `rpSmkPuffCT`/`rpSmkPuffT`-gradient puffs (and a base rect), not the flat
round-cloud circles. The colour follows the smoke's original owner (buyer),
not the thrower: a CT smoke is cool blue-grey and a T smoke is warm dusty
brown, and both fade to grey over the smoke's life (a `saturate` feColorMatrix
filter on the cloud, driven from the frame update).

**2D round replay** (the section after the tooltip helpers)

- `replays()` parses the `#replays` JSON on first use. `REPLAY_KEYS` (from
  `DATA.replay_keys`) decides which chips are playable.
- State is the `RP` object: `key, r, t, dur, playing, speed, hl, els`.
- `openReplay(key, hl)`: `buildReplay(r)` creates every SVG element once
  (players, utility, bomb, roster, timeline marks), then `.replaying` on
  `#mapbox` cross-fades `#plot` out and `#replay` plus the `.rp-ui`
  overlays in. `closeReplay()` reverses it.
- `hl = {type, title, items:[{by, tsec}]}`: the throw(s) clicked from.
  `isHl(u)` matches a replay grenade to it (same type and thrower, thrown
  within 1.5s); that grenade and its thrower get white rings.
- `rpDraw(t)` only updates attributes: players are interpolated between
  frames by `posAt(p, t)` (a jump over 40px, e.g. a Nuke level change, snaps
  instead), yaw on the short arc; weapon comes from the run-length list via
  `rle`, health from `hpAt(P, t)` (the sampled frames corrected by every
  `damage` hit since the last frame, so it drops at the exact hit).
- Effects built once in `buildReplay` and timed in `rpDraw` (lifetimes in
  `SHOT_LIFE`, `HOLE_LIFE`, `POP_LIFE`, `REACH_LIFE`, `MOLLY_SPREAD`):
  - Shot tracers (`els.shots`): a moving tip and fading tail from `a` to the
    victim (`posAt` at the shot) or `b`.
  - Smokes: puffs inside a `<g>` masked by `<mask id="rpSmk<i>">`. Every
    shot whose line crosses the cloud while it's up (`chord()`) gets a black
    line in the mask, which thins out over `HOLE_LIFE`: the bullet hole.
    Filled smokes draw no rings at all (no poof, no timer); only the `ttxt`
    seconds-left text. The round fallback (when `smokeFill` returns null)
    keeps the poof ring and the timer ring.
  - Molotovs: same floor fill as smokes (`smokeFill` with a per-kind option,
    `FIRE` table: incendiary = `{ fill: 0.67, reach: 1.6, lump: 0.03, low: 0, spread: 1.2 }`, molotov = `{ fill: 1.0, reach: 2.2, lump: 0.12, low: 1.0, spread: 1.8 }`), drawn as puffs inside the same `<mask>`, blooming over the fill's own spread time. The grenade in the thrower's hand decides the kind (`u.fk`, from the parser): a CT incendiary is smaller, round and even (blue rim at the base, `rpFireInc` flames, white-blue flash pop, 5.5 s fallback life), a T molotov is ~1.5x the area, irregular (`rpFireMol` flames, dark smoke haze, glass-shatter shard pop, 7 s fallback life). Filled fires draw no circles (no timer ring); only the `ttxt` seconds-left text. The round fallback (when `smokeFill` returns null) keeps the old spread-over-`MOLLY_SPREAD` flames.
  - Smokes also get `blasts`: every HE that pops in or near the cloud while
    it's up adds a circle filled with the `rpHeHole` gradient to the mask,
    centred on the end of the HE's flight path, `HE_CLEAR_UNITS` in radius.
    It opens by `HE_OPEN`, holds until `HE_HOLD` and refills by `HE_REFILL`.
  - Flashes: `burst`, a `reach` ring out to the farthest blinded player, and
    `links` (line + label) to the players blinded.
  - HEs: `blast` (a circle filled with the `rpHeBlast` gradient, whose
    opacity follows `heShare(f) = exp(-4.5 f²)`, the game's Gaussian damage
    falloff with σ = radius/3), `core`, a `shock` ring out to the radius, and
    `links` to the players hurt. The two gradients are made in
    `buildReplay`'s `<defs>`. The consistency view's HE circles use the
    same falloff via `heFalloffGrad()`, which keeps its gradient in a hidden
    SVG of its own because `#plot` is wiped on every render. That holder
    needs its zero size and `pointer-events:none` in its **inline style**
    (see the `svg {…}` gotcha in §7).
  - Players: `hit` ring after damage, `bt` blind countdown text, damage
    numbers in `els.pops` that float up from the victim.
- **Show/hide in the replay with `style.display = on ? "inline" : "none"`**,
  never `""`: the elements are created with a `display="none"` attribute,
  and clearing the inline style falls back to it, so `""` keeps them hidden.
  `rpLoop` drives it with `requestAnimationFrame`; `play`, `pause`, `seekTo`.
- Kill feed: `rpDraw` shows the kills of the last 6s (at most 5) and only
  rewrites `#rpFeed` when their signature (`RP.feedSig`, the kill times
  joined) changes. To force a redraw (`seekTo`, `openReplay`) set
  `RP.feedSig = null`, **never `""`**: an empty feed's signature is `""`, so
  `""` left the old kills on screen after seeking back to a moment with none.
- Keys while a replay is open: space, ←/→ (5s), Esc.
- `ROUND_TIME = 115` and `BOMB_TIME = 40` drive the clock.

**CSS conventions**

- State lives in classes: `.isolating`/`.hot`, `.spot`, `#list.hovering`,
  `.item.u.pinned`, `.round-focus`/`.on`, `#throws.focusing`/`.thr.on`,
  `.player.on`, `#mapbox.replaying`, `.rnd.playing`.
- An `#id` rule beats `.mapbox.replaying .rp-ui`, so state overrides for an
  overlay need the id too (e.g. `.mapbox.replaying #rpBar`).
- `#strat` (the dropdown) is held to its panel's width
  (`flex:1 1 0; width:100%; min-width:0`). Without it the long option labels
  stretch it under the Players panel and only its left edge is clickable.
- Colours: `COLORS` per util type, `PLAYER_COLORS`, `WCOL` per weapon class,
  `.w` and `.l` for won and lost.

---

## 7. Working rules and gotchas

- **The page-wide `svg { position:absolute; inset:0; width:100%; height:100% }`
  rule applies to every SVG on the page**, not only the map layers. CSS
  beats `width`/`height` attributes, so a helper SVG added anywhere (a
  `<defs>` holder on `body`, an icon) silently covers the whole window and
  swallows every click and hover. Give such SVGs their size and
  `pointer-events:none` in an inline `style` (as `heFalloffGrad` does), or
  `position:static` like `.badge svg`. Symptom: nothing on the page reacts.
- **Don't move a hovered SVG node** (`appendChild` to bring it to the front)
  in a handler that also wants its click: Chrome then sends the click to the
  parent. The CT stack zones skip the bring-to-front for this reason.

- **Editing the template:** `_HTML` is an `r"""` string and the HTML is made
  with `.replace`, **not** f-strings or `.format`. JS template literals
  (`${…}`) are therefore safe, but **never** turn `_HTML` into an f-string.
  `__IMG_SRC__`, `__REPLAYS__` and `__DATA__` are the only placeholders, and
  each must appear exactly once (`__REPLAYS__` before `__DATA__`).
- Don't write a literal script tag in a Python string or comment in
  `build.py`: the JS check below splits the file on it.
- **Check the JS after every template edit.** There is no build step, so a
  syntax error only shows up in the browser. Run this (it writes to a
  temporary folder):
  ```bash
  PYTHONIOENCODING=utf-8 .venv/Scripts/python -c "s=open('services/viewer/build.py',encoding='utf-8').read();print(s.split('<script>')[1].split('</script>')[0].replace('__DATA__','{}'))" > "$TMP/v.js" && node --check "$TMP/v.js"
  ```
  Use `PYTHONIOENCODING=utf-8`: the template contains `✕`, `·`, `→`, and the
  default Windows console encoding (cp1252) crashes on them.
- **Checking it in a browser:** build into a temporary folder with
  `--out <dir>\viewer.html`, serve that folder with
  `python -m http.server 8765 --bind 127.0.0.1`, and open
  `http://127.0.0.1:8765/viewer.html`. Pages opened through `file://` may not
  run their scripts in some tools. Stop the server when done.
- **Adding data to the page:**
  1. Add the field to the parser dataclass.
  2. Copy it in `build_records` → `RoundMeta` or `UtilRecord`.
  3. Emit it from the right `build.py` helper.
  4. Read it from `DATA` in JS.
  5. Document it in §5 here and in the README.
- **Times:** `time_in_round`, `throw_time` and `exec_time` are seconds after
  freeze time ended. Display them with `_mmss`.
- **Sides swap at half.** Always attribute by clan using `t_team`/`ct_team`
  per round, never by side alone.
- **`support` always counts distinct `(demo, round)` pairs**, never raw throw
  counts.
- **Batch tick queries.** Collect ticks and call `parse_ticks(…, ticks=[…])`
  once. Per-round calls are very slow.
- **demoparser2 columns drift between versions.** Use `_pick` with candidate
  names and check with `inspect`. Known-good props include `X Y Z team_num
  is_alive last_place_name inventory team_clan_name`. `player_death` with
  `player=[…]` gives `user_X`, `user_last_place_name` and so on.
- **Small samples:** with 2 demos many thresholds sit near their minimum
  (`REACT_MIN_SHARE`, `need = max(2, …)`). "No consistent pattern" is a valid
  result. Don't lower thresholds to invent patterns.
- `viewer/__main__.py` defaults `--min-support` to 2; `build_viewer` defaults
  to 3.

---

## 8. Adding a map

Every map-specific table needs an entry:

1. `geo.MAP_RADAR`: fit `pos_x`, `pos_y` and `scale` against the radar image.
   Add `lower` and `split_z` for multi-level maps. Use `--debug` with
   `build.REFERENCE_POINTS` to check the fit.
2. `parse_demo.MAP_SITES`: A/B world centroids. Read them from plant
   positions in a demo.
3. `parse_demo.MAP_AREAS`: callout → area, for setup names and CT stacks.
   Without it every callout is its own area, so stacks are only found when
   4 CTs share one callout.
4. `build.REFERENCE_POINTS` (optional): debug markers.
5. A radar image in `assets/`. Pass it with `--image`.

Without these, plants keep their raw site ids, nothing is plotted
(`world_to_pixel` returns None), and setup names fall back to raw callouts.

---

## 9. Ideas already raised but not built

- Show CT defenses and player profiles in the `services.analysis` CLI and
  JSON.
- Cache parsed demos, so a build doesn't parse every demo twice.
- Replay: the dropped bomb / carrier, a zoom on the lower level, and
  lazy-loading replays per demo to keep the page small with many demos.
- More maps (§8).
- `RoundInfo.is_pistol` from the money (as `_team_economy` does) instead of
  the round number: in `demos/1-4902ace4-…` the real second-half pistol is
  round 12 and round 1 is a force buy, so that demo's warmup isn't two rounds.
- CT stacks: split a stack area by buy, and stacks for the T side.
- CT retakes: group by approach route (not only per CT entry callout), T
  post-plant positions, and retake utility timed relative to the start in
  the replay.
- The planned phases: Faceit ingest, the database through `packages/schema`,
  an API, a web GUI and a Discord bot.
