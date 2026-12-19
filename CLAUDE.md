# CS2WillyExposer: Claude instructions

Anti-strat tool for CS2: parses a team's `.dem` demos, finds repeated utility/strats/CT setups, and builds one self-contained `viewer.html`. Python 3.12 (`.venv`), Windows/PowerShell. No tests exist yet.

**Full reference is `AGENTS.md` (about 53 KB). Do not read it whole.** Read only the section you need (grep `^#` for the outline): §4 module reference, §5 the `DATA` contract, §6 front end, §7 working rules and gotchas, §8 adding a map.

## Commands (run from repo root)
```powershell
.venv\Scripts\python -m services.viewer demos --image assets\nuke.png --out $env:TEMP\viewer.html   # build viewer
.venv\Scripts\python -m services.analysis demos [--team "Name"]                                     # text report
.venv\Scripts\python -m services.parser summary demos\<file>.dem                                    # parser dump
```
JS syntax check after any `_HTML` template edit (see AGENTS.md §7):
```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python -c "s=open('services/viewer/build.py',encoding='utf-8').read();print(s.split('<script>')[1].split('</script>')[0].replace('__DATA__','{}'))" > "$TMP/v.js" && node --check "$TMP/v.js"
```

## Layout
`services/parser` (demo -> `DemoSummary`), `services/analysis/consistency.py` (cross-demo patterns), `services/viewer` (`build.py` Python + `_HTML` template, `geo.py`, `places.py`). `packages/schema` and most `pyproject.toml` deps are scaffolding for later phases and unused. Only de_nuke is calibrated.

## Hard rules (details in AGENTS.md §7)
- Never turn `_HTML` in `build.py` into an f-string. Placeholders `__IMG_SRC__`, `__REPLAYS__`, `__DATA__` appear exactly once each.
- Attribute by clan via per-round `t_team`/`ct_team`, never by side (sides swap at half). `support` counts distinct `(demo, round)` pairs.
- Batch `parse_ticks` calls. Don't lower thresholds to invent patterns with small samples.
- New viewer data field: parser dataclass -> `build_records` -> `build.py` helper -> JS -> document in AGENTS.md §5 and README.
- `*.dem`, `data/`, `viewer.html` are gitignored. Don't commit them or `.env`. Don't edit `.claude/settings.local.json`.

## Offload protocol (Claude plans, local model codes)
Goal: use as few Claude tokens as possible. Claude plans and reviews; the local Atomic Chat model (Inkling) does the coding.
- Never read the whole repo or AGENTS.md. Read `Brain.md` and `STATE.md` first; open source files only when a run fails.
- For a feature idea: ask only the few questions that matter, agree scope briefly, then write `PLAN.md` from `C:\Users\Poop God\offload\templates\PLAN.template.md` (Goal, Files, Steps, Constraints, one-command Acceptance check). Terse, exact file paths, small steps. Cite the AGENTS.md section the local model should read, not the whole file.
- Acceptance check for viewer work: the JS syntax check above plus a viewer build to `$env:TEMP`. For parser/analysis work: run the relevant module on `demos` and check it exits 0.
- Run: `powershell -File "C:\Users\Poop God\offload\offload.ps1" -Project "E:\GithubRepos\CS2WillyExposerLocalEdition"` (background if long). Exit codes: 0 ok, 1 check failed after 3 attempts, 3 no changes, 2 setup error.
- Read only the printed summary. On FAIL or NO CHANGES, read the tail of `PLAN.log.md`, re-plan once or fix directly. After two failed runs do it directly.
- Do tiny edits (one or two lines) directly. Offload medium or large, well-specified changes.
- Do not commit unless asked. Report what changed, the check result, and any decision needed.
