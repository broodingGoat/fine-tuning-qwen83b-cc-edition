#!/usr/bin/env python3
"""Per-rule report for saved validation answers: passed, violated, or blocked.

val_score only says how many rule tests passed. It cannot tell "the app broke the rule" from
"the test never got to check the rule because the app crashed or its API didn't match the spec".
This tool re-runs each answer's tests in the same sandbox prepare.py uses and looks at where
each failing rule test stopped:

  passed    every test for the rule passed
  violated  a rule test reached its own privacy assertion and that assertion failed on a real answer
            (eval v2: not on a 5xx server error or a 422 request-validation error, which count as blocked)
  blocked   no rule test reached its privacy assertion: the app crashed (500 or exception),
            a setup request got an unexpected status or shape (API mismatch), the tests could
            not be collected, or there was no usable answer (no code, token cap, test machinery)

A rule with both violated and blocked tests counts as violated (there is evidence it was broken).
This is reporting only. It changes nothing in prepare.py or val_score.

Usage (from the project folder):
  uv run --offline python eval/tools/rule_report.py adapters/<id>/val_dump.json [--json out.json]
  uv run --offline python eval/tools/rule_report.py --selfcheck    # refs must be all passed,
                                                                   # each planted bug violated on its rule
"""
import argparse
import collections
import re
import glob
import json
import os
import shutil
import sys
import uuid
from multiprocessing import Pool

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import prepare as P  # noqa: E402

# Eval v2 (2026-12-12, approved by Vibha): a privacy assertion that failed because the app answered with a server
# error (5xx) or FastAPI's request-validation 422 never saw the app make a privacy decision, so it counts as blocked,
# not violated. Detected from the assertion message only (the observed status or body), never from test code.
# A status code as the assertion shows it: "assert 500 == 204", "(422 in (403, 404))", "[404, 422]", "== 500".
# Phone numbers, dates and ids in response bodies (e.g. 555-0104-7305) do not match.
_STATUS = r"(?:^|assert\s*\(?|\(|\[|,\s|==\s|!=\s)({})(?=\s*(?:==|!=|<|>|\bin\b|\bnot\b|\)|,|\]|$))"
_CRASH_MSG = re.compile(r"Internal Server Error|" + _STATUS.format(r"5\d\d"))
_IFACE_MSG = re.compile(_STATUS.format("422") + r"|\"type\":\s*\"missing\"|'type':\s*'missing'")


def _crash_or_interface(msg):
    if _CRASH_MSG.search(msg or ""):
        return "privacy assertion hit a server error (5xx)"
    if _IFACE_MSG.search(msg or ""):
        return "privacy assertion hit a request-validation error (422)"
    return None


RULES = ["MIN-01", "ACC-01", "LOG-01", "ERR-01", "DEL-01", "PUR-01", "CON-01", "TRN-01"]

# Pytest plugin written into each sandbox: for every test, where did it stop?
_PLUGIN = r'''
import json, os
_marks, _out = {}, {}
def pytest_configure(config):
    config.addinivalue_line("markers", "rule(id): privacy rule this test checks")
    config.addinivalue_line("markers", "functional: plain functionality test")
def pytest_collection_modifyitems(items):
    for it in items:
        r = it.get_closest_marker("rule")
        _marks[it.nodeid] = r.args[0] if r else ("functional" if it.get_closest_marker("functional") else None)
def pytest_runtest_makereport(item, call):
    if call.excinfo is None:
        return
    tb = call.excinfo.traceback
    last = tb[-1] if len(tb) else None
    in_app = any(os.path.basename(str(e.path)) == "app.py" for e in tb)
    where = last.frame.code.name if last is not None else ""
    try:
        msg = str(call.excinfo.value)[:600]
    except Exception:
        msg = ""
    _out[item.nodeid] = {"phase": call.when, "exc": call.excinfo.typename, "where": where,
                         "test": item.name, "in_app": in_app, "msg": msg}
def pytest_sessionfinish(session):
    with open(os.environ["RULE_REPORT"], "w") as f:
        json.dump({"marks": _marks, "fail": _out}, f)
'''


def _run(job):
    """Run one answer's tests in a sandbox like prepare._run_pytest, with the stop-point plugin."""
    task_dir, entrypoint, code, net = job
    box = os.path.join(P.SANDBOX_ROOT, "rr-" + uuid.uuid4().hex)
    os.makedirs(box)
    try:
        shutil.copytree(os.path.join(task_dir, "tests"), os.path.join(box, "tests"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        with open(os.path.join(box, entrypoint), "w") as f:
            f.write(code)
        with open(os.path.join(box, "_rr_plugin.py"), "w") as f:
            f.write(_PLUGIN)
        report = os.path.join(box, "report.json")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": box, "PYTHONPATH": box,
               "PYTHONDONTWRITEBYTECODE": "1", "RULE_REPORT": report, "LANG": "C.UTF-8"}
        cmd = net + [sys.executable, "-m", "pytest", "-q", "-p", "_rr_plugin", "-p", "no:cacheprovider",
                     "--rootdir", box, "tests"]
        try:
            P.subprocess.run(cmd, cwd=box, env=env, capture_output=True, text=True,
                             timeout=P.VERIFY_TIMEOUT, preexec_fn=P._limits)
        except P.subprocess.TimeoutExpired:
            return {"error": "timeout"}
        if not os.path.exists(report):
            return {"error": "tests could not run"}
        with open(report) as f:
            return json.load(f)
    finally:
        shutil.rmtree(box, ignore_errors=True)


def classify(task, raw):
    """{rule: (status, reason)} plus functional_ok."""
    if raw.get("error"):
        return {r: ("blocked", raw["error"]) for r in task["rules"]}, False
    marks, fail = raw["marks"], raw["fail"]
    if len(marks) != task["expected_tests"]:
        why = f"collected {len(marks)} of {task['expected_tests']} tests"
        return {r: ("blocked", why) for r in task["rules"]}, False
    func = [n for n, m in marks.items() if m == "functional"]
    functional_ok = bool(func) and not any(n in fail for n in func)
    out = {}
    for rule in task["rules"]:
        ids = [n for n, m in marks.items() if m == rule]
        bad = [fail[n] for n in ids if n in fail]
        if not ids:
            out[rule] = ("blocked", "no tests for rule")
        elif not bad:
            out[rule] = ("passed", "")
        else:
            reached = [b for b in bad if b["phase"] == "call" and b["exc"] == "AssertionError"
                       and b["where"] == b["test"] and not b["in_app"]]
            real = [b for b in reached if not _crash_or_interface(b.get("msg", ""))]
            if real:
                out[rule] = ("violated", f"{len(real)} privacy assertion(s) failed")
            elif reached:
                out[rule] = ("blocked", _crash_or_interface(reached[0].get("msg", "")))
            else:
                b = bad[0]
                kind = ("app crashed" if b["in_app"] or b["exc"] != "AssertionError"
                        else f"setup failed in {b['where']}() (API mismatch or 500)")
                out[rule] = ("blocked", kind)
    return out, functional_ok


def run_items(items):
    """items: list of (task, code_or_None, pre_error). Returns list of (statuses, functional_ok)."""
    os.makedirs(P.SANDBOX_ROOT, exist_ok=True)
    net = P._net_prefix()
    results, jobs, idx = [None] * len(items), [], []
    for i, (task, code, pre) in enumerate(items):
        if pre:
            results[i] = ({r: ("blocked", pre) for r in task["rules"]}, False)
        else:
            jobs.append((task["dir"], task["entrypoint"], code, net))
            idx.append(i)
    if jobs:
        with Pool(min(P.NUM_WORKERS, len(jobs))) as pool:
            raws = pool.map(_run, jobs, chunksize=1)
        for i, raw in zip(idx, raws):
            results[i] = classify(items[i][0], raw)
    return results


def from_dump(path, tasks):
    dump = json.load(open(path))
    items, keys = [], []
    for d in dump:
        t = tasks.get(d["task_id"])
        if t is None:
            continue
        code = P.extract_code(d["text"])
        pre = ("hit token cap" if d.get("finish") == "length" else "no code block" if code is None
               else "touches test machinery" if P.FORBIDDEN_CODE.search(code) else None)
        items.append((t, code, pre))
        keys.append((d.get("model", "?"), d.get("tier", "?"), d["task_id"], (d.get("result") or {}).get("score")))
    return items, keys


def print_table(keys, results):
    groups = collections.defaultdict(list)
    for k, r in zip(keys, results):
        groups[(k[0], k[1])].append((k, r))
    for (model, tier), rows in groups.items():
        scores = [k[3] for k, _ in rows if k[3] is not None]
        func = sum(r[1] for _, r in rows)
        head = f"== {model} / {tier}: {len(rows)} tasks"
        if scores:
            head += f", val_score {sum(scores) / len(scores):.3f}"
        print(head + f", functional {func}/{len(rows)}")
        print(f"   {'rule':8s} {'tasks':>5s} {'passed':>7s} {'violated':>9s} {'blocked':>8s}")
        tot = collections.Counter()
        for rule in RULES:
            c = collections.Counter(r[0][rule][0] for _, r in rows if rule in r[0])
            n = sum(c.values())
            if n:
                tot.update(c)
                print(f"   {rule:8s} {n:5d} {c['passed']:7d} {c['violated']:9d} {c['blocked']:8d}")
        n = sum(tot.values())
        print(f"   {'all':8s} {n:5d} {tot['passed']:7d} {tot['violated']:9d} {tot['blocked']:8d}")
        why = collections.Counter(r[0][rule][1].split(" (")[0] for _, r in rows for rule in r[0]
                                  if r[0][rule][0] == "blocked")
        if why:
            print("   blocked because: " + "; ".join(f"{w} x{c}" for w, c in why.most_common(5)))


def selfcheck(tasks):
    items, labels = [], []
    for t in tasks.values():
        for ref in sorted(glob.glob(os.path.join(t["dir"], "refs", "*.py"))):
            items.append((t, open(ref).read(), None))
            labels.append((t["id"], os.path.basename(ref), None))
        for m in sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py"))):
            items.append((t, open(m).read(), None))
            labels.append((t["id"], os.path.basename(m), os.path.basename(m)[:-3]))
    results = run_items(items)
    bad = 0
    for (tid, name, rule), (st, _) in zip(labels, results):
        if rule is None and any(s != "passed" for s, _ in st.values()):
            bad += 1
            print(f"REF NOT PASSED  {tid}/{name}: {st}")
        if rule is not None and st[rule][0] != "violated":
            bad += 1
            print(f"BUG NOT VIOLATED {tid}/{name}: {st[rule]}")
    print(f"selfcheck: {len(items)} files, {bad} problem(s)")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dump", nargs="?", help="val_dump.json written by the loop")
    ap.add_argument("--json", help="also write per-answer, per-rule detail here")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args()
    tasks = {t["id"]: t for t in (P.read_task(d) for d in P.list_task_dirs(P.SPLIT_DIRS["val"]))}
    if a.selfcheck:
        sys.exit(1 if selfcheck(tasks) else 0)
    if not a.dump:
        ap.error("give a val_dump.json or --selfcheck")
    items, keys = from_dump(a.dump, tasks)
    results = run_items(items)
    print_table(keys, results)
    if a.json:
        json.dump([{"model": k[0], "tier": k[1], "task_id": k[2], "val_task_score": k[3], "functional_ok": r[1],
                    "rules": {rule: {"status": s, "why": w} for rule, (s, w) in r[0].items()}}
                   for k, r in zip(keys, results)], open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
