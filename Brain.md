# Brain (read first; keep short)

Project: CS2WillyExposer, builds `viewer.html` stratbook from CS2 demos. Python 3.12, `.venv`, run from repo root. Detail: AGENTS.md (read only the section needed).

## File map
- `services/parser/parse_demo.py`: demo -> `DemoSummary` (demoparser2). `inspect_demo.py`, `__main__.py` CLI.
- `services/analysis/consistency.py`: cross-demo patterns (utility, strats, CT setups).
- `services/viewer/build.py`: Python half + `_HTML` template string (JS inside). `geo.py` world->radar px, `places.py` callouts.
- `assets/nuke.png`: only calibrated map radar. `demos/`: local .dem files (gitignored).

## Commands
- Build: `.venv\Scripts\python -m services.viewer demos --image assets\nuke.png --out %TEMP%\viewer.html`
- Report: `.venv\Scripts\python -m services.analysis demos`
- JS check: see CLAUDE.md.

## Rules
- `_HTML` is a raw string using `.replace`, never an f-string. Placeholders appear once.
- Attribute by clan not side. No tests exist. Don't add dependencies.

- Gotcha: `.mapbox img` and page-wide `svg` rules (absolute, inset:0, 100%) hit every img/svg in the replay UI. Any new img must reset `position:static; inset:auto; filter:none`.

## Recent changes
(local model: append one line per completed task here)
- Kill-type icons in replay kill feed (noscope/inair/smoke/blind/penetrate/headshot/domination/revenge + suicide); check_viewer OK
- Version label under Stratbook title (PLAN.md); check_viewer OK
- CT stack T-contact rule (PLAN.md); analysis + viewer build OK
- T takes phase 1 (PLAN.md): parser MAP_TAKES + TakeEvent + _find_takes + exec_site zone rule; analysis TakePattern/find_takes; analysis + viewer build OK
- T takes (Ramp) + Ramp defenses: parser/analysis/viewer (PLAN.md); check_viewer OK
- Replay smokes fill floor up to walls (JS walkMask/smokeFill/smokeImages from radar pixels, no DATA change); check_viewer OK
- Smoke fill live tuning: no circles for filled smokes, bloom grows along floor via stage images, #smokeTune sliders (fill/reach) saved in localStorage; check_viewer OK
- Smoke fill phase 2 (PLAN.md): round lumpy cloud (16-move distance + SMOKE_LUMP edge), fixed 1.5x/3.0x, puff gradient, no sliders; check_viewer OK
- CT vs T smoke colour by buyer (PLAN.md): parser owner_side + replay tint/fade; check_viewer OK
- Fires like smokes (PLAN.md): parser fire_kind + replay floor fill (FIRE table, incendiary vs molotov look, pop flash/shards); check_viewer OK
- T takes by control (fights) (PLAN.md): parser _find_hold_takes (TAKE_HOLD_TS/SECONDS, TakeEvent held/hold_start/hold_time/holders/ct_kills, entered on util takes); CLI + viewer round_plan/labels; check_viewer OK
