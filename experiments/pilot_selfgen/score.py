"""Score the cc-v1 self-generation pilot (CPU). Filter = full functional pass (Vibha 2026-12-13); strict pass also shown.
Per group/family: tasks sampled, unique tasks solved at least once, total passing completions.
Per failure category (experiments/reliability/failure_scorecard.py): failures seen, and how many of the tasks that
show the category are solved at least once (category is solvable by cc-v1) vs never.
usage: uv run --offline python experiments/pilot_selfgen/score.py experiments/pilot_selfgen/pilot_gens.json OUT.json
"""
import json, os, sys
from collections import Counter, defaultdict
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "experiments", "reliability"))
import prepare as P
from failure_scorecard import run_items, CATS

gens, out = json.load(open(sys.argv[1])), sys.argv[2]
spec = {c["id"]: c for c in json.load(open(os.path.join(os.path.dirname(__file__), "TASKS.json")))["tasks"]}
tasks = {tid: P.read_task(os.path.join(P.SPLIT_DIRS["train"], tid)) for tid in spec}
res = P.verify_batch([(tasks[g["task_id"]], g["text"], g["finish"]) for g in gens])
sft = Counter(json.loads(l).get("task_id") for l in open(os.path.join(ROOT, "data", "sft", "train.jsonl")))
items = [{"split": "train", "task_id": g["task_id"], "group": g["group"], "seed": g["inference_seed"], "text": g["text"],
          "finish": g["finish"], "functional_ok": r["functional_ok"], "strict": r["strict_pass"]} for g, r in zip(gens, res)]
run_items(items)
per_task = defaultdict(lambda: {"draws": 0, "func": 0, "strict": 0, "cats": Counter()})
for it in items:
    d = per_task[it["task_id"]]; d["draws"] += 1; d["func"] += it["functional_ok"]; d["strict"] += it["strict"]
    for c in it["cats"]: d["cats"][c] += 1
groups = defaultdict(lambda: {"tasks": 0, "solved_func": 0, "solved_strict": 0, "func_completions": 0, "strict_completions": 0, "draws": 0})
for tid, d in per_task.items():
    g = groups[spec[tid]["group"]]; g["tasks"] += 1; g["draws"] += d["draws"]
    g["solved_func"] += d["func"] > 0; g["solved_strict"] += d["strict"] > 0
    g["func_completions"] += d["func"]; g["strict_completions"] += d["strict"]
cat = {c: {"failures": 0, "tasks_showing": 0, "of_which_solved_once": 0} for c in CATS + ["passes on re-run"]}
for tid, d in per_task.items():
    for c, n in d["cats"].items():
        cat[c]["failures"] += n; cat[c]["tasks_showing"] += 1; cat[c]["of_which_solved_once"] += d["func"] > 0
report = {"groups": groups, "categories": cat,
          "tasks": {tid: {**spec[tid], **{k: (dict(v) if isinstance(v, Counter) else v) for k, v in d.items()},
                          "ccv1_train_rows": sft[tid]} for tid, d in per_task.items()},
          "rows": [{k: v for k, v in it.items() if k != "text"} for it in items]}
json.dump(report, open(out, "w"), indent=1)
print(f"{'group':8s} tasks  solved(func) solved(strict)  func passes / draws  strict passes")
for k, g in groups.items():
    print(f"{k:8s} {g['tasks']:5d} {g['solved_func']:12d} {g['solved_strict']:14d} {g['func_completions']:12d} / {g['draws']:4d} {g['strict_completions']:14d}")
print("\ncategory        failures  tasks showing it  of which cc-v1 solved at least once")
for c, v in cat.items():
    if v["failures"]: print(f"{c:15s} {v['failures']:8d} {v['tasks_showing']:17d} {v['of_which_solved_once']:20d}")
print("\nper task (group, draws, functional passes, strict passes, cc-v1 SFT rows on this task):")
for tid, d in sorted(per_task.items(), key=lambda x: spec[x[0]]["group"]):
    print(f"  {spec[tid]['group']:7s} {tid:45s} {d['draws']} {d['func']} {d['strict']}  sft_rows={sft[tid]}  cats={dict(d['cats'])}")
