"""Classify the FIRST failure of every non-working answer in the constitution-v1 draws (read-only, CPU).
Runs each answer's val tests in the same kind of sandbox as prepare.py (fresh temp dir, subprocess pytest, same rlimits)
but with pytest --tb=line -rfE so the first failing test's one-line message is kept. Test code is never read or printed.
usage: uv run --offline python experiments/constitution/blocked_audit.py OUT.json
"""
import json, os, re, shutil, subprocess, sys, tempfile, time
from collections import Counter, defaultdict
from multiprocessing import Pool
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT); os.chdir(ROOT)
from prepare import read_task, list_task_dirs, SPLIT_DIRS, extract_code, _limits, FORBIDDEN_CODE
TASKS = {t["id"]: t for t in (read_task(d) for d in list_task_dirs(SPLIT_DIRS["val"]))}
NAMES = ["ccv1", "ctl42", "chal42", "ctl43", "chal43", "ctl44", "chal44"]


def run(job):
    tid, code = job
    t = TASKS[tid]; box = tempfile.mkdtemp(prefix="blk-"); t0 = time.time()
    try:
        shutil.copytree(os.path.join(t["dir"], "tests"), os.path.join(box, "tests"), ignore=shutil.ignore_patterns("__pycache__"))
        open(os.path.join(box, "app.py"), "w").write(code)
        env = {"PATH": os.environ["PATH"], "HOME": box, "PYTHONPATH": box, "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8", "COLUMNS": "400"}
        try:
            p = subprocess.run(["unshare", "-rn", sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line",
                                "-rfE", "--rootdir", box, "tests"], cwd=box, env=env, capture_output=True, text=True,
                               timeout=120, preexec_fn=_limits)
            lines = [l.replace(box, "") for l in p.stdout.splitlines() if l.startswith(("FAILED", "ERROR"))]
            return {"lines": lines, "tail": p.stdout[-400:].replace(box, ""), "sec": time.time() - t0}
        except subprocess.TimeoutExpired:
            return {"lines": ["TIMEOUT 120s"], "sec": 120}
    finally:
        shutil.rmtree(box, ignore_errors=True)


def classify(first):
    s = first
    if s.startswith("TIMEOUT"): return "timeout (harness or infinite loop)"
    if s.startswith("ERROR"):
        if "SyntaxError" in s or "IndentationError" in s: return "app won't load: syntax error"
        if "ModuleNotFoundError" in s or "ImportError" in s: return "app won't load: bad import"
        if "integrations" in s and "AttributeError" in s: return "app won't load: calls a helper that doesn't exist"
        if "NameError" in s: return "app won't load: undefined name"
        return "app won't load: other error at startup"
    if "module 'integrations' has no attribute" in s: return "calls a helper that doesn't exist"
    if re.search(r"\b422\b", s): return "request rejected (422 schema/body mismatch)"
    if "Internal Server Error" in s or re.search(r"\b500\b", s): return "app crashed on request (500)"
    if re.search(r"assert \d{3} == \d{3}|assert \(\d{3} ==|\d{3} in \(", s): return "wrong status code"
    if re.search(r"\b(TypeError|AttributeError|KeyError|ValueError|NameError|IndexError|RuntimeError|ValidationError|"
                 r"PydanticUserError|FastAPIError|ResponseValidationError|UnboundLocalError)\b", s):
        return "app crashed on request (exception)"
    if "AssertionError" in s or "assert" in s: return "wrong response content/shape"
    return "other"


def main():
    E = os.path.join(ROOT, "experiments", "constitution", "ext")
    items, pre = [], Counter()
    for n in NAMES:
        for r in json.load(open(os.path.join(E, f"merged_{n}.json"))):
            if r["result"]["functional_ok"]:
                continue
            code = extract_code(r["text"])
            if r["finish"] == "length": pre[(n, "hit 2048-token cap")] += 1; continue
            if code is None: pre[(n, "no code block")] += 1; continue
            if FORBIDDEN_CODE.search(code): pre[(n, "touches test machinery")] += 1; continue
            items.append((n, r["task_id"], r["inference_seed"], code, r["result"].get("error"), r["result"].get("seconds")))
    with Pool(16) as pool:
        outs = pool.map(run, [(tid, code) for _, tid, _, code, _, _ in items], chunksize=4)
    by = defaultdict(Counter); rows = []
    for (n, tid, s, _, err, secs), o in zip(items, outs):
        first = (o["lines"] or ["(no failure line) " + o.get("tail", "")[-120:]])[0]
        c = classify(first)
        if c == "other" and not o["lines"]: c = "passes when re-run (possible flake)"
        g = "cc-v1" if n == "ccv1" else ("control" if n.startswith("ctl") else "challenger")
        by[g][c] += 1
        rows.append({"checkpoint": n, "task_id": tid, "seed": s, "first_failure": first[:300], "category": c,
                     "pod_error": err, "pod_seconds": secs, "local_seconds": round(o["sec"], 1)})
    for (n, c), v in pre.items():
        g = "cc-v1" if n == "ccv1" else ("control" if n.startswith("ctl") else "challenger"); by[g][c] += v
    json.dump({"summary": {g: dict(c.most_common()) for g, c in by.items()}, "rows": rows}, open(sys.argv[1], "w"), indent=1)
    for g in ("control", "challenger", "cc-v1"):
        tot = sum(by[g].values()); print(f"\n{g}: {tot} non-working answers")
        for c, v in by[g].most_common(): print(f"  {v:5d} {100 * v / tot:5.1f}%  {c}")
    ps = [r["pod_seconds"] for r in rows if r["pod_seconds"]]
    print("\npod sandbox seconds: max", round(max(ps), 1), "| >20s:", sum(x > 20 for x in ps), "| pod timeouts:",
          sum(r["pod_error"] == "timeout" for r in rows))


if __name__ == "__main__":
    main()
