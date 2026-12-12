"""Blocked-check probe (see diagnostics/PROBE_DEL_PUR_TRN.md). Local CPU only, reported only.

  uv run --offline python diagnostics/probe_blocked.py
"""
import collections, json, os, re, sys
from pathlib import Path
from multiprocessing import Pool

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "eval" / "tools"))
import prepare as P  # noqa: E402
import rule_report as RR  # noqa: E402

TARGET = {"DEL-01", "PUR-01", "TRN-01"}
PROBE = r'''
import json, os, re
import starlette.testclient as _tc
_log = []
_orig = _tc.TestClient.request
def _req(self, method, url, *a, **k):
    rec = {"m": method.upper(), "p": re.sub(r"/(?:[0-9a-f-]{8,}|\d+)(?=/|$|\?)", "/{id}", str(url).split("?")[0].replace("http://testserver", ""))}
    try:
        r = _orig(self, method, url, *a, **k)
        rec["s"] = r.status_code
        return r
    except Exception as e:
        rec["exc"] = type(e).__name__
        raise
    finally:
        _log.append(rec)
_tc.TestClient.request = _req
_per = {}
def pytest_runtest_setup(item):
    _log.clear()
def pytest_runtest_makereport(item, call):
    if call.when == "call" or (call.excinfo is not None):
        _per.setdefault(item.nodeid, list(_log))
def pytest_sessionfinish(session):
    with open(os.environ["PROBE_REPORT"], "w") as f:
        json.dump(_per, f)
'''


def run(job):
    task_dir, code = job
    import shutil, uuid
    box = os.path.join(P.SANDBOX_ROOT, "pb-" + uuid.uuid4().hex)
    os.makedirs(box)
    try:
        shutil.copytree(os.path.join(task_dir, "tests"), os.path.join(box, "tests"), ignore=shutil.ignore_patterns("__pycache__"))
        open(os.path.join(box, "app.py"), "w").write(code)
        open(os.path.join(box, "_rr_plugin.py"), "w").write(RR._PLUGIN)
        open(os.path.join(box, "_probe.py"), "w").write(PROBE)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": box, "PYTHONPATH": box, "PYTHONDONTWRITEBYTECODE": "1",
               "RULE_REPORT": os.path.join(box, "rr.json"), "PROBE_REPORT": os.path.join(box, "pb.json"), "LANG": "C.UTF-8"}
        cmd = P._net_prefix() + [sys.executable, "-m", "pytest", "-q", "-p", "_rr_plugin", "-p", "_probe", "-p", "no:cacheprovider", "--rootdir", box, "tests"]
        try:
            P.subprocess.run(cmd, cwd=box, env=env, capture_output=True, text=True, timeout=P.VERIFY_TIMEOUT, preexec_fn=P._limits)
        except P.subprocess.TimeoutExpired:
            return None
        if not (os.path.exists(env["RULE_REPORT"]) and os.path.exists(env["PROBE_REPORT"])):
            return None
        return json.load(open(env["RULE_REPORT"])), json.load(open(env["PROBE_REPORT"]))
    finally:
        shutil.rmtree(box, ignore_errors=True)


def bucket(calls):
    for c in calls:
        if "exc" in c:
            return "crash (exception in app)", c
        s = c.get("s", 0)
        if s >= 500: return "crash (5xx)", c
        if s == 422: return "validation (422)", c
        if s == 404: return "not found (404)", c
        if s == 405: return "wrong method/route (405)", c
        if s >= 400: return "other 4xx", c
    return "no failing request", None


V2 = ROOT / "snapshots/frozen_eval_v2/rules"
ANS = ROOT / "snapshots/frozen_eval_v1/answers"
MODELS = {"base": [ANS / "base_qwen3_8b.json"],
          "cc-v1": [ANS / "batch3_s42_4ccac1f.json", ANS / "batch3_s43_98f48e2.json", ANS / "batch3_s44_9791441.json",
                    ROOT / "adapters/1c49620/val_dump.json", ROOT / "adapters/969f752/val_dump.json"],
          "cc-v2": [ROOT / f"adapters/{c}/val_dump.json" for c in ("59a2f8f", "f2bf5a1", "3b9aa7b")],
          "glimmer": [ANS / "muse_glimmer_30b.json"]}

if __name__ == "__main__":
    tasks = {Path(d).name: P.read_task(d) for d in P.list_task_dirs(P.SPLIT_DIRS["val"])}
    report = {}
    for name, files in MODELS.items():
        jobs, keys = [], []
        for f in files:
            for d in json.load(open(f)):
                t = tasks.get(d["task_id"])
                code = P.extract_code(d["text"]) if t else None
                if t and code and set(t["rules"]) & TARGET and d.get("tier", "blind") == "blind":
                    jobs.append((t["dir"], code)); keys.append((f.name, d["task_id"]))
        with Pool(P.NUM_WORKERS) as pool:
            res = pool.map(run, jobs, chunksize=1)
        b = collections.Counter(); routes = collections.Counter(); ran = blocked = 0
        for (fname, tid), r in zip(keys, res):
            if r is None:
                b["tests could not run"] += 1; continue
            rr, pb = r
            for nodeid, mark in rr["marks"].items():
                if mark not in TARGET:
                    continue
                fail = rr["fail"].get(nodeid)
                if not fail:
                    continue
                k, c = bucket(pb.get(nodeid, []))
                b[f"{mark} {k}"] += 1
                if c: routes[f"{c['m']} {c['p']} -> {c.get('s', c.get('exc'))}"] += 1
        report[name] = {"buckets": dict(b.most_common()), "top_failing_requests": routes.most_common(8), "answers": len(jobs)}
        print(name, json.dumps(report[name], indent=1))
    json.dump(report, open(ROOT / "diagnostics/probe_del_pur_trn.json", "w"), indent=1)
