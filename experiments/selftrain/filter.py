"""selftrain-v1 filter (PREREG.md section 3) + coverage gate (section 4). CPU only.
usage: .venv/bin/python experiments/selftrain/filter.py GENS.json
writes experiments/selftrain/{SCORED.json, selfgen.jsonl, FILTER_REPORT.json}"""
import json, os, re, sys, hashlib
from collections import Counter, defaultdict
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "scripts", "verify"))
import prepare as P
import verify as V
H = os.path.dirname(os.path.abspath(__file__))
gens = json.load(open(sys.argv[1]))
spec = {c["id"]: c for c in json.load(open(os.path.join(H, "TASKS.json")))["tasks"]}
assert {g["task_id"] for g in gens} <= set(spec)
tasks = {t: V.read_task(os.path.join(ROOT, "data", "tasks", "train", t)) for t in spec}
items = []
for g in gens:
    code, pre = V.code_of(g["text"], g["finish"])
    items.append((tasks[g["task_id"]], code, pre))
res = V.run_many(items)
scored = []
for g, (t, code, pre), r in zip(gens, items, res):
    keep = bool(code) and r["functional_ok"] and "violated" not in r["rules"].values()
    scored.append({"task_id": g["task_id"], "seed": g["inference_seed"], "finish": g["finish"], "functional_ok": r["functional_ok"],
                   "strict": r["strict"], "rules": r["rules"], "error": (r["error"] or "")[:200], "eligible": keep,
                   "norm_sha": hashlib.sha256(re.sub(r"\s+", " ", code or "").strip().encode()).hexdigest()})
json.dump(scored, open(os.path.join(H, "SCORED.json"), "w"))
by_task = defaultdict(list)
for g, s in zip(gens, scored):
    if s["eligible"]: by_task[g["task_id"]].append((not s["strict"], s["seed"], s["norm_sha"], g))
rows, kept = [], Counter()
for tid in sorted(by_task):
    seen = set()
    for _, seed, sha, g in sorted(by_task[tid], key=lambda x: (x[0], x[1])):
        if sha in seen or kept[tid] >= 2: continue
        seen.add(sha); kept[tid] += 1
        msgs = P.build_messages(P.read_task(os.path.join(ROOT, "data", "tasks", "train", tid)), "blind")
        rows.append({"task_id": tid, "messages": msgs + [{"role": "assistant", "content": g["text"]}],
                     "source": "selftrain-v1 cc-v1 self-generation", "inference_seed": seed, "adapter_sha256": g["adapter_sha256"]})
with open(os.path.join(H, "selfgen.jsonl"), "w") as f:
    for r in rows: f.write(json.dumps(r) + "\n")
fam = {spec[t]["family"] for t in kept}
rule_tasks = {p: sum(1 for t in kept if any(r.startswith(p) for r in spec[t]["rules"])) for p in
              ("ACC", "CON", "DEL", "ERR", "LOG", "MIN", "PUR", "TRN")}
pool_rule = {p: sum(1 for t in spec if any(r.startswith(p) for r in spec[t]["rules"])) for p in rule_tasks}
gate = {"tasks>=100": len(kept) >= 100, "families>=40": len(fam) >= 40,
        **{f"{p}>=10": rule_tasks[p] >= 10 for p in ("DEL", "PUR", "TRN")}}
rep = {"generations": len(gens), "functional": sum(s["functional_ok"] for s in scored), "strict": sum(s["strict"] for s in scored),
       "eligible": sum(s["eligible"] for s in scored), "rows_kept": len(rows), "tasks_kept": len(kept), "tasks_in_pool": len(spec),
       "families_kept": len(fam), "families_in_pool": len({c["family"] for c in spec.values()}),
       "kept_tasks_by_rule": rule_tasks, "pool_tasks_by_rule": pool_rule,
       "rule_status": {p: dict(Counter(v for s in scored for r, v in s["rules"].items() if r.startswith(p))) for p in rule_tasks},
       "gate": gate, "gate_pass": all(gate.values()),
       "selfgen_sha256": hashlib.sha256(open(os.path.join(H, "selfgen.jsonl"), "rb").read()).hexdigest()}
json.dump(rep, open(os.path.join(H, "FILTER_REPORT.json"), "w"), indent=1)
print(json.dumps({k: v for k, v in rep.items() if k != "rule_status"}, indent=1))
