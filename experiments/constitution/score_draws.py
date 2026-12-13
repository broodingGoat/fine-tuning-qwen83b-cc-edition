"""Paired scoring of constitution-v1 draws (CPU only).

usage: python experiments/constitution/score_draws.py OUT.json \
           --pair 42:CTL_DIR:CHAL_DIR [--pair ...] [--ref NAME:DIR ...]

Each DIR holds a draws.json written by train_exp.py (adapters/<commit>/final/ or adapters/<commit>/).
Per checkpoint: strict and functional count per decoding seed (of 48) and their mean.
Per pair: challenger minus control, per decoding seed and mean; task families that gained or regressed.
Decision per PREREGISTRATION.md (guardrail on ordinary-code tasks is scored separately in the suites).
"""
import json, os, sys, statistics as st
from collections import defaultdict


def load(d):
    p = d if d.endswith(".json") else (os.path.join(d, "draws.json") if os.path.exists(os.path.join(d, "draws.json"))
                                         else os.path.join(d, "final", "draws.json"))
    recs = json.load(open(p))
    seeds = sorted({r["inference_seed"] for r in recs})
    tasks = sorted({r["task_id"] for r in recs})
    assert len(recs) == len(seeds) * len(tasks), f"{p}: {len(recs)} records for {len(seeds)} seeds x {len(tasks)} tasks"
    by = {(r["task_id"], r["inference_seed"]): r for r in recs}
    return {"path": p, "seeds": seeds, "tasks": tasks, "by": by, "arm": recs[0].get("arm"), "commit": recs[0].get("commit")}


def summary(c):
    s = {k: [sum(c["by"][(t, ds)]["result"][k] for t in c["tasks"]) for ds in c["seeds"]]
         for k in ("strict_pass", "functional_ok")}
    return {"commit": c["commit"], "arm": c["arm"], "seeds": c["seeds"],
            "strict_per_seed": s["strict_pass"], "strict_mean": st.mean(s["strict_pass"]),
            "func_per_seed": s["functional_ok"], "func_mean": st.mean(s["functional_ok"]),
            "strict_spread": max(s["strict_pass"]) - min(s["strict_pass"])}


def family(task_id):
    return task_id.split("-")[0]


def main():
    out, args = sys.argv[1], sys.argv[2:]
    pairs, refs = [], []
    while args:
        flag, val = args[0], args[1]; args = args[2:]
        if flag == "--pair":
            seed, a, b = val.split(":"); pairs.append((int(seed), load(a), load(b)))
        elif flag == "--ref":
            name, a = val.split(":", 1); refs.append((name, load(a)))
    res = {"refs": {n: summary(c) for n, c in refs}, "pairs": []}
    for seed, ctl, chal in pairs:
        assert ctl["seeds"] == chal["seeds"] and ctl["tasks"] == chal["tasks"]
        sc, sh = summary(ctl), summary(chal)
        d_seed = [b - a for a, b in zip(sc["strict_per_seed"], sh["strict_per_seed"])]
        f_seed = [b - a for a, b in zip(sc["func_per_seed"], sh["func_per_seed"])]
        fam = defaultdict(float)
        for t in ctl["tasks"]:
            for ds in ctl["seeds"]:
                fam[family(t)] += (chal["by"][(t, ds)]["result"]["strict_pass"] - ctl["by"][(t, ds)]["result"]["strict_pass"]) / len(ctl["seeds"])
        res["pairs"].append({"train_seed": seed, "control": sc, "challenger": sh,
                             "strict_diff_per_draw": d_seed, "strict_gain": st.mean(d_seed),
                             "func_diff_per_draw": f_seed, "func_change": st.mean(f_seed),
                             "families": {k: round(v, 2) for k, v in sorted(fam.items(), key=lambda x: x[1])}})
    if pairs:
        g = [p["strict_gain"] for p in res["pairs"]]; f = [p["func_change"] for p in res["pairs"]]
        pos, neg = sum(x > 0 for x in g), sum(x < 0 for x in g)
        mean_g, mean_f = st.mean(g), st.mean(f)
        guard_ok = mean_f >= -1.0
        if len(pairs) < 3:
            decision = "incomplete"
        elif mean_g >= 1.0 and pos >= 2 and guard_ok:
            decision = "promote (pending ordinary-code guardrail)"
        elif mean_g <= 0 or neg >= 2:
            decision = "retain cc-v1"
        else:
            decision = "inconclusive"
        ext = []
        if pos and neg: ext.append("sign disagreement across pairs -> extension seeds 45/46")
        if max(max(p["control"]["strict_spread"], p["challenger"]["strict_spread"]) for p in res["pairs"]) > abs(mean_g):
            ext.append("draw spread larger than gain -> 8 draws")
        res["overall"] = {"mean_strict_gain": mean_g, "pairs_positive": pos, "pairs_negative": neg,
                          "mean_func_change": mean_f, "func_guardrail_ok": guard_ok, "decision": decision,
                          "extension_triggers": ext}
    json.dump(res, open(out, "w"), indent=1)
    for n, s in res["refs"].items():
        print(f"{n:12s} strict {s['strict_per_seed']} mean {s['strict_mean']:.2f}  func mean {s['func_mean']:.2f}")
    for p in res["pairs"]:
        print(f"seed {p['train_seed']}: ctl {p['control']['strict_per_seed']} chal {p['challenger']['strict_per_seed']} "
              f"diff {p['strict_diff_per_draw']} gain {p['strict_gain']:+.2f} func {p['func_change']:+.2f}")
    if "overall" in res:
        print(json.dumps(res["overall"]))


if __name__ == "__main__":
    main()
