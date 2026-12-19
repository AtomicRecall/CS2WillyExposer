# CS2WillyExposer

Faceit team **stratbook** — scrape a team's CS2 demos, parse them, and surface
recurring strats (repeated pistols, repeated site execs with the same smokes/
flashes). Full design lives in the approved plan file under `.claude/plans/`.

## Current state

A **standalone demo parser** (no database, no Faceit, no Discord, no web). Point
it at a local `.dem` file and see exactly what information it extracts. The rest
of the pipeline (Faceit ingest, strat clustering, API, web GUI, Discord bot) is
planned but not built yet.

## Setup

Requires Python 3.11+ (tested on 3.12).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r services\parser\requirements.txt
```

## Run

From the repo root, using the venv's Python. Give it a single `.dem` **or a
whole folder** of demos:

```powershell
.venv\Scripts\python -m services.parser summary demos
.venv\Scripts\python -m services.parser summary path\to\match.dem
```

When pointed at a directory it parses every `.dem` inside (add `-r` to recurse
into subfolders), prints each match, and finishes with an aggregate line. A
demo that fails to parse is reported and skipped — the rest still run. Use
`--rounds` to force full per-round detail in batch mode (it is on automatically
for a single demo), and `--json out.json` to dump everything as JSON.

### Two modes

- **`summary`** — normalized, readable breakdown: per round, the winner, whether
  it's a pistol, bomb plant (time + raw site), every utility detonation (type,
  thrower, position, time-in-round), and every kill.

  ```powershell
  .venv\Scripts\python -m services.parser summary match.dem
  .venv\Scripts\python -m services.parser summary match.dem --json out.json
  ```

- **`inspect`** — raw dump of what `demoparser2` actually returns for this demo:
  the header, the full list of game events present, and sample rows (with real
  column names) for each interesting event plus `parse_grenades()`. Use this to
  confirm field names before trusting the summary — demoparser2's columns can
  vary between demo versions.

  ```powershell
  .venv\Scripts\python -m services.parser inspect match.dem
  .venv\Scripts\python -m services.parser inspect match.dem --json raw.json
  ```

## What it extracts (summary mode)

| Field | How |
| --- | --- |
| Map, tickrate | `parse_header()` |
| Rounds | `round_freeze_end` anchors each round; knife + restart dropped (`--skip`, default 2); `round_end` matched by tick window |
| Pistol rounds | round 1 and first round of 2nd half (MR12/MR15) |
| Winner / reason | `round_end` (`winner` is a `T`/`CT` string) |
| Bomb plant | `bomb_planted` + planter position → site **A/B** (tick, time-in-round, raw id, x/y/z) |
| Utility | `smokegrenade_detonate`, `flashbang_detonate`, `hegrenade_detonate`, `inferno_startburn`, decoy — type, thrower, x/y/z, time-in-round |
| Flash blinds | `player_blind`, matched to its flash by entity id + tick — who was blinded, for how long, and whether they were an enemy, a teammate or the thrower |
| Kills | `player_death` — attacker/victim + sides, weapon, headshot |
| Team buy | each side's money, money spent and equipment value during buy time → **pistol / eco / half buy / force buy / full buy** (see below) |
| CT stacks | 4+ living CTs in one map area (A, B, Outside, …) for 10s+ (and no T contact in the first 45s), with who stacked, where, what they held, and whether it formed before the exec, after it, or after the plant |
| CT retakes | after each plant: which CTs went for the bomb, from where, with what odds, defuse attempts (`bomb_begindefuse`), and how it ended — or that they saved |
| T takes | T utility thrown at a take zone (e.g. Ramp on de_nuke), or the Ts controlling the zone by fights: 2+ T grenades in the zone in the first 45s, or 2+ living Ts in it with no CT for 5+ seconds in a row — the area is denied to the CTs |

Positions are raw Hammer units (Z is vertical).

### Team buy (economy)

Each side's buy is read during buy time (freeze end, +10s, +20s): money
spent so far, the money they had, and each player's best equipment value.
Per team, in this order:

- **pistol round**: at most $1000 a player (pistol-round money). This reads
  the money, not the round number, so it is right in overtime too.
- **full buy**: average equipment value $3800+ (rifles, armour, utility).
- **eco**: average equipment under $2000 and either at most one player with a
  primary gun (bad guns) or under 25% of their money spent (next to nothing
  put into the round).
- **force buy**: 60%+ of their money spent: everything on one round.
- **half buy**: the rest, a partial buy of about half what a force would spend.

Thresholds are `FULL_BUY_EQUIP`, `ECO_EQUIP`, `ECO_MAX_PRIMARIES`,
`ECO_MAX_SHARE`, `FORCE_SPEND_SHARE` and `PISTOL_MONEY` in
`services/parser/parse_demo.py`.

### CT stacks

A CT stack is 4 or more living CTs in the same map area for 10 seconds or
longer. Areas come from `MAP_AREAS` in `parse_demo.py` (on Nuke: A, B with
Ramp and the lower level, Outside; spawns are ignored). Positions are sampled
twice a second, and a dip under 2s (someone stepping over a callout line)
doesn't break a stack. A stacker is a CT who was in the area for at least half
of it. Each stack records its start, end, size, who stacked (median position,
callout, the gun they held and their equipment value when it formed, picked-up
guns included), and when it formed: before the T exec, after it, or after the
plant. Tunable: `STACK_MIN_PLAYERS`, `STACK_MIN_SECONDS`, `STACK_GAP`,
`STACK_HZ`. A stack is dropped when the Ts were on the stackers in the first
45 seconds of the round — shooting them (damage or a kill) or throwing a
flash, HE or molotov within 500 units of a stacker — during the part of the
stack that falls in that window; stacks contested only after 45 s (or never)
stay. Tunable: `STACK_CONTACT_WINDOW`, `STACK_CONTACT_UTIL_RANGE`.

### CT retakes

For every planted round with a CT still alive, the parser follows each CT
from the plant until the defuse, the explosion or the round end. A CT **goes
for the bomb** when they get 250+ units closer to it than they were at the
plant, reach the site (its callout or 350 units of the bomb), or are killed
by a T within 1000 units of it. The round is a **retake** when a CT went for
it and there was a fight (a CT-vs-T kill), a defuse attempt or a defuse;
otherwise the CTs **saved**.

**A CT stack is never counted as a retake.** While a CT is part of a CT stack
after the plant (e.g. the B stack in Tunnels/Decon on Nuke), moving around
inside it or dying in it doesn't count; only stepping onto the site or
starting a defuse does. Once the stack breaks up, "closer" is measured from
where they were then. A death only counts when the CT had already moved
toward the bomb, and nothing counts once there's less than 5s left (no time
to defuse with a kit). A round where the CTs held a stack after the plant and
never went for the bomb is marked as a **stack**, not a retake or a save.

A retake records when it started (first CT
going or defuse attempt), the bomb time left, the odds then (e.g. 3v2),
whether the CTs went in together (within 5s of each other), each CT's route,
the callout they came from and when they died, the defuse attempts (one
player's repeated taps fold into one, with the count and whether they had a
kit), the kills and deaths, and the outcome: defused, bomb exploded or all
CTs died. Tunable: `RETAKE_CLOSE_IN`, `RETAKE_SITE_RANGE`,
`RETAKE_FIGHT_RANGE`, `RETAKE_TOGETHER`, `RETAKE_MIN_LEFT`.

## Consistency analysis (cross-demo)

Find what a team does **repeatedly across matches** — consistent utility and
recurring strats:

```powershell
.venv\Scripts\python -m services.analysis demos
.venv\Scripts\python -m services.analysis demos --team "counterstrike Team"
.venv\Scripts\python -m services.analysis demos --json findings.json
```

It parses every demo in the folder, attributes each utility throw to the team
that threw it (via `team_clan_name`), buckets landing positions into a spatial
grid, and reports two things per team/map/side:

- **Consistent utility** — the same smoke/flash/molotov/HE landing in the same
  grid cell across many rounds (with how many demos, median landing position,
  median time-in-round, and how often on pistol rounds). This is "they throw
  this smoke here again and again."
- **Recurring strats** — rounds whose utility fingerprints are similar are
  clustered together; each cluster reports its size, which demos/rounds, the
  plant sites hit, and the shared "signature" cells.
- **CT stacks** — every CT stack, grouped by area, with the CT buy of each
  one. There is no support threshold here: a stack seen once is still listed.
- **CT retakes** — every retake per bomb site, with outcomes, odds, where the
  CTs came from, how often they went in together, repeated CT utility, each
  round's retake, and the rounds they saved instead. No support threshold.
- **T takes** — every take of a map area (e.g. Ramp on de_nuke): 2+ T
  grenades in the zone in the first 45s, or the Ts holding the zone by
  fights (2+ living Ts in it with no CT for 5+ seconds in a row, within the
  first 45s), grouped by team and area, with the rounds and types thrown. No
  support threshold; takes are attributed by team, never by side.

The team that appears in the most demos is flagged as the likely target (your
opponent collection should be many matches of one team). `support` always
counts distinct `(demo, round)` occurrences. Tuning flags: `--min-util`,
`--min-strat`, `--sim` (fingerprint similarity, default 0.4), `--cell` (grid
size, default 200). **"No consistent pattern" is a valid result** — thresholds
favour missing a weak pattern over inventing one.

## 2D map viewer (lightweight GUI)

Plot the consistencies on the map's radar instead of reading raw numbers:

```powershell
.venv\Scripts\python -m services.viewer demos --image assets\nuke.png --team "counterstrike Team"
```

This writes a single self-contained `viewer.html` (the radar image is embedded —
no server, no internet needed) — open it in any browser. It shows each
consistent utility throw as a dot on the map:

- **Colour** = type (smoke/flash/HE/molotov/decoy), **size** = how often it recurs.
- **Toggle** Every round vs **Pistol rounds**, filter by **side** (T/CT), turn
  utility types on/off, and raise the **minimum support**.
- **Group nearby utility** (on by default): utility of the same type and side
  that lands next to each other (within the utility's radius, at least 220
  units, on the same map level) is merged into one entry. Its circles are
  still drawn at real size, but they hover, pin and list as one, with the
  rounds, throws and numbers combined and a "N nearby spots grouped" line.
  The minimum support applies to the group. Untick it to see every grid cell
  separately.
- **Hover** a dot for frequency (`x / N rounds`), number of demos, median time
  into the round, pistol count, and the raw world position.
- A side list mirrors the dots in text. **Hover** a utility in the list (or on
  the map) to spotlight it: the radar dims, every other utility hides, the
  hovered one pulses and is named on the map, its throws are previewed with
  paths running from thrower to landing, and the matching list row lights up
  (hovering on the map scrolls the list to it). **Click** a utility (on the map or in
  the list) to pin it: every individual throw is drawn (dashed flight path,
  white dot = thrower, coloured dot = landing). Hover one of those throws on
  the map (or in the pinned list) to focus it: the thrower's dot is named on
  the map, and the tooltip gives the context — who threw it and when, the
  round, opponent and result, when the T exec came and onto which site (and
  how long before/after it this was thrown), where the bomb went, and which
  recurring strats, CT setups and CT defenses that round is part of.
- **2D round replay** — every utility in the list has **▶ R#** round chips
  (and so do the pinned throws, the rounds of a strat and the rounds of a CT
  setup). Click one and the static map cross-fades into a replay of that
  whole round on the same radar, from freeze end to just after the round
  ends: every player (T orange, CT blue) with their view direction and name,
  grenades flying along their real flight paths, smokes and fires for as
  long as they really lasted, flash blinds, kills (✕ where a player died plus
  a kill feed), the bomb with its timer, and the round result. The top right
  has the round clock (C4 timer after the plant) and both rosters with health
  and weapon; the bottom bar has play/pause, ±5s, ½×–4× speed and a timeline
  marked with kills, the T exec, the plant, any CT stack, the CT retake start
  and each defuse attempt (green when it defused), and the throw you
  clicked from (that grenade and its thrower are ringed in white). Keys:
  space, ←/→, Esc to go back to the map. What the replay draws:
  - **Kill feed:** the kills of the last 6 seconds (at most 5), at the tick
    they happened. Each entry is a small card showing both players (attacker
    and victim, colored by side), the weapon as an SVG icon (fallback word for
    world deaths) and the kill type — `Headshot` / `Bomb kill` / `World death` /
    `Kill`. The highlighted entry (a member of your team dying) keeps its red
    outline. It follows the timeline: jump back with −5s or the slider and
    kills that haven't happened yet disappear.
  - **Gunshots:** a tracer for every shot, from the shooter's eye along
    their aim (red when it hit someone, and then it ends on them). Demos
    have no impact points, so a miss is drawn 1400 units long
    (`SHOT_RANGE` in `build.py`) and doesn't stop at walls.
  - **Damage from anything** (guns, fire, HE, the bomb, falling): health
    drops at the exact hit, a red ring flashes on the player, a number
    floats up (`◎` for headshots), and the roster bar leaves a pale
    "just lost" chunk that drains away.
  - **Smokes:** a poof when it pops, then a cloud for as long as it really
    lasted, with a ring that empties and the seconds left. Bullets that
    cross the cloud cut a hole along their path that closes again in about
    1.4s, like in the game. An HE that goes off in or next to the cloud
    blows a round hole (about 170 units) around where it went off. The hole
    stays open for about a second, then the smoke rolls back in by about
    3.2s. The cloud is blue-grey for a CT-bought smoke and dusty brown for
    a T-bought one (by the original owner, not the thrower) and fades to
    grey as it dies.
  - **Molotovs:** the fire floods the open floor around where it landed up to
    the walls (same Dijkstra fill as smokes), blooming along the floor over a
    couple of seconds, with a blue rim at the base and a white-blue pop flash
    for incendiary grenades, and an orange/yellow violent flicker with a
    glass-shatter pop for molotovs (the grenade in the thrower's hand decides,
    read from the demo). The seconds-left text shows in the middle.
  - **Flashes:** a white burst, a dotted ring out to the farthest player it
    blinded, and a line to each blinded player with how long (yellow enemy,
    red teammate, grey self). Blinded players turn white and count down
    `blind 2.3s` under their dot and in the roster.
  - **HEs:** a fireball shaded by the real damage falloff. In the game, HE
    damage drops off as a Gaussian (σ = radius / 3): close to full damage
    near the middle, about 60% at a third of the way out, almost nothing at
    the 350-unit edge. A thin shock front runs out to the edge, and a line
    goes to each player it hurt, with the damage. Walls block HE damage, and
    the radar can't show that, so the lines to the players it hurt are the
    real answer. HE spots in the consistency view use the same falloff shading.

  - **What they're holding:** above each player, small SVG icons for the active
    item in hand (gun, knife or utility) plus the remaining utility counts in
    their pocket (e.g. an AK-47 icon followed by a HE and Flashbang icon with
    `x2`/`x1` count labels). Shown while alive; hidden once dead. Items without
    an SVG fall back to plain text. The roster chips in the top right show the
    same active item as an icon next to the HP number (with a blind-countdown
    prefix when blinded, and `dead` once killed); world deaths keep their word.

  Players are sampled 4× a second (`REPLAY_HZ` in
  `parse_demo.py`) and smoothly interpolated. Replays add a few MB to the
  page; build with `--no-replay` for a light page.
- **Strat selector** — a dropdown of the recurring strats found across the
  demos. Pick one and the map shows only that strat's signature utility (how
  many of the strat's rounds each throw appears in, with timing), plus its
  round list, plant sites and **win rate**. Choose "all consistencies" to return
  to the frequency view.
- **Players panel** (beside the Strat box, T/CT toggle) — per player, badges
  by the name: their main spot 20s into the round (plus a second spot if they
  play it 20%+ of rounds), and a scope **AWP** badge only for AWPers (AWP in
  30%+ of buys, with where they play it). Below that, how often they buy an
  **off-meta** gun (anything
  but AK-47, M4A4, M4A1-S, AWP, FAMAS, Galil AR) — broken down by gun with
  where they play each one — plus how often they are on a pistol-only eco.
  Pistol rounds are left out of the weapon stats. Hover a player to plot their
  spots on the map coloured by weapon (green AWP, white default, orange
  off-meta, grey eco, hollow = pistol round); click to keep them shown.
  Sample time is `PROFILE_AT` in `parse_demo.py`; the default guns are
  `DEFAULT_WEAPONS` in `services/viewer/build.py`.
- **CT defenses** (own group at the bottom of the strat dropdown) — one per
  exec site: every CT round where the T side executed onto A (or B) **into
  CTs**, meaning at least 2 living CTs were on that site (its area, so e.g.
  Ramp counts for B on Nuke) when the exec started. An exec onto an empty or
  lightly held site is not a defense. Each comes with the CTs' positions at the exec, the spots they hold from exec to exec (and who
  held them), the CT utility thrown back within 20s of the exec that repeats
  across those execs (in at least 20% of them and 2+ rounds, with how long
  after the exec it is thrown), and the win rate. The exec's site is where the
  bomb went, or for an unplanted round the site nearest where the exec
  utility landed. Tunable: `DEFENSE_MIN_ON_SITE` / `REACT_TO` / `REACT_MIN_SHARE` in
  `consistency.py`, `EXEC_SITE_RANGE` in `parse_demo.py`.
- **CT stacks** (blue, shown **regardless of the minimum support**) — every
  CT stack (4+ CTs in one area for 10s+) appears on the map as a dashed blue
  zone labelled `B stack ×3`, and as a row at the top of the Consistencies
  list with its rounds and the CT buy of each (pistol round, eco, half buy,
  force buy, full buy). Hover the zone or row to see where the stackers stood
  (ringed by weapon: green AWP, white default, orange off-meta, grey pistol);
  click it to open the stack. It also has its own group in the strat
  dropdown, one entry per area: the stackers' positions per round, the spots
  they stack and who, the buy breakdown, and every round with its time span,
  size, whether it formed before the exec / after it / after the plant, each
  stacker's gun, the CTs' gear and share of money spent, and the T buy. CT
  utility thrown during the stacks that repeats from stack to stack is
  plotted like a strat's utility. The 2D replay marks the stack on the
  timeline, and a throw's context tooltip shows both teams' buys and any
  stack that round was part of.
- **CT retakes** (shown **regardless of the minimum support**) — their own
  group in the strat dropdown, one entry per bomb site. The map shows every
  retake at once: each CT's route from the plant (dashed; dotted if they
  didn't go for the bomb), a dot where they were when the retake started,
  ✕ where they died, and the bomb as a red square. The panel gives the
  outcomes, the odds when it started, how often they went in together, the
  CT buys, the callouts they came in from and who, and one row per retake
  (time on the bomb, who went from where, kills and deaths, defuse attempts);
  hover a row to see only that round, click it to watch it. The rounds with
  no retake are listed below: the ones they saved and the ones where they
  held a CT stack instead (`held a B stack`). CT utility that repeats from retake to
  retake is plotted like a strat's utility.
- **CT setup names** say where the setup is consistent, from the CTs' spots
  at the T exec: **CT A stack** when most rounds (60%+) put 4+ CTs (or every
  living CT) in one area; otherwise **CT A setup** for the area that has CTs
  in it every round (ties broken by spots repeated round after round), or
  **CT balanced setup** when no area stands out. The name continues with the
  usual split and the repeated spots, e.g. `CT A setup · 3A 2B · holds A site
  ×2, Heaven`. Which callouts count as A / B / Outside is `MAP_AREAS` in
  `services/parser/parse_demo.py` (Ramp and the lower level count as B on Nuke).
- **CT setups** additionally show where each CT player stood when the T side
  executed: one coloured dot per living CT per round — and a coloured ✕
  where any CT had already died, so a setup played men down is obvious (the
  round list names who was down, where and when) — the spots the setup
  holds and who held each one, and every round with its exec time and
  won/lost. CT rounds join a setup when their utility matches **or** when the
  CTs held mostly the same spots (4 of 5) at the exec, whoever stood where, so
  a setup run with players swapped around is still the same setup. Hover a
  dot or a round to see only that round's positions. The T exec is the first
  grenade of the chain of T utility (pops ≤5s apart) leading into the plant;
  with no such utility it falls back to the plant itself, and on unplanted
  rounds it is the biggest T utility chain starting 15s+ into the round
  (tunable in `parse_demo.py`, `EXEC_*`).

World positions are mapped to radar pixels per map in `services/viewer/geo.py`,
calibrated against the bundled radar. de_nuke is handled as **two levels**: the
upper level uses the standard transform; positions at/below `split_z` (lower
level — B site/ramp) use a separate inset transform, so B-site utility plots on
the lower-level section drawn in the top-left of the radar. Note that smoke/flash
*detonation* height is sometimes mid-air (~−413) even for B executes, so a few
B throws that pop high are placed on the upper level — an inherent ambiguity on
Nuke (A sits directly above B). The image can be PNG or WebP at any square size.

The transforms are calibrated so that bomb plants land inside the orange
bomb-site zones and the player-movement cloud fills the walkable area. To check
calibration yourself, pass `--debug` to the viewer: it overlays labeled markers
(A site, B site, T spawn, CT spawn) that should sit on those exact map features.

### Bomb site A/B

`bomb_planted.site` is a per-map engine entity id (e.g. 249 vs 952 on Nuke),
not a letter. We map it by taking the planter's position at the plant tick and
classifying it against that map's two bombsite reference centroids in
`MAP_SITES` (in `parse_demo.py`). Grouping by site id and using a median
centroid makes it robust to a stray position. **de_nuke is verified** from real
demos; unknown maps fall back to the raw site id (never a wrong letter).

To add a map: parse a demo of it, read the per-site centroids (the probe prints
them), and add an `{"A": (x,y,z), "B": (x,y,z)}` entry keyed by `map_name`.

Winner → team name is resolved per round (`winner_team`).

## Layout

```
services/parser/     # the standalone parser
  parse_demo.py      #   demoparser2 -> normalized rounds/events/teams
  inspect_demo.py    #   raw introspection (drift-proof)
  __main__.py        #   CLI (summary / inspect)
services/analysis/   # cross-demo consistency finder
  consistency.py     #   utility grouping + strat clustering
  __main__.py        #   CLI (report / --json)
services/viewer/     # lightweight 2D map viewer
  geo.py             #   world -> radar-pixel transforms (per map)
  build.py           #   builds the self-contained HTML
  __main__.py        #   CLI
assets/nuke.png      # radar image used as the viewer background
packages/schema/     # shared DB model (scaffolded, for later phases)
```
