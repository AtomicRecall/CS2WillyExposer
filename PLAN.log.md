# offload log  2026-12-19T12:01:17
plan: E:\GithubRepos\CS2WillyExposerLocalEdition\PLAN.md
check: .venv\Scripts\python scripts\check_viewer.py --expect "taken by fights" --expect "by fights (every one)"

## execute  (2026-12-19T12:01:17)

[0m
> build · AtomicChat/Inkling-2-Mini-Uncensored-AD-IQ4_XS
[0m
[0m$ [0mgit status --short; git log --oneline -5
M AGENTS.md
 M README.md
 M services/analysis/__main__.py
 M services/analysis/consistency.py
 M services/parser/parse_demo.py
 M services/viewer/build.py
?? .offload/
?? Brain.md
?? CLAUDE.md
?? PLAN.log.md
?? PLAN.md
?? STATE.md
?? assets/icons/
?? build.ps1
?? scripts/
ae90c51 willy exposed!
5fcbdcd Initial commit
[0m
[0m→ [0mRead .
[0m→ [0mRead STATE.md
[0m→ [0mRead PLAN.md
[0m→ [0mRead PLAN.log.md
[0m→ [0mRead Brain.md
[0m→ [0mRead CLAUDE.md
[0m
[0m$ [0mls scripts .offload assets/icons; cat build.ps1
Get-ChildItem : A positional parameter cannot be found that accepts argument 'assets/icons'.
At line:1 char:1
+ ls scripts .offload assets/icons; cat build.ps1
+ ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : InvalidArgument: (:) [Get-ChildItem], ParameterBindingException
    + FullyQualifiedErrorId : PositionalParameterNotFound,Microsoft.PowerShell.Commands.GetChildItemCommand
 
Set-Location $PSScriptRoot
& .venv\Scripts\python -m services.viewer demos --image assets/nuke.png --out viewer.html @args
[0m
[0m$ [0mGet-ChildItem -Recurse scripts,.offload,assets/icons | Select-Object FullName
FullName                                                                           
--------                                                                           
E:\GithubRepos\CS2WillyExposerLocalEdition\scripts\check_viewer.py                 
E:\GithubRepos\CS2WillyExposerLocalEdition\.offload\project.json                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\ak47.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\ammobox.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\ammobox_threepack.svg      
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\armor.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\armor_helmet.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\assaultsuit.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\aug.svg                    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\awp.svg                    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\axe.svg                    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\bayonet.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\bizon.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\blind_kill.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\breachcharge.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\breachcharge_projectile.svg
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\bumpmine.svg               
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\c4.svg                     
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\controldrone.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\cz75a.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\deagle.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\decoy.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\defuser.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\diversion.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\domination.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\dronegun.svg               
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\elite.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\famas.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\firebomb.svg               
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\fists.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\fiveseven.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\flashbang.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\flashbang_assist.svg       
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\frag_grenade.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\g3sg1.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\galilar.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\glock.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\grenadepack.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\grenadepack2.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\hammer.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\healthshot.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\heavy_armor.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\hegrenade.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\helmet.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\hkp2000.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\icon_headshot.svg          
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\icon_suicide.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\inairkill.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\incgrenade.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\inferno.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\kevlar.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knifegg.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_bowie.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_butterfly.svg        
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_canis.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_cord.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_css.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_falchion.svg         
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_flip.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_gut.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_gypsy_jackknife.svg  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_karambit.svg         
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_m9_bayonet.svg       
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_outdoor.svg          
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_push.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_skeleton.svg         
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_stiletto.svg         
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_survival_bowie.svg   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_t.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_tactical.svg         
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_ursus.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\knife_widowmaker.svg       
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\m249.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\m4a1.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\m4a1_silencer.svg          
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\m4a1_silencer_off.svg      
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\mac10.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\mag7.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\molotov.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\mp5sd.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\mp7.svg                    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\mp9.svg                    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\negev.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\noscope.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\nova.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\p2000.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\p250.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\p90.svg                    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\penetrate.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\planted_c4.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\planted_c4_survival.svg    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\prop_exploding_barrel.svg  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\radarjammer.svg            
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\revenge.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\revolver.svg               
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\sawedoff.svg               
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\scar20.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\sg556.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\shield.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\smokegrenade.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\smokegrenade_impact.svg    
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\smoke_kill.svg             
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\snowball.svg               
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\spanner.svg                
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\ssg08.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\stomp_damage.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\tablet.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\tagrenade.svg              
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\taser.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\tec9.svg                   
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\ump45.svg                  
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\usp_silencer.svg           
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\usp_silencer_off.svg       
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\xm1014.svg                 
E:\GithubRepos\CS2WillyExposerLocalEdition\assets\icons\zone_repulsor.svg
[0m
[0m# [0mTodos
[•] Read parser + related code for T takes plan
[ ] Edit parse_demo.py: constants, TakeEvent fields, _find_hold_takes, call site
[ ] Edit analysis/__main__.py takes printing + consistency.py comment
[ ] Edit build.py _take_display + _HTML JS labels
[ ] Docs: AGENTS.md, README.md, Brain.md, STATE.md
[ ] Run acceptance check + JS check
[0m
[0m$ [0mcat scripts/check_viewer.py
"""Acceptance check for viewer edits: JS syntax + a real viewer build.
System.Management.Automation.RemoteException
Usage (repo root):
  .venv\\Scripts\\python scripts\\check_viewer.py [--expect "css or js text" ...]
System.Management.Automation.RemoteException
Exits 0 only if the template JS parses (node --check), the viewer builds from
demos/ into a temp folder, and every --expect string appears in the built page.
"""
from __future__ import annotations
System.Management.Automation.RemoteException
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
System.Management.Automation.RemoteException
ROOT = Path(__file__).resolve().parents[1]
System.Management.Automation.RemoteException
System.Management.Automation.RemoteException
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", action="append", default=[], help="text that must be in the built page")
    args = ap.parse_args()
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
System.Management.Automation.RemoteException
    src = (ROOT / "services" / "viewer" / "build.py").read_text(encoding="utf-8")
    js = src.split("<script>")[1].split("</script>")[0].replace("__DATA__", "{}")
    with tempfile.TemporaryDirectory() as tmp:
        jsf = Path(tmp) / "v.js"
        jsf.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(jsf)], capture_output=True, text=True)
        if r.returncode:
            print("JS SYNTAX ERROR:\n" + r.stderr)
            return 1
        out = Path(tmp) / "viewer.html"
        r = subprocess.run(
            [sys.executable, "-m", "services.viewer", "demos", "--image", "assets/nuke.png", "--out", str(out)],
            cwd=ROOT, capture_output=True, text=True, env=env,
        )
        if r.returncode or not out.exists():
            print("BUILD FAILED:\n" + (r.stdout + r.stderr)[-1500:])
            return 1
        page = out.read_text(encoding="utf-8")
    missing = [e for e in args.expect if e not in page]
    if missing:
        print("MISSING in built page:", *missing, sep="\n  ")
        return 1
    print("CHECK OK")
    return 0
System.Management.Automation.RemoteException
System.Management.Automation.RemoteException
if __name__ == "__main__":
    sys.exit(main())
[0m
[0m✱ [0mGrep "TAKE_|MAP_TAKES|TakeEvent|_find_takes|_sample_frames"[90m in services/parser/parse_demo.py · 46 matches[0m
[0m→ [0mRead services/parser/parse_demo.py[90m [limit=80, offset=85][0m
[0m→ [0mRead services/parser/parse_demo.py[90m [limit=60, offset=350][0m
[0m→ [0mRead services/parser/parse_demo.py[90m [limit=110, offset=895][0m
[0m→ [0mRead services/parser/parse_demo.py[90m [limit=160, offset=1080][0m
The parser work looks already done. Let me check what's changed vs the plan across the repo.
[0m
[0m$ [0mgit diff --stat; git diff services/parser/parse_demo.py | head -200
warning: in the working copy of 'README.md', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'services/analysis/consistency.py', LF will be replaced by CRLF the next time Git touches it
 AGENTS.md                        | 128 +++++--
 README.md                        |  42 ++-
 services/analysis/__main__.py    |  12 +
 services/analysis/consistency.py |  75 +++-
 services/parser/parse_demo.py    | 313 ++++++++++++++++-
 services/viewer/build.py         | 728 +++++++++++++++++++++++++++++++++++----
 6 files changed, 1178 insertions(+), 120 deletions(-)
head : The term 'head' is not recognized as the name of a cmdlet, function, script file, or operable program. Check 
the spelling of the name, or if a path was included, verify that the path is correct and try again.
At line:1 char:59
+ git diff --stat; git diff services/parser/parse_demo.py | head -200
+                                                           ~~~~
    + CategoryInfo          : ObjectNotFound: (head:String) [], CommandNotFoundException
    + FullyQualifiedErrorId : CommandNotFoundException
[0m
[0m✱ [0mGrep "held|hold_start|round_plan|taken by fights|by fights"[90m in services · 72 matches[0m
[0m→ [0mRead services/analysis/__main__.py
[0m✱ [0mGrep "TakePattern|find_takes|takes"[90m in services/analysis/consistency.py · 35 matches[0m
[0m→ [0mRead services/analysis/consistency.py[90m [limit=60, offset=560][0m
[0m✱ [0mGrep "_take_display|T takes|take"[90m in services/viewer/build.py · 64 matches[0m
[0m→ [0mRead services/viewer/build.py[90m [limit=60, offset=545][0m
[0m✱ [0mGrep "TakeEvent|MAP_TAKES|_find_takes|T take|T takes"[90m in . · 29 matches[0m
[0m→ [0mRead AGENTS.md[90m [limit=15, offset=185][0m
[0m→ [0mRead AGENTS.md[90m [limit=20, offset=240][0m
Parser is done; the rest isn't. Let me check the docs sections.
[0m→ [0mRead AGENTS.md[90m [limit=30, offset=350][0m
[0m→ [0mRead README.md[90m [limit=30, offset=65][0m
[0m→ [0mRead README.md[90m [limit=20, offset=160][0m
[0m→ [0mRead services/viewer/build.py[90m [limit=50, offset=100][0m
Now making the edits.
[0m
[0m$ [0mgrep -n "T takes\|no takes\|ev.util" services/analysis/__main__.py
grep : The term 'grep' is not recognized as the name of a cmdlet, function, script file, or operable program. Check 
the spelling of the name, or if a path was included, verify that the path is correct and try again.
At line:1 char:1
+ grep -n "T takes\|no takes\|ev.util" services/analysis/__main__.py
+ ~~~~
    + CategoryInfo          : ObjectNotFound: (grep:String) [], CommandNotFoundException
    + FullyQualifiedErrorId : CommandNotFoundException
[0m
[0m← [0mEdit services/analysis/__main__.py
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\services\analysis\__main__.py
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\services\analysis\__main__.py
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\services\analysis\__main__.py
@@ -99,14 +99,17 @@
 # --- T takes (every one, no support threshold) ---
 takes = data.get("takes", [])
 print(f"\n### T takes  ({len(takes)} areas)")
 if not takes:
-    print("  (no takes: no zone with 2+ T grenades in the first 25s)")
+    print("  (no takes: no zone with 2+ T grenades or T control in the first 45s)")
 for tp in takes:
     print(f"\n  {tp.team}  [{tp.map_name}]  {tp.area} take  x{tp.support} rounds in {tp.demos} demo(s)"
           f"  ·  won {tp.wins}/{tp.support}")
     for (demo, rn), ev in tp.instances:
-        print(f"      {demo}#{rn}  {ev.time:.0f}s, {ev.util} util ({', '.join(ev.types)})")
+        util_part = f"{ev.util} util ({', '.join(ev.types)})" if ev.util else "no util"
+        held_part = (f", held {ev.hold_time:.0f}s from {ev.hold_start:.0f}s by {len(ev.holders)} T, "
+                     f"{ev.ct_kills} CT killed in it") if ev.held else ""
+        print(f"      {demo}#{rn}  {ev.time:.0f}s, {util_part}{held_part}")
 
 # --- CT retakes (every one, no support threshold) ---
 retakes = data.get("retakes", [])
 print(f"\n### CT retakes  ({len(retakes)} sites)")
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit services/analysis/consistency.py
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\services\analysis\consistency.py
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\services\analysis\consistency.py
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\services\analysis\consistency.py
@@ -563,9 +563,10 @@
     return out
 
 
 # T takes: a take is TAKE_MIN_UTIL+ T grenades in one take zone in the first
-# TAKE_WINDOW seconds of the round (see _find_takes). Grouped per team and area,
+# TAKE_WINDOW seconds of the round (see _find_takes), or the Ts control the zone
+# with no utility (see _find_hold_takes). Grouped per team and area,
 # no minimum support: every take is listed, like CT stacks.
 
 
 @dataclass
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit services/viewer/build.py
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
@@ -586,14 +586,24 @@
         })
     points.sort(key=lambda p: -p["count"])
     plan = f"T take: {tp.area}"
     winpct = round(100 * tp.wins / tp.support) if tp.support else 0
+    n_util = sum(1 for _, ev in tp.instances if ev.util > 0)
+    n_fight = sum(1 for _, ev in tp.instances if ev.util == 0)
+    round_plan = {}
+    for (demo, rno), ev in tp.instances:
+        key = f"{demo}#{rno}"
+        round_plan[key] = (f"T take: {tp.area} · "
+                           + ("taken by fights, no util" if not ev.util else f"{ev.util} util")
+                           + (f" · held {ev.hold_time:.0f}s, {ev.ct_kills} CT killed" if ev.held else ""))
     out.append({
         "id": f"x{i}", "kind": "take", "side": "T", "area": tp.area, "plan": plan,
-        "label": f"{plan} — {tp.support} round(s), {tp.demos} demo(s), won {winpct}%",
+        "label": f"{plan} — {tp.support} round(s) ({n_util} with util, {n_fight} by fights only), "
+                 f"{tp.demos} demo(s), won {winpct}%",
         "support": tp.support, "demos": tp.demos, "sites": {},
         "rounds": [f"{d}#{r}" for d, r in tp.rounds], "wins": tp.wins, "pistol": tp.pistol,
         "points": points, "ct": [], "players": [], "spots": [], "round_info": [],
+        "round_plan": round_plan,
     })
 return out
 
 
System.Management.Automation.RemoteException
[0m
[0m→ [0mRead services/viewer/build.py[90m [limit=20, offset=1598][0m
[0m
[0m$ [0mgrep -n "No take utility found" services/viewer/build.py
grep : The term 'grep' is not recognized as the name of a cmdlet, function, script file, or operable program. Check 
the spelling of the name, or if a path was included, verify that the path is correct and try again.
At line:1 char:1
+ grep -n "No take utility found" services/viewer/build.py
+ ~~~~
    + CategoryInfo          : ObjectNotFound: (grep:String) [], CommandNotFoundException
    + FullyQualifiedErrorId : CommandNotFoundException
[0m
[0m✱ [0mGrep "No take utility found"[90m in services/viewer/build.py · 1 match[0m
[0m
[0m← [0mEdit services/viewer/build.py
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
@@ -1606,9 +1606,9 @@
 defGroup.label = "CT defenses — how the CTs answer each site's execs";
 const retakeGroup = document.createElement("optgroup");
 retakeGroup.label = "CT retakes — what the CTs do after the plant (every one)";
 const takeGroup = document.createElement("optgroup");
-takeGroup.label = "T takes — utility thrown to take an area from the CTs (every one)";
+  takeGroup.label = "T takes — Ts take an area from the CTs, with utility or by fights (every one)";
 const stackGroup = document.createElement("optgroup");
 const STACK_RULE = DATA.stack_rule || { players: 4, seconds: 10 };
 stackGroup.label = `CT stacks — ${STACK_RULE.players}+ CTs in one area for ${STACK_RULE.seconds}s+ (every one)`;
 (DATA.strats || []).forEach(s => {
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit services/viewer/build.py
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\services\viewer\build.py
@@ -2542,9 +2542,9 @@
   el.insertAdjacentHTML("beforeend", `<div class="muted">${s.kind === "defense"
     ? "No reaction utility repeats across these execs."
     : s.kind === "stack" ? "No CT utility repeats from stack to stack."
     : s.kind === "retake" ? "No CT utility repeats from retake to retake."
-    : s.kind === "take" ? "No take utility found."
+    : s.kind === "take" ? "No take utility: taken by fights."
     : "No signature utility at these type filters."}</div>`);
   return;
 }
 for (const p of pts) {
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit AGENTS.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
@@ -189,8 +189,10 @@
   needs it; `places.py` imports it for setup names.
 - `MAP_TAKES`: per-map take zones (`{zone: (x, y, radius_xy, z_min, z_max)}`).
   `take_zone_of(map, x, y, z)` returns the zone whose circle holds the point,
   else None. `TAKE_MIN_UTIL = 2` and `TAKE_WINDOW = 45.0`s.
+  `TAKE_HOLD_TS = 2` (living Ts in the zone with no CT in it) and
+  `TAKE_HOLD_SECONDS = 5.0` (that long in a row = control, see `_find_hold_takes`).
 - Team buy, see `_team_economy`: `BUY_SAMPLE_AT = (0.05, 10, 20)`s,
   `PISTOL_MONEY = 1000`, `FULL_BUY_EQUIP = 3800`, `ECO_EQUIP = 2000`,
   `ECO_MAX_PRIMARIES = 1`, `ECO_MAX_SHARE = 0.25`, `FORCE_SPEND_SHARE = 0.6`.
 - CT stacks, see `_find_stacks`: `STACK_HZ = 2`, `STACK_MIN_PLAYERS = 4`,
System.Management.Automation.RemoteException
[0m
Now the docs. AGENTS.md §4.1 constants and the `_find_takes` helper section:
[0m← [0mEdit AGENTS.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
@@ -360,8 +360,15 @@
   (same filter as `_exec_moments`) in take zones with `time_in_round <=
   TAKE_WINDOW`; a zone with ≥ `TAKE_MIN_UTIL` grenades becomes a `TakeEvent`
   appended to the round. Called from `_exec_moments` after `t_util` is built
   per round. No extra tick queries.
+- `_find_hold_takes(rounds, map_name, sampled)`: per round, per zone, finds the
+  first run of ≥ `TAKE_HOLD_SECONDS` of 2+ living Ts in the zone with no living
+  CT in it (run start within `TAKE_WINDOW`, and a CT in the zone earlier in the
+  round). Sets `held=True`/`entered=True` and `hold_start`/`hold_time`/`holders`/
+  `ct_kills` on the zone's existing util take, or appends a control-only take
+  (`util=0`). Also fills `entered` on util takes. Called after
+  `_sample_frames`, reusing its frames; no extra tick queries.
 - `_main_weapon(inventory)`: the first primary weapon, else the pistol.
 - `_sample_players`: one batched `parse_ticks` call at freeze end + 20s.
 - `_team_economy`: one batched `parse_ticks` of `team_num balance
   cash_spent_this_round current_equip_value inventory` at each
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit AGENTS.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
@@ -242,10 +242,14 @@
   - `fire_kind`: fires only, `"incendiary"`/`"molotov"` (the grenade in the
     thrower's hand at release), or None. Same batched query as `owner_side`.
 - `KillEvent`, `BombEvent`.
 - `TakeEvent`: one T-side take of a zone. `area` (zone name), `time` (first
-  qualifying grenade, seconds into the round), `util` (count), `types`,
-  `throwers`, `entered` and `held` (both reserved, always False for now).
+  qualifying grenade, or the control-run start for a control take, seconds into
+  the round), `util` (count; 0 for a control take), `types`, `throwers`,
+  `entered` (a living T in the zone within 10s of the take time) and `held`
+  (the control rule passed), `hold_start`/`hold_time` (control-run start and
+  length, s), `holders` (T names in the zone during the run), `ct_kills`
+  (CTs who died in the zone from freeze end to run end).
 - `StackEvent`: one CT stack. `side` ("CT"), `area`, `start_tick, end_tick,
   start_time, end_time, duration`, `size` (most CTs in the area at once),
   `phase` (`"before exec"` / `"after exec"` / `"after plant"`, by when it
   formed) and `players`: `{name, steamid, x,y,z` (median), `place` (raw,
System.Management.Automation.RemoteException
[0m
[0m→ [0mRead AGENTS.md[90m [limit=20, offset=290][0m
[0m
[0m← [0mEdit AGENTS.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
@@ -298,9 +298,9 @@
     players}}`. `buy` is `pistol|eco|half|force|full`; `equip` is the
     average best equipment value per player, `spent`/`money` are team
     totals, `share = spent / money`.
   - `ct_stacks`: `[StackEvent]` in time order.
-  - `takes`: `[TakeEvent]` in time order (see `_find_takes`).
+  - `takes`: `[TakeEvent]` in time order (see `_find_takes` and `_find_hold_takes`).
   - `retake`: `RetakeEvent` for a planted round with a CT alive at the
     plant, else None.
   - `replay`: only with `replay=True`, see `_replay_frames`. `None` otherwise.
 - `DemoSummary`: `path, map_name, tickrate, header, available_events,
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit README.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\README.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\README.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\README.md
@@ -72,9 +72,9 @@
 | Kills | `player_death` — attacker/victim + sides, weapon, headshot |
 | Team buy | each side's money, money spent and equipment value during buy time → **pistol / eco / half buy / force buy / full buy** (see below) |
 | CT stacks | 4+ living CTs in one map area (A, B, Outside, …) for 10s+ (and no T contact in the first 45s), with who stacked, where, what they held, and whether it formed before the exec, after it, or after the plant |
 | CT retakes | after each plant: which CTs went for the bomb, from where, with what odds, defuse attempts (`bomb_begindefuse`), and how it ended — or that they saved |
-| T takes | T utility thrown at a take zone (e.g. Ramp on de_nuke): 2+ T grenades in the zone in the first 45s — the area is denied to the CTs |
+| T takes | T utility thrown at a take zone (e.g. Ramp on de_nuke), or the Ts controlling the zone by fights: 2+ T grenades in the zone in the first 45s, or 2+ living Ts in it with no CT for 5+ seconds in a row — the area is denied to the CTs |
 
 Positions are raw Hammer units (Z is vertical).
 
 ### Team buy (economy)
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit README.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\README.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\README.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\README.md
@@ -168,11 +168,12 @@
 - **CT retakes** — every retake per bomb site, with outcomes, odds, where the
   CTs came from, how often they went in together, repeated CT utility, each
   round's retake, and the rounds they saved instead. No support threshold.
 - **T takes** — every take of a map area (e.g. Ramp on de_nuke): 2+ T
-  grenades in the zone in the first 45s, grouped by team and area, with the
-  rounds and types thrown. No support threshold; takes are attributed by
-  team, never by side.
+  grenades in the zone in the first 45s, or the Ts holding the zone by
+  fights (2+ living Ts in it with no CT for 5+ seconds in a row, within the
+  first 45s), grouped by team and area, with the rounds and types thrown. No
+  support threshold; takes are attributed by team, never by side.
 
 The team that appears in the most demos is flagged as the likely target (your
 opponent collection should be many matches of one team). `support` always
 counts distinct `(demo, round)` occurrences. Tuning flags: `--min-util`,
System.Management.Automation.RemoteException
[0m
[0m✱ [0mGrep "take"[90m in AGENTS.md · 100 matches[0m
[0m→ [0mRead AGENTS.md[90m [limit=30, offset=545][0m
[0m
[0m← [0mEdit AGENTS.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
@@ -565,9 +565,9 @@
 | `_setup_positions(s, round_meta, …)` | `(markers, spots, players, rounds)` | CT dots and ✕ marks, the "spot: holders" list, the round list with men down |
 | `_setup_name(map, markers)` | `"CT A stack"` / `"CT A setup · 3A 2B · holds …"` / `"CT balanced setup …"` | CT setup names |
 | `_area_count` | `"3A"`, `"1 Outside"` | Text inside setup names |
 | `_defense_display(round_meta, defenses, …)` | Entries in `DATA.strats` with `kind: "defense"`, ids `"d0", "d1", …` | "CT defenses" group in the dropdown and its panel |
-| `_take_display(records, round_meta, takes, …)` | Entries in `DATA.strats` with `kind: "take"`, `side: "T"`, ids `"x0", "x1", …`: `area`, `plan` ("T take: Ramp"), `points` (T utility landing in the take zone within `TAKE_WINDOW`, no repeat filter), `rounds`, `wins`; `ct/players/spots/round_info` empty | "T takes" optgroup in the dropdown; rendered like a T strat (`stratRoundChips`). A Ramp CT defense is an ordinary `kind: "defense"` with `exec_site: "Ramp"` |
+| `_take_display(records, round_meta, takes, …)` | Entries in `DATA.strats` with `kind: "take"`, `side: "T"`, ids `"x0", "x1", …`: `area`, `plan` ("T take: Ramp"), `points` (T utility landing in the take zone within `TAKE_WINDOW`, no repeat filter), `rounds`, `wins`, `round_plan` (per round: util count or "taken by fights, no util", plus the control hold); `ct/players/spots/round_info` empty | "T takes" optgroup in the dropdown; rendered like a T strat (`stratRoundChips`). A Ramp CT defense is an ordinary `kind: "defense"` with `exec_site: "Ramp"` |
 | `_stack_display(records, round_meta, stacks, …)` | Entries in `DATA.strats` with `kind: "stack"`, ids `"k0", "k1", …` | "CT stacks" group in the dropdown and its panel (`renderStack`); the blue zones and rows on the overview (`currentStacks`, `drawStackZone`, `stackRow`); `round_plan` gives each round's "part of" text |
 | `_retake_display(records, round_meta, retakes, …)` | Entries in `DATA.strats` with `kind: "retake"`, ids `"t0", "t1", …` | "CT retakes" group in the dropdown and its panel (`renderRetake`); routes, bombs and start dots on the map (`drawRetake`, `drawPlayers` with `m.retake`); `round_plan` gives each retake / save round's "part of" text (`extra_rounds` adds the saves and stack rounds to `round_ctx`) |
 | `_area_label(map, area)` | `"A"` / `"Outside"` / a prettified raw callout | Stack names |
 | `_player_profiles(round_meta, map, team, …)` | `DATA.players` | Players panel: spot badges, AWP badge, off-meta guns, ecos, map markers |
System.Management.Automation.RemoteException
[0m
[0m✱ [0mGrep "round_plan|StackEntry|RetakeEntry"[90m in AGENTS.md · 26 matches[0m
[0m→ [0mRead AGENTS.md[90m [limit=60, offset=600][0m
[0m
[0m← [0mEdit AGENTS.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\AGENTS.md
@@ -615,8 +615,14 @@
 
 DefenseEntry = same shape + { id:"d<n>", kind:"defense", exec_site:"A"|"B" },
   points also carry count_txt and after ("~3s after the exec starts")
 
+TakeEntry = { id:"x<n>", kind:"take", area, plan /*"T take: Ramp"*/, label, side:"T",
+  support, demos, sites, rounds, wins, pistol,
+  points /*T utility in the take zone, no repeat filter*/,
+  ct/players/spots/round_info empty,
+  round_plan:{key: "T take: Ramp · 2 util · held 10s, 1 CT killed"} }
+
 Marker   = { x, y, name, place, key, round, vs, exec, exec_kind, won,
              dead, died, killer }
 Spot     = { spot, rounds, of, holders:[[name,n]] }
 RoundInfo= { key, round, demo, vs, site, exec, exec_kind, won, alive,
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit Brain.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\Brain.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\Brain.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\Brain.md
@@ -30,4 +30,5 @@
 - Smoke fill live tuning: no circles for filled smokes, bloom grows along floor via stage images, #smokeTune sliders (fill/reach) saved in localStorage; check_viewer OK
 - Smoke fill phase 2 (PLAN.md): round lumpy cloud (16-move distance + SMOKE_LUMP edge), fixed 1.5x/3.0x, puff gradient, no sliders; check_viewer OK
 - CT vs T smoke colour by buyer (PLAN.md): parser owner_side + replay tint/fade; check_viewer OK
 - Fires like smokes (PLAN.md): parser fire_kind + replay floor fill (FIRE table, incendiary vs molotov look, pop flash/shards); check_viewer OK
+- T takes by control (fights) (PLAN.md): parser _find_hold_takes (TAKE_HOLD_TS/SECONDS, TakeEvent held/hold_start/hold_time/holders/ct_kills, entered on util takes); CLI + viewer round_plan/labels; check_viewer OK
System.Management.Automation.RemoteException
[0m
[0m← [0mEdit STATE.md
Index: E:\GithubRepos\CS2WillyExposerLocalEdition\STATE.md
===================================================================
--- E:\GithubRepos\CS2WillyExposerLocalEdition\STATE.md
+++ E:\GithubRepos\CS2WillyExposerLocalEdition\STATE.md
@@ -13,4 +13,5 @@
 - Smoke fill live tuning (PLAN.md): no circles for filled smokes, stage-image bloom, #smokeTune sliders in localStorage; check_viewer OK
 - Smoke fill phase 2 (PLAN.md): round lumpy cloud (16-move + SMOKE_LUMP), fixed fill/reach, puff gradient, sliders removed; check_viewer OK
 - CT vs T smoke colour by buyer (PLAN.md): parser owner_side + replay tint/fade; check_viewer OK
 - Fires like smokes (PLAN.md): parser fire_kind + replay floor fill (FIRE table, incendiary vs molotov look + pop effects); check_viewer OK
+- T takes by control (fights) (PLAN.md): parser _find_hold_takes + TakeEvent fields; analysis/viewer labels + round_plan; docs; check_viewer OK
System.Management.Automation.RemoteException
[0m
Now the Brain.md and STATE.md lines:
[0m# [0mTodos
[✓] Read parser + related code for T takes plan
[✓] Edit parse_demo.py: constants, TakeEvent fields, _find_hold_takes, call site
[✓] Edit analysis/__main__.py takes printing + consistency.py comment
[✓] Edit build.py _take_display + _HTML JS labels
[✓] Docs: AGENTS.md, README.md, Brain.md, STATE.md
[•] Run acceptance check + JS check
[0m
[0m$ [0m.venv\Scripts\python scripts\check_viewer.py --expect "taken by fights" --expect "by fights (every one)"
CHECK OK
[0m
[0m$ [0m.venv\Scripts\python -m services.analysis demos 2>&1 | Select-String -Pattern "T takes" -Context 0,12
> ### T takes  (4 areas)
  
    Marsborne  [de_nuke]  Ramp take  x5 rounds in 2 demo(s)  �  won 2/5
        MarsVsBeyLimit.dem#2  14s, no util, held 6s from 14s by 5 T, 0 CT killed in it
        MarsVsBeyLimit.dem#6  18s, no util, held 12s from 18s by 4 T, 0 CT killed in it
        MarsVsBeyLimit.dem#12  30s, 4 util (flash, he, smoke), held 6s from 16s by 4 T, 0 CT killed in it
        MarsVsDesi.dem#14  23s, 3 util (flash)
        MarsVsDesi.dem#18  41s, 3 util (flash, molotov)
  
    Desi Boyz  [de_nuke]  Ramp take  x3 rounds in 1 demo(s)  �  won 1/3
        MarsVsDesi.dem#1  16s, no util, held 5s from 16s by 3 T, 1 CT killed in it
        MarsVsDesi.dem#3  29s, 3 util (flash)
        MarsVsDesi.dem#6  38s, no util, held 6s from 38s by 2 T, 0 CT killed in it
[0m
[0m$ [0m.venv\Scripts\python -m services.viewer demos --image assets\nuke.png --out $env:TEMP\viewer.html 2>&1 | Select-Object -Last 3; Select-String -Path $env:TEMP\viewer.html -Pattern "T take: Ramp —" | Select-Object -First 4
Wrote viewer -> C:\Users\Poop God\AppData\Local\Temp\viewer.html
Open it in a browser.
[0m
[0m$ [0mSelect-String -Path "$env:TEMP\viewer.html" -Pattern "T take: Ramp" | Select-Object -First 6 | ForEach-Object { $_.Line.Substring([Math]::Max(0,$_.Line.IndexOf("T take")-80), 400) }
u00b7 all CTs died"}},{"id":"x0","kind":"take","side":"T","area":"Ramp","plan":"T take: Ramp","label":"T take: Ramp \u2014 5 round(s) (3 with util, 2 by fights only), 2 demo(s), won 40%","support":5,"demos":2,"sites":{},"rounds":["MarsVsBeyLimit.dem#2","MarsVsBeyLimit.dem#6","MarsVsBeyLimit.dem#12","MarsVsDesi.dem#14","MarsVsDesi.dem#18"],"wins":2,"pistol":0,"points":[{"x":528.4,"y":484.4,"type":"
[0m
[0m$ [0mSelect-String -Path "$env:TEMP\viewer.html" -Pattern "round_plan" | Select-Object -First 6 | ForEach-Object { $_.Line.Substring(0, 200) }
const DATA = {"map":"de_nuke","team":"Marsborne","img_w":1000,"img_h":1000,"teams":{"Marsborne":4,"Beyond Limits":1,"Chicken Coop Esports":1,"Desi Boyz":1,"EMPIRE":1},"radii":{"smoke":144.0,"molotov":
[0m
[0m$ [0m.venv\Scripts\python -c "import re; s=open(r'$env:TEMP\viewer.html',encoding='utf-8').read(); m=re.search(r'\"kind\":\"take\".{0,3000}?round_plan.{0,600}?}',s); print(m.group(0) if m else 'not found')" 2>&1 | Select-Object -First 5
(no output)
[0m
[93m[1m! [0mpermission requested: external_directory (C:\Users\Poop God\AppData\Local\Temp\*); auto-rejecting
[0m✗ [0m$page = Get-Content -LiteralPath "$env:TEMP\viewer.html" -Raw -Encoding UTF8; $i = $page.IndexOf('\"kind\":\"take\"'); $page.Substring($i, 1200) failed
[91m[1mError: [0mThe user rejected permission to use this specific tool call.

### check: .venv\Scripts\python scripts\check_viewer.py --expect "taken by fights" --expect "by fights (every one)" (exit 0)
CHECK OK
