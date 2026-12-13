"""Replay the unchanged val tests on (repaired) cc-v1 apps, CPU only. Test code is never read or printed.
  .venv/bin/python experiments/constitution/diagnosis/replay.py <dir of TASK.py files> <out.json>
Writes per task: functional_ok, per-rule status (eval v2 classification via eval/tools/rule_report.py logic is
applied afterwards), and the failing tests' one-line messages."""
import json, os, sys, glob, subprocess
sys.path.insert(0, os.getcwd())
import prepare as P
src, out = sys.argv[1], sys.argv[2]
tasks = {t["id"]: t for t in (P.read_task(d) for d in P.list_task_dirs(P.SPLIT_DIRS["val"]))}
files = sorted(glob.glob(os.path.join(src, "*.py")))
items, ids = [], []
for f in files:
    tid = os.path.basename(f)[:-3]
    items.append((tasks[tid], "```python\n" + open(f).read() + "\n```", "stop")); ids.append(tid)
res = P.verify_batch(items)
dump = [{"model": os.path.basename(src.rstrip("/")), "tier": "blind", "task_id": t, "text": it[1], "finish": "stop", "result": r}
        for t, it, r in zip(ids, items, res)]
json.dump(dump, open(out, "w"))
fail = out.replace(".json", ".fail.json")
subprocess.run([sys.executable, "logs/audit_failures.py", out, fail] + ids, check=False)
F = json.load(open(fail))
for t, r in zip(ids, res):
    first = F.get(t)
    first = first[0][:220] if isinstance(first, list) and first else str(first)[:220]
    print(f"{t:24s} func={r['functional_ok']!s:5s} rules={ {k: v for k, v in r['rules'].items()} if isinstance(r['rules'], dict) else r['rules']}")
    print(f"    first failure: {first}")
