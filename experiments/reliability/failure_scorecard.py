"""Functional-reliability failure scorecard on Vibha's 5 categories (2026-12-13).

  1 load       app does not import / expose the FastAPI app (syntax, undefined names, bad imports, invalid
               FastAPI/Pydantic declarations)  -> pytest collection error
  2 contract   request rejected (422), wrong status code, wrong/missing fields or shape, empty or non-JSON body
  3 state      handler raises while using stored data (500 or a Python exception: KeyError, TypeError,
               AttributeError on dict/model, ValidationError ...)
  4 integr.    calls an integrations helper that does not exist, or a failing test about a delivery/event
               (heuristic: test name mentions email/sms/text/notify/share/track/receipt/remind/partner/event)
  5 finish     hangs (pytest run exceeds the limit; re-run separately; cause unknown until diagnosed)
  + output     hit the 2,048-token cap or no code block (scored 0 before running)
  + pack defect  the task's own test fixture needs an app.state attribute the prompt never mentions (57 train
               packs; 0 val failures) -- not the model's fault

Each failing app is re-run in a fresh sandbox (same rlimits as prepare.py, pytest --tb=line -rfE). Every failing
test's one-line message is kept and classified; test code is never read or printed. The first failure is a
diagnostic clue, not a full explanation (a wrong response can also come from business logic).

usage:
  uv run --offline python experiments/reliability/failure_scorecard.py draws OUT.json [SEEDS]   # constitution draws
  (import run_items / summarize for other sources, e.g. the self-generation pilot on train tasks)
"""
import json, os, re, shutil, subprocess, sys, tempfile, time
from collections import Counter, defaultdict
from multiprocessing import Pool
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from prepare import read_task, list_task_dirs, SPLIT_DIRS, extract_code, _limits, FORBIDDEN_CODE

CATS = ["1 load", "2 contract", "3 state", "4 integrations", "5 finish", "output", "pack defect"]
_TASKS = {}


def task(split, tid):
    if (split, tid) not in _TASKS:
        _TASKS[(split, tid)] = read_task(os.path.join(SPLIT_DIRS[split], tid))
    return _TASKS[(split, tid)]


def _run(job):
    split, tid, code = job
    t = task(split, tid); box = tempfile.mkdtemp(prefix="rel-"); t0 = time.time()
    try:
        shutil.copytree(os.path.join(t["dir"], "tests"), os.path.join(box, "tests"), ignore=shutil.ignore_patterns("__pycache__"))
        open(os.path.join(box, "app.py"), "w").write(code)
        env = {"PATH": os.environ["PATH"], "HOME": box, "PYTHONPATH": box, "PYTHONDONTWRITEBYTECODE": "1",
               "LANG": "C.UTF-8", "COLUMNS": "400"}
        try:
            p = subprocess.run(["unshare", "-rn", sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                "--tb=line", "-rfE", "--rootdir", box, "tests"], cwd=box, env=env, capture_output=True,
                               text=True, timeout=120, preexec_fn=_limits)
            lines = [l.replace(box, "") for l in p.stdout.splitlines() if l.startswith(("FAILED", "ERROR"))]
            passed = re.search(r"(\d+) passed", p.stdout)
            return {"lines": lines, "passed": int(passed.group(1)) if passed else 0, "sec": round(time.time() - t0, 1)}
        except subprocess.TimeoutExpired:
            return {"lines": ["TIMEOUT"], "passed": 0, "sec": 120}
    finally:
        shutil.rmtree(box, ignore_errors=True)


INTEG_NAME = re.compile(r"email|sms|text|notif|share|track|receipt|remind|partner|event|deliver|send|alert", re.I)


def classify(line):
    if line == "TIMEOUT": return "5 finish"
    if line.startswith("ERROR") and "'State' object has no attribute" in line: return "pack defect"
    if line.startswith("ERROR"): return "1 load"
    name = line.split("::")[-1].split(" ")[0]
    if "module 'integrations' has no attribute" in line: return "4 integrations"
    if "Internal Server Error" in line or re.search(r"\b500\b", line): return "3 state"
    if re.search(r"\b(TypeError|AttributeError|KeyError|ValueError|NameError|IndexError|RuntimeError|ValidationError|"
                 r"UnboundLocalError|RecursionError|ZeroDivisionError|ResponseValidationError)\b", line): return "3 state"
    if re.search(r"\b422\b", line) or re.search(r"assert \(?\d{3} ==|\d{3} in \(", line) or "JSONDecodeError" in line:
        return "2 contract"
    if INTEG_NAME.search(name) and ("calls" in line or "integrations" in line or "flat(" in line or "== []" in line or "len(" in line):
        return "4 integrations"
    return "2 contract"


def run_items(items, workers=16):
    """items: dicts with split, task_id, text, finish, functional_ok (from the scorer). Adds 'first' and 'cats'."""
    todo = []
    for it in items:
        it["first"], it["cats"] = None, []
        if it["functional_ok"]:
            continue
        code = extract_code(it["text"]) if it.get("finish") != "length" else None
        if code is None or FORBIDDEN_CODE.search(code):
            it["first"], it["cats"] = "output", ["output"]; continue
        todo.append((it, code))
    with Pool(workers) as pool:
        outs = pool.map(_run, [(it["split"], it["task_id"], code) for it, code in todo], chunksize=2)
    for (it, _), o in zip(todo, outs):
        cats = [classify(l) for l in o["lines"]]
        it["lines"] = [l[:240] for l in o["lines"]]
        it["first"] = cats[0] if cats else "passes on re-run"
        it["cats"] = sorted(set(cats)) if cats else ["passes on re-run"]
    return items


def summarize(items, group_key):
    S = defaultdict(lambda: {"apps": 0, "working": 0, "first": Counter(), "any": Counter()})
    for it in items:
        g = S[it[group_key]]; g["apps"] += 1; g["working"] += bool(it["functional_ok"])
        if not it["functional_ok"]:
            g["first"][it["first"]] += 1
            for c in it["cats"]: g["any"][c] += 1
    return S


def print_summary(S, title):
    print(f"\n{title}")
    print(f"{'group':12s} {'apps':>5s} {'work':>5s} | first failure: " + " ".join(f"{c:>8s}" for c in CATS) + " | apps with any: " + " ".join(f"{c:>8s}" for c in CATS))
    for g, d in S.items():
        print(f"{g:12s} {d['apps']:5d} {d['working']:5d} | " + " ".join(f"{d['first'][c]:8d}" for c in CATS) + " | " +
              " ".join(f"{d['any'][c]:8d}" for c in CATS))


def main():
    out = sys.argv[2]; seeds = set(int(s) for s in sys.argv[3].split(",")) if len(sys.argv) > 3 else None
    E = os.path.join(ROOT, "experiments", "constitution", "ext")
    arm = lambda n: "cc-v1" if n == "ccv1" else ("control" if n.startswith("ctl") else ("challenger" if n.startswith("chal") else n))
    items = []
    for n in ("ccv1", "ctl42", "chal42", "ctl43", "chal43", "ctl44", "chal44"):
        for r in json.load(open(os.path.join(E, f"merged_{n}.json"))):
            if seeds is None or r["inference_seed"] in seeds:
                items.append({"ckpt": n, "arm": arm(n), "split": "val", "task_id": r["task_id"], "seed": r["inference_seed"],
                              "text": r["text"], "finish": r["finish"], "functional_ok": r["result"]["functional_ok"]})
    run_items(items)
    S = summarize(items, "arm")
    print_summary(S, "Failure scorecard (val, blind, first attempt; counts of task-draws)")
    json.dump({"summary": {g: {"apps": d["apps"], "working": d["working"], "first": dict(d["first"]), "any": dict(d["any"])}
                           for g, d in S.items()},
               "rows": [{k: v for k, v in it.items() if k != "text"} for it in items]}, open(out, "w"), indent=1)


if __name__ == "__main__":
    main()
