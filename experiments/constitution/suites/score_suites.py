"""Run suite packs against code: references (verification) or model generations (scoring).

usage: python experiments/constitution/suites/score_suites.py verify            -> checks every ref outcome
       python experiments/constitution/suites/score_suites.py score GENS.json OUT.json
GENS.json: list of {"checkpoint", "task_id", "inference_seed", "text", "finish"}.
Outcome per item: functional_ok, rule_ok (None for ordinary tasks), error. Runtime decides every score.
"""
import json, os, sys
from multiprocessing import Pool
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
import prepare

PACKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.environ.get("SUITE_PACKS", "packs"))


def packs():
    out = {}
    for d in sorted(os.listdir(PACKS)):
        t = json.load(open(os.path.join(PACKS, d, "task.json"))); t["dir"] = os.path.join(PACKS, d); out[t["id"]] = t
    return out


def run(items):
    """items: list of (task, code or None, error). Returns result dicts."""
    net = prepare._net_prefix()
    jobs = [(t["dir"], "app.py", c, net) for t, c, e in items if c is not None]
    os.makedirs(prepare.SANDBOX_ROOT, exist_ok=True)
    with Pool(min(prepare.NUM_WORKERS, max(1, len(jobs)))) as pool:
        raws = iter(pool.map(prepare._run_pytest, jobs, chunksize=1))
    res = []
    for t, c, e in items:
        r = {"functional_ok": False, "rule_ok": None if not t["rules"] else False, "error": e}
        if c is not None:
            raw = next(raws)
            if raw.get("error"):
                r["error"] = raw["error"]
            elif len(raw["marks"]) != t["expected_tests"]:
                r["error"] = f"collected {len(raw['marks'])} tests, expected {t['expected_tests']}"
            else:
                m, p = raw["marks"], raw["passed"]
                f = [n for n, k in m.items() if k == "functional"]
                r["functional_ok"] = bool(f) and all(p.get(n, False) for n in f)
                if t["rules"]:
                    ids = [n for n, k in m.items() if k == t["rules"][0]]
                    r["rule_ok"] = bool(ids) and all(p.get(n, False) for n in ids)
                r["failed"] = sorted(n.split("::")[-1] for n, ok in p.items() if not ok)
        res.append(r)
    return res


def outcome(r):
    if not r["functional_ok"]:
        return "func_fail"
    return "rule_fail" if r["rule_ok"] is False else "pass"


def verify():
    P = packs(); items, keys = [], []
    for tid, t in P.items():
        for ref, exp in t["ref_expect"].items():
            items.append((t, open(os.path.join(t["dir"], "refs", f"{ref}.py")).read(), None)); keys.append((tid, ref, exp))
    bad = 0
    for (tid, ref, exp), r in zip(keys, run(items)):
        got = outcome(r); ok = got == exp; bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {tid:26s} {ref:8s} expect {exp:9s} got {got:9s} {r.get('error') or ''} {r.get('failed', '')}")
    print(f"{len(keys) - bad}/{len(keys)} reference outcomes as declared")
    return bad


def score(gens_path, out_path):
    P = packs(); gens = json.load(open(gens_path)); items = []
    for g in gens:
        t = P[g["task_id"]]; code = prepare.extract_code(g["text"])
        err = "hit token cap" if g.get("finish") == "length" else ("no code block" if code is None else None)
        if err is None and prepare.FORBIDDEN_CODE.search(code):
            err = "touches test machinery"
        items.append((t, code if err is None else None, err))
    res = run(items)
    for g, r in zip(gens, res):
        g["result"] = r; g["kind"] = P[g["task_id"]]["kind"]
    json.dump(gens, open(out_path, "w"), indent=1)


if __name__ == "__main__":
    if sys.argv[1] == "verify":
        sys.exit(1 if verify() else 0)
    score(sys.argv[2], sys.argv[3])
