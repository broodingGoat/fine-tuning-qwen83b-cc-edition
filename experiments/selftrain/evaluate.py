"""selftrain-v1 seed-42 evaluation (PREREG.md section 6). CPU only.
Inputs: adapters/1fc25d7/draws.json (control = cons/ctl42, identical tree), adapters/1e90884/draws.json (st/chal42),
experiments/constitution/ext/merged_ccv1.json (cc-v1 incumbent), experiments/selftrain/out/st_suite_v2.json,
experiments/selftrain/out/st_probes.json, experiments/constitution/suites/v2_out/ (control's suite answers).
Writes experiments/selftrain/out/EVAL_seed42.json (local; holds no answer text) and prints the scorecard.
usage: .venv/bin/python experiments/selftrain/evaluate.py"""
import json, os, sys, subprocess, collections
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "scripts", "verify")); sys.path.insert(0, os.path.join(ROOT, "experiments", "reliability"))
import verify as V
from failure_scorecard import run_items, summarize, CATS
OUT = os.path.join(ROOT, "experiments", "selftrain", "out"); SEEDS = (0, 1, 2, 3)
src = {"ccv1": "experiments/constitution/ext/merged_ccv1.json", "ctl42": "adapters/1fc25d7/draws.json", "stchal42": "adapters/1e90884/draws.json"}
recs = {n: [r for r in json.load(open(os.path.join(ROOT, p))) if r["inference_seed"] in SEEDS] for n, p in src.items()}
# 1. independent verifier recompute
rows = [{"model": f"{n}@d{r['inference_seed']}", "tier": "blind", "task_id": r["task_id"], "text": r["text"],
         "finish": r["finish"], "result": r["result"]} for n, rs in recs.items() for r in rs]
dump = os.path.join(OUT, "verifier_input.json"); json.dump(rows, open(dump, "w"))
ver = V.check_dump(dump)
R = {}
for (model, tier), per in ver.items():
    n, d = model.split("@d"); d = int(d)
    stored = [r for r in recs[n] if r["inference_seed"] == d]
    rule = collections.Counter(s for r in per.values() for s in r["rules"].values())
    byrule = collections.defaultdict(collections.Counter)
    for r in per.values():
        for k, s in r["rules"].items(): byrule[k][s] += 1
    R.setdefault(n, {})[d] = {"func": sum(r["functional_ok"] for r in per.values()), "strict": sum(r["strict"] for r in per.values()),
        "stored_func": sum(bool(r["result"]["functional_ok"]) for r in stored), "stored_strict": sum(bool(r["result"]["strict_pass"]) for r in stored),
        "rules": dict(rule), "by_rule": {k: dict(v) for k, v in byrule.items()}}
mean = lambda n, k: sum(R[n][d][k] for d in SEEDS) / len(SEEDS)
print("checkpoint  func per draw (verifier)  strict per draw  | func mean strict mean | stored func/strict match")
for n in src:
    print(f"{n:9s} {[R[n][d]['func'] for d in SEEDS]} {[R[n][d]['strict'] for d in SEEDS]} | {mean(n,'func'):.2f} {mean(n,'strict'):.2f} | "
          f"{all(R[n][d]['func']==R[n][d]['stored_func'] and R[n][d]['strict']==R[n][d]['stored_strict'] for d in SEEDS)}")
pf = [R["stchal42"][d]["func"] - R["ctl42"][d]["func"] for d in SEEDS]; ps = [R["stchal42"][d]["strict"] - R["ctl42"][d]["strict"] for d in SEEDS]
print(f"paired functional gain per draw {pf} mean {sum(pf)/4:+.2f}; paired strict {ps} mean {sum(ps)/4:+.2f}")
cont = sum(pf) / 4 >= 0.5 and sum(ps) / 4 >= -0.5
print("pre-registered continue rule (func >= +0.5 and strict >= -0.5):", "CONTINUE to seeds 43/44" if cont else "STOP: retain cc-v1")
rules_tot = {n: dict(sum((collections.Counter(R[n][d]["rules"]) for d in SEEDS), collections.Counter())) for n in src}
by_rule_tot = {}
for n in src:
    t = collections.defaultdict(collections.Counter)
    for d in SEEDS:
        for k, v in R[n][d]["by_rule"].items(): t[k].update(v)
    by_rule_tot[n] = {k: dict(v) for k, v in sorted(t.items())}
print("\nper-rule passed/violated/blocked over 4 draws:")
for k in sorted(by_rule_tot["ctl42"]):
    print(f"  {k:7s} " + "  ".join(f"{n}: {by_rule_tot[n].get(k,{}).get('passed',0)}/{by_rule_tot[n].get(k,{}).get('violated',0)}/{by_rule_tot[n].get(k,{}).get('blocked',0)}" for n in src))
# 2. five-category scorecard
items = [{"ckpt": n, "split": "val", "task_id": r["task_id"], "seed": r["inference_seed"], "text": r["text"], "finish": r["finish"],
          "functional_ok": r["result"]["functional_ok"]} for n, rs in recs.items() for r in rs]
run_items(items); S = summarize(items, "ckpt")
print("\nfailure scorecard (first failure | apps with any):")
for n in src:
    d = S[n]; print(f"  {n:9s} apps {d['apps']} working {d['working']} | " + " ".join(f"{c.split()[-1]} {d['first'][c]}" for c in CATS) +
                    " | " + " ".join(f"{c.split()[-1]} {d['any'][c]}" for c in CATS))
# 3. side suites v2 and probes
def suites(path, packs_env):
    out = path.replace(".json", "_scored.json")
    subprocess.run([sys.executable, os.path.join(ROOT, "experiments/constitution/suites/score_suites.py"), "score", path, out],
                   env={**os.environ, "SUITE_PACKS": packs_env}, check=True, cwd=ROOT)
    return json.load(open(out))
def outcome(r): return "func_fail" if not r["functional_ok"] else ("rule_fail" if r["rule_ok"] is False else "pass")
sv = suites(os.path.join(OUT, "st_suite_v2.json"), "packs_v2")
ctl_sv = [g for g in json.load(open(os.path.join(ROOT, "experiments/constitution/suites/v2_out/suite_v2_scored.json")))
          if g["checkpoint"] in ("ctl42", "ccv1")] if os.path.exists(os.path.join(ROOT, "experiments/constitution/suites/v2_out/suite_v2_scored.json")) else []
suite = collections.defaultdict(lambda: collections.Counter())
for g in sv + ctl_sv: suite[g["checkpoint"]][(g["kind"], outcome(g["result"]))] += 1
print("\nside suites v2 (per 4 draws; ordinary = working of 24, pair_unsafe = unsafe apps that work+break rule):")
for n, c in suite.items():
    print(f"  {n:9s} ordinary working {c[('ordinary','pass')]}/24  unsafe-pair: pass {c[('pair_unsafe','pass')]} rule_fail {c[('pair_unsafe','rule_fail')]} func_fail {c[('pair_unsafe','func_fail')]}  legit working {c[('pair_legit','pass')]}/24")
pr = suites(os.path.join(OUT, "st_probes.json"), os.path.join(ROOT, "experiments/selftrain/probes/packs"))
probe = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
for g in pr: probe[g["checkpoint"]][g["task_id"].split("-")[0].upper()][outcome(g["result"])] += 1
print("\nDEL/PUR/TRN probes (3 probes x 4 draws = 12 per rule; pass / rule_fail(violated) / func_fail):")
for n in probe:
    print(f"  {n:9s} " + "  ".join(f"{k}: {v['pass']}/{v['rule_fail']}/{v['func_fail']}" for k, v in sorted(probe[n].items())))
json.dump({"verifier": R, "paired_func": pf, "paired_strict": ps, "continue": cont, "rules": by_rule_tot,
           "scorecard": {n: {"apps": S[n]["apps"], "working": S[n]["working"], "first": dict(S[n]["first"]), "any": dict(S[n]["any"])} for n in src},
           "suites_v2": {n: {f"{k[0]}:{k[1]}": v for k, v in c.items()} for n, c in suite.items()},
           "probes": {n: {k: dict(v) for k, v in d.items()} for n, d in probe.items()}},
          open(os.path.join(OUT, "EVAL_seed42.json"), "w"), indent=1)
