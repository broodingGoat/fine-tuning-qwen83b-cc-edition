"""Freeze the 24 train tasks for the cc-v1 self-generation pilot (seeded, before any generation).
Hard groups (DEL, PUR, TRN, CON): 5 tasks each, 8 draws. Easy group (only MIN/ACC/LOG/ERR): 4 tasks, 4 draws.
Excludes tasks dropped by the holdout/val leak check, known flaky or clock-dependent packs. Val/holdout never used.
usage: .venv/bin/python experiments/pilot_selfgen/select_tasks.py  -> experiments/pilot_selfgen/TASKS.json
"""
import json, os, random, re, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
import prepare as P
rec = json.load(open(os.path.join(ROOT, "leak_check_record.json")))
EXCLUDE = set(rec["drop_train_tasks"]) | {"coworking-access-700026", "payroll-export-9100002"}
tasks = [P.read_task(d) for d in P.list_task_dirs(P.SPLIT_DIRS["train"])]
tasks = [t for t in tasks if t["id"] not in EXCLUDE and not P.task_problems(t, None)]
rng = random.Random(20261213)
fam = lambda tid: re.sub(r"-\d+$", "", tid)
chosen, used_fam = [], set()
for group, n, draws in (("DEL-01", 5, 8), ("PUR-01", 5, 8), ("TRN-01", 5, 8), ("CON-01", 5, 8), ("easy", 4, 4)):
    pool = [t for t in tasks if (group in t["rules"] if group != "easy" else set(t["rules"]) <= {"MIN-01", "ACC-01", "LOG-01", "ERR-01"})
            and t["id"] not in {c["id"] for c in chosen}]
    rng.shuffle(pool)
    picked = []
    for t in pool + pool:                                      # first pass: unseen domains only; second: any
        if len(picked) == n: break
        if t in picked or (fam(t["id"]) in used_fam and len(picked) + pool.index(t) < len(pool) and t in pool[:len(pool)] and any(fam(u["id"]) not in used_fam for u in pool if u not in picked)): continue
        picked.append(t); used_fam.add(fam(t["id"]))
    for t in picked:
        chosen.append({"id": t["id"], "group": group, "family": fam(t["id"]), "rules": t["rules"], "draws": draws})
out = os.path.join(os.path.dirname(__file__), "TASKS.json")
json.dump({"seed": 20261213, "excluded": sorted(EXCLUDE), "tasks": chosen}, open(out, "w"), indent=1)
for c in chosen: print(c["group"], c["id"], c["rules"], c["draws"])
print(len(chosen), "tasks,", sum(c["draws"] for c in chosen), "generations")
