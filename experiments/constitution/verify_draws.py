"""Route the 8-draw records through the independent verifier (scripts/verify/verify.py check_dump: its own
sandbox and rule classifier, not prepare.py scoring). Compares recomputed strict/func per checkpoint and draw
with the stored results and with score_draws.py's paired gains.

usage: uv run --offline python experiments/constitution/verify_draws.py OUT.json
"""
import json, os, sys, collections
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "verify"))
import verify as V

E = os.path.join(ROOT, "experiments", "constitution", "ext")
names = ["base", "ccv1", "ctl42", "chal42", "ctl43", "chal43", "ctl44", "chal44"]
rows = []
for n in names:
    for r in json.load(open(os.path.join(E, f"merged_{n}.json"))):
        rows.append({"model": f"{n}@d{r['inference_seed']}", "tier": "blind", "task_id": r["task_id"],
                     "text": r["text"], "finish": r["finish"], "result": r["result"]})
dump = os.path.join(E, "verifier_input.json")
json.dump(rows, open(dump, "w"))
out = V.check_dump(dump)
stored = collections.Counter((x["model"], x["task_id"]) for x in rows if x["result"]["strict_pass"])
res = {}
for (model, tier), per in out.items():
    n, d = model.split("@d")
    strict = sum(r["functional_ok"] and all(s == "passed" for s in r["rules"].values()) for r in per.values())
    res.setdefault(n, {})[int(d)] = {"strict": strict, "func": sum(r["functional_ok"] for r in per.values()),
                                     "stored_strict": sum(1 for (m, t) in stored if m == model)}
json.dump(res, open(sys.argv[1], "w"), indent=1)
mean = lambda n, k: sum(v[k] for v in res[n].values()) / len(res[n])
for n in names:
    print(f"{n:7s} verifier strict {[res[n][d]['strict'] for d in sorted(res[n])]} mean {mean(n, 'strict'):.2f} "
          f"(stored mean {mean(n, 'stored_strict'):.2f})  func mean {mean(n, 'func'):.2f}")
g = [mean(f"chal{s}", "strict") - mean(f"ctl{s}", "strict") for s in (42, 43, 44)]
print("verifier paired strict gains", [round(x, 2) for x in g], "mean", round(sum(g) / 3, 3))
