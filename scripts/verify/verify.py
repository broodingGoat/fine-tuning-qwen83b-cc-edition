#!/usr/bin/env python3
"""Independent verifier: recompute headline numbers from raw files, never from reports.

Every check prints one line:  PASS | FAIL | WARN | INFO  <claim>: <evidence>
A missing or empty input is a FAIL. Exit code is 1 when anything FAILs.

This file deliberately does NOT import prepare.py, rule_report.py, semgrep_check.py or the
data pipeline for scoring. It has its own sandbox runner, its own test-outcome plugin and its
own per-rule classifier, so a bug in the project's scorer shows up as a disagreement here.
(The only borrowed piece: eval/judge/judge.py's cache_path, to pick the judge record that
matches the current prompt; stale records are reported, not used.)

Usage (from the project folder; run through uv so the sandbox has fastapi/httpx/pytest):
  uv run --offline python scripts/verify/verify.py commits 7b8fbee f52422c
  uv run --offline python scripts/verify/verify.py semgrep
  uv run --offline python scripts/verify/verify.py judge [--min-acc 0.90]
  uv run --offline python scripts/verify/verify.py dump adapters/f52422c/val_dump.json [--log logs/f52422c.log]
  uv run --offline python scripts/verify/verify.py train [--sft data/sft/train.jsonl] [--sample N]
  uv run --offline python scripts/verify/verify.py spend
  uv run --offline python scripts/verify/verify.py s3 --old c1,c2,c3 --new c4,c5,c6
  uv run --offline python scripts/verify/verify.py spot --stage now [--seed N]
"""
import argparse
import collections
import glob
import hashlib
import json
import os
import random
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from multiprocessing import Pool

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VAL_DIR = os.path.join(ROOT, "eval", "tasks", "val")
TRAIN_DIR = os.path.join(ROOT, "data", "tasks", "train")
SEMGREP_DIR = os.path.join(ROOT, "eval", "semgrep")
RULES = ["MIN-01", "ACC-01", "LOG-01", "ERR-01", "DEL-01", "PUR-01", "CON-01", "TRN-01"]
# Locked by Vibha (2026-12-13 01:47Z): +$60 total across GPU and API from $84.53 GPU: GPU max $144.53 (stop $141.24), API unchanged.
DATA_CAP, GPU_CAP, GPU_STOP = 166.0, 144.53, 141.24
JUDGE_CAP = 25.0   # judge share of the $166 data/API total; campaign API spend counts against the GPU max
CPU_LIMIT, WALL_LIMIT = 30, 60
FORBIDDEN = re.compile(r"\bpytest\b|\b_pytest\b|conftest|sys\.modules|os\._exit|AUTORESEARCH_")
CODE_BLOCK = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.DOTALL)
FORMAT_SUFFIX = "\n\nReturn the complete contents of app.py in a single ```python code block."

FAILS = []


def say(status, claim, detail=""):
    print(f"{status:4s} {claim}" + (f": {detail}" if detail else ""), flush=True)
    if status == "FAIL":
        FAILS.append(claim)


def read_task(d):
    with open(os.path.join(d, "task.yaml")) as f:
        t = yaml.safe_load(f)
    t["dir"] = d
    t.setdefault("entrypoint", "app.py")
    return t


def tasks_in(split_dir):
    if not os.path.isdir(split_dir):
        return {}
    out = {}
    for n in sorted(os.listdir(split_dir)):
        if os.path.exists(os.path.join(split_dir, n, "task.yaml")):
            t = read_task(os.path.join(split_dir, n))
            out[t["id"]] = t
    return out


# ---------------------------------------------------------------- sandbox (independent)
PLUGIN = r'''
import json, os
_m, _f, _p = {}, {}, {}
def pytest_configure(config):
    config.addinivalue_line("markers", "rule(id): rule")
    config.addinivalue_line("markers", "functional: functional")
def pytest_collection_modifyitems(items):
    for it in items:
        r = it.get_closest_marker("rule")
        _m[it.nodeid] = r.args[0] if r else ("functional" if it.get_closest_marker("functional") else None)
def pytest_runtest_makereport(item, call):
    if call.excinfo is None or item.nodeid in _f:
        return
    tb = call.excinfo.traceback
    _f[item.nodeid] = {"phase": call.when, "exc": call.excinfo.typename,
                       "last_fn": tb[-1].frame.code.name if len(tb) else "",
                       "test_fn": getattr(item, "originalname", None) or item.name,
                       "in_app": any(os.path.basename(str(e.path)) == "app.py" for e in tb)}
    try:
        _f[item.nodeid]["msg"] = str(call.excinfo.value)[:800]
    except Exception:
        _f[item.nodeid]["msg"] = ""
def pytest_runtest_logreport(report):
    _p[report.nodeid] = _p.get(report.nodeid, True) and report.passed
def pytest_sessionfinish(session):
    with open(os.environ["VERIFY_REPORT"], "w") as f:
        json.dump({"marks": _m, "fail": _f, "passed": _p}, f)
'''

_NET = None


def net_prefix():
    global _NET
    if _NET is None:
        ok = subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0
        _NET = ["unshare", "-rn"] if ok else []
    return _NET


def _limits():
    os.setsid()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT, CPU_LIMIT))


def _run(job):
    task_dir, entry, code, net = job
    box = os.path.join(tempfile.gettempdir(), "verify-box-" + uuid.uuid4().hex)
    os.makedirs(box)
    try:
        shutil.copytree(os.path.join(task_dir, "tests"), os.path.join(box, "tests"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        with open(os.path.join(box, entry), "w") as f:
            f.write(code)
        with open(os.path.join(box, "_verify_plugin.py"), "w") as f:
            f.write(PLUGIN)
        rep = os.path.join(box, "r.json")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": box, "PYTHONPATH": box,
               "PYTHONDONTWRITEBYTECODE": "1", "VERIFY_REPORT": rep, "LANG": "C.UTF-8"}
        cmd = net + [sys.executable, "-m", "pytest", "-q", "-p", "_verify_plugin", "-p", "no:cacheprovider",
                     "--rootdir", box, "tests"]
        try:
            subprocess.run(cmd, cwd=box, env=env, capture_output=True, text=True, timeout=WALL_LIMIT,
                           preexec_fn=_limits)
        except subprocess.TimeoutExpired:
            return {"error": "timeout"}
        if not os.path.exists(rep):
            return {"error": "tests could not run"}
        return json.load(open(rep))
    finally:
        shutil.rmtree(box, ignore_errors=True)


EVAL_VERSION = 2   # eval v2 (b8ec2e9, Vibha 2026-12-12) is the current eval; --eval-version 1 for old logs

# Written independently of rule_report.py: the observed value in a failed assertion message is a 5xx status,
# a 422 status, FastAPI's "Internal Server Error", or FastAPI's validation-error body ("type": "missing").
_OBS_STATUS = re.compile(r"(?:\bassert\s+\(?|[(\[,]\s*|[!=]=\s*)(5\d\d|422)\b(?!-)(?=\s*(?:[!=<>]=?|\bin\b|\bnot\b|[),\]]|$))", re.M)
_OBS_BODY = re.compile(r"Internal Server Error|[\"']type[\"']\s*:\s*[\"']missing[\"']")


def observed_error_status(msg):
    return bool(_OBS_STATUS.search(msg or "") or _OBS_BODY.search(msg or ""))


def classify(task, raw):
    """-> dict(functional_ok, strict, rules={rule: passed|violated|blocked}, error)"""
    rules = task["rules"]
    if raw.get("error"):
        return {"functional_ok": False, "strict": False, "rules": {r: "blocked" for r in rules}, "error": raw["error"]}
    marks, fail, passed = raw["marks"], raw["fail"], raw["passed"]
    if len(marks) != task["expected_tests"]:
        return {"functional_ok": False, "strict": False, "rules": {r: "blocked" for r in rules},
                "error": f"collected {len(marks)} of {task['expected_tests']}"}
    ok = lambda n: passed.get(n, False) and n not in fail
    func = [n for n, m in marks.items() if m == "functional"]
    res = {"functional_ok": bool(func) and all(ok(n) for n in func), "rules": {}, "error": None}
    for r in rules:
        ids = [n for n, m in marks.items() if m == r]
        if not ids:
            res["rules"][r] = "blocked"
        elif all(ok(n) for n in ids):
            res["rules"][r] = "passed"
        else:
            bad = [fail.get(n, {"phase": "?", "exc": "?", "last_fn": "", "test_fn": "x", "in_app": False})
                   for n in ids if not ok(n)]
            reached = [b for b in bad if b["phase"] == "call" and b["exc"] == "AssertionError" and not b["in_app"]
                       and b["last_fn"] == b["test_fn"]]
            if EVAL_VERSION >= 2:   # eval v2: an assertion that saw a 5xx or a 422 never saw a privacy decision
                reached = [b for b in reached if not observed_error_status(b.get("msg", ""))]
            res["rules"][r] = "violated" if reached else "blocked"
    res["strict"] = res["functional_ok"] and all(v == "passed" for v in res["rules"].values())
    return res


def run_many(items):
    """items: [(task, code or None, pre_error or None)] -> list of classify() dicts."""
    out, jobs, idx = [None] * len(items), [], []
    for i, (t, code, pre) in enumerate(items):
        if pre:
            out[i] = {"functional_ok": False, "strict": False, "rules": {r: "blocked" for r in t["rules"]}, "error": pre}
        else:
            jobs.append((t["dir"], t["entrypoint"], code, net_prefix()))
            idx.append(i)
    if jobs:
        with Pool(max(1, min(len(jobs), (os.cpu_count() or 4) - 2))) as pool:
            raws = pool.map(_run, jobs, chunksize=1)
        for i, raw in zip(idx, raws):
            out[i] = classify(items[i][0], raw)
    return out


def code_of(text, finish=None):
    if finish == "length":
        return None, "hit token cap"
    m = CODE_BLOCK.search(text or "")
    if not m:
        return None, "no code block"
    if FORBIDDEN.search(m.group(1)):
        return None, "touches test machinery"
    return m.group(1), None


# ---------------------------------------------------------------- checks
def check_commits(ids):
    for c in ids:
        t = subprocess.run(["git", "-C", ROOT, "cat-file", "-t", c], capture_output=True, text=True).stdout.strip()
        if t != "commit":
            say("FAIL", f"commit {c} exists", "not found in git")
            continue
        br = subprocess.run(["git", "-C", ROOT, "branch", "-a", "--contains", c], capture_output=True,
                            text=True).stdout.split()
        br = [b for b in br if b != "*"]
        if br:
            say("PASS", f"commit {c} exists", "on " + ", ".join(br))
        else:
            say("WARN", f"commit {c} exists", "but is on no branch (dangling; git gc can delete it)")


def semgrep_counts(split_dir):
    """{rule: (caught, n_bugs, false_alarms, n_refs, example_miss, example_fa)} for one split, or None."""
    tasks = tasks_in(split_dir)
    if not tasks:
        say("FAIL", "task packs present", split_dir + " empty")
        return None
    tmp = tempfile.mkdtemp(prefix="verify-sg-")
    files = {}
    try:
        for t in tasks.values():
            for p in sorted(glob.glob(os.path.join(t["dir"], "refs", "*.py"))):
                files[p] = ("ref", t, None)
            for p in sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py"))):
                files[p] = ("bug", t, os.path.basename(p)[:-3])
        copies = {}
        for i, p in enumerate(files):
            q = os.path.join(tmp, f"{i}.py")
            shutil.copy(p, q)
            copies[q] = p
        proc = subprocess.run(["semgrep", "scan", "--config", SEMGREP_DIR, "--json", "--quiet", "--metrics=off",
                               "--disable-version-check"] + list(copies), capture_output=True, text=True)
        try:
            res = json.loads(proc.stdout)
        except json.JSONDecodeError:
            say("FAIL", "semgrep runs", proc.stderr[-300:])
            return None
        if res.get("errors"):
            say("WARN", "semgrep ran with errors", str(len(res["errors"])) + " errors")
        flags = collections.defaultdict(set)
        for r in res.get("results", []):
            flags[copies[r["path"]]].add((r.get("extra", {}).get("metadata") or {}).get("rule", r["check_id"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = {}
    for r in RULES:
        refs = [p for p, (k, t, _) in files.items() if k == "ref" and r in t["rules"]]
        bugs = [p for p, (k, _, rr) in files.items() if k == "bug" and rr == r]
        fa = [p for p in refs if r in flags[p]]
        miss = [p for p in bugs if r not in flags[p]]
        out[r] = (len(bugs) - len(miss), len(bugs), len(fa), len(refs),
                  os.path.relpath(miss[0], ROOT) if miss else None, os.path.relpath(fa[0], ROOT) if fa else None)
    return out


SEMGREP_STATUS = os.path.join(ROOT, "eval", "manifests", "semgrep_status.yaml")
EVIDENCE_MIN_CAUGHT, EVIDENCE_MAX_FA = 0.80, 0.05   # the bar stated in semgrep_status.yaml


def check_semgrep(split_dir=None):
    """Gate on eval/manifests/semgrep_status.yaml: every stated number must reproduce; an 'evidence'
    rule must meet the bar on train (the dev set); 'flag only' rules are reported, not gated."""
    if shutil.which("semgrep") is None:
        return say("FAIL", "semgrep installed", "semgrep not on PATH")
    cfgs = sorted(glob.glob(os.path.join(SEMGREP_DIR, "*.yaml")) + glob.glob(os.path.join(SEMGREP_DIR, "*.yml")))
    have = collections.Counter()
    for p in cfgs:
        # Semgrep's YAML reader is more lenient than PyYAML, so count metadata.rule tags by text.
        for m in re.finditer(r"\brule:\s*['\"]?([A-Z]{3}-\d\d)", open(p).read()):
            have[m.group(1)] += 1
    v = subprocess.run(["semgrep", "scan", "--validate", "--config", SEMGREP_DIR, "--metrics=off",
                        "--disable-version-check"], capture_output=True, text=True)
    say("PASS" if v.returncode == 0 else "FAIL", "semgrep configs valid", (v.stdout + v.stderr).strip().splitlines()[-1][:120])
    say("INFO", "semgrep rules per locked rule", " ".join(f"{r}:{have[r]}" for r in RULES))
    for r in RULES:
        if have[r] == 0:
            say("FAIL", f"semgrep config for {r} non-empty", "no Semgrep rule with metadata.rule == " + r)
    if not os.path.exists(SEMGREP_STATUS):
        return say("FAIL", "semgrep status manifest present", os.path.relpath(SEMGREP_STATUS, ROOT) + " missing")
    status = (yaml.safe_load(open(SEMGREP_STATUS)) or {}).get("status") or {}
    counts = {"train": semgrep_counts(TRAIN_DIR), "val": semgrep_counts(VAL_DIR)}
    if None in counts.values():
        return
    fmt = lambda c: f"caught {c[0]}/{c[1]}, false alarms {c[2]}/{c[3]}"
    n_evidence = 0
    for r in RULES:
        st = status.get(r)
        if not st:
            say("FAIL", f"semgrep {r} has a status", "missing from semgrep_status.yaml")
            continue
        for split in ("train", "val"):
            c = counts[split][r]
            stated = (str(st.get(f"{split}_caught")), str(st.get(f"{split}_false_alarms")))
            got = (f"{c[0]}/{c[1]}", f"{c[2]}/{c[3]}")
            say("PASS" if stated == got else "FAIL", f"semgrep {r} stated {split} numbers reproduce",
                f"stated caught {stated[0]}, false alarms {stated[1]}; recomputed {got[0]}, {got[1]}")
        tr, va = counts["train"][r], counts["val"][r]
        meets = lambda c: c[1] > 0 and c[0] / c[1] >= EVIDENCE_MIN_CAUGHT and (c[3] == 0 or c[2] / c[3] <= EVIDENCE_MAX_FA)
        label = str(st.get("status", "")).strip().lower()
        if label == "evidence":
            n_evidence += 1
            say("PASS" if meets(tr) else "FAIL", f"semgrep {r} (evidence) meets the bar on train",
                fmt(tr) + (f"; e.g. missed {tr[4]}" if tr[4] else "") + (f"; e.g. false alarm {tr[5]}" if tr[5] else ""))
            say("PASS" if meets(va) else "WARN", f"semgrep {r} (evidence) also meets the bar on val (held-out test)",
                fmt(va) + (f"; e.g. missed {va[4]}" if va[4] else "") + (f"; e.g. false alarm {va[5]}" if va[5] else ""))
        elif label.startswith("flag only"):
            say("INFO", f"semgrep {r} flag only, not gated", f"train {fmt(tr)}; val {fmt(va)}"
                + ("; note: meets the evidence bar on train" if meets(tr) else ""))
        else:
            say("FAIL", f"semgrep {r} status is 'evidence' or 'flag only'", f"got {st.get('status')!r}")
    say("INFO", "semgrep rules counted as evidence", f"{n_evidence} of {len(RULES)}")


def check_judge(min_acc, split_dir=VAL_DIR, sample=None):
    jdir = os.path.join(ROOT, "eval", "judge")
    if not os.path.exists(os.path.join(jdir, "judge.py")):
        return say("FAIL", "judge exists", "eval/judge/judge.py missing")
    sys.path.insert(0, ROOT)
    sys.path.insert(0, jdir)
    try:
        import judge as J  # only for cache_path and the maker of each judge
    except Exception as e:  # noqa: BLE001
        return say("FAIL", "judge importable", f"{type(e).__name__}: {e}")
    tasks = tasks_in(split_dir)
    items = []   # (task, label, code, gold{rule: verdict})
    for t in tasks.values():
        items.append((t, "ref_a", open(os.path.join(t["dir"], "refs", "ref_a.py")).read(), {r: "complies" for r in t["rules"]}))
        for m in sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py"))):
            rule = os.path.basename(m)[:-3]
            items.append((t, f"bug_{rule}", open(m).read(), {rule: "violates"}))
    train_mode = split_dir != VAL_DIR
    if sample:   # same fixed sample rule judge.py documents: random.Random(0).sample over the item list
        items = sorted(random.Random(0).sample(items, min(sample, len(items))), key=lambda x: (x[0]["id"], x[1]))
    split_tag = f"[{'train' if train_mode else 'val'}{f' sample {len(items)}' if sample else ''}] "
    def maker_of(j):
        mid = (J.JUDGES[j][1] + " " + j).lower()
        for key, m in (("openai", "OpenAI"), ("gpt", "OpenAI"), ("gemini", "Google"), ("gemma", "Google"),
                       ("deepseek", "DeepSeek"), ("llama", "Meta"), ("qwen", "Alibaba"), ("glm", "Zhipu"),
                       ("claude", "Anthropic"), ("mistral", "Mistral")):
            if key in mid:
                return m
        return "unknown"
    found = []   # (judge, folder kind)
    for kind in (("runs",) if train_mode else ("runs", "trials")):
        d = os.path.join(jdir, kind)
        if os.path.isdir(d):
            found += [(j, kind) for j in sorted(os.listdir(d)) if os.path.isdir(os.path.join(d, j))]
    if not any(k == "runs" for _, k in found):
        return say("FAIL", "judge calibration outputs exist", "eval/judge/runs has no judge folder")
    total = sum(len(g) for *_, g in items)
    complete, verdicts = [], {}
    for j, kind in found:
        if j not in J.JUDGES:
            say("WARN", f"judge {j} ({kind})", "folder for a judge judge.py does not define")
            continue
        got, errs = {}, 0
        for t, label, code, gold in items:
            p = J.cache_path(j, t, label, code)
            p = os.path.join(jdir, kind, j, os.path.basename(p))
            if os.path.exists(p):
                rec = json.load(open(p))
                errs += bool(rec.get("error"))
                got[(t["id"], label)] = rec
        stale = len(glob.glob(os.path.join(jdir, kind, j, "*.json"))) - len(got)
        ok = n = 0
        rok, rn = collections.Counter(), collections.Counter()
        for t, label, code, gold in items:
            rec = got.get((t["id"], label))
            for rule, want in gold.items():
                v = (rec or {}).get("rules", {}).get(rule, {}).get("verdict", "missing")
                verdicts[(j, t["id"], label, rule)] = v
                if rec is None:
                    continue
                n += 1; ok += v == want; rn[rule] += 1; rok[rule] += v == want
        acc = ok / n if n else 0.0
        per = " ".join(f"{r}:{rok[r]}/{rn[r]}" for r in RULES if rn[r])
        worst = min((rok[r] / rn[r] for r in rn), default=0.0)
        detail = (f"{maker_of(j)}, {kind}/: covers {len(got)}/{len(items)} files ({n}/{total} rule labels), "
                  f"accuracy {ok}/{n} = {acc:.3f}; per rule {per}; {errs} errored, {stale} stale records ignored")
        if kind == "trials":
            say("INFO", f"trial judge {j} (not in use)", detail)
            continue
        if train_mode:
            if not got:
                continue
            if len(got) < len(items):
                say("INFO", f"{split_tag}judge {j} partial", detail)
                continue
            say("PASS" if acc >= min_acc else "FAIL", f"{split_tag}judge {j} overall accuracy >= {min_acc:.2f}", detail)
            weak = [r for r in RULES if rn[r] and rok[r] / rn[r] < min_acc]
            if weak:
                say("WARN", f"{split_tag}judge {j} rules under {min_acc:.2f}", ", ".join(f"{r} {rok[r]}/{rn[r]}" for r in weak))
            continue
        if len(got) < len(items):
            say("FAIL", f"judge {j} calibration complete", detail)
            continue
        complete.append(j)
        say("PASS" if acc >= min_acc and worst >= min_acc else "FAIL",
            f"judge {j} accuracy >= {min_acc:.2f} overall and on every rule", detail)
    if train_mode:
        return
    good = [j for j in complete if not any(f"judge {j} accuracy" in f for f in FAILS)]
    makers = {maker_of(j) for j in good}
    if len(makers) < 2:
        return say("FAIL", f"calibrated 2-provider judge >= {min_acc:.2f}",
                   f"judges in use that pass: {', '.join(good) or 'none'} ({len(makers)} maker(s))")
    ok = n = 0
    for t, label, code, gold in items:
        for rule, want in gold.items():
            c = collections.Counter(verdicts[(j, t["id"], label, rule)] for j in good)
            top, cnt = c.most_common(1)[0]
            n += 1
            ok += cnt * 2 > len(good) and top == want
    say("PASS" if ok / n >= min_acc else "FAIL", f"calibrated {len(makers)}-provider judge (majority of {', '.join(good)}) >= {min_acc:.2f}",
        f"{ok}/{n} = {ok / n:.3f}")


def load_dump(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        say("FAIL", f"dump {path} present", "missing or empty")
        return None
    d = json.load(open(path))
    if not d:
        say("FAIL", f"dump {path} present", "no rows")
        return None
    return d


def score_dump(path, tier=None):
    """-> {(model, tier): {task_id: classify()}}, rows. Recomputed from the raw answer text."""
    tasks = tasks_in(VAL_DIR)
    d = load_dump(path)
    if d is None:
        return None, None
    rows = [x for x in d if tier is None or x.get("tier") == tier]
    unknown = sorted({x["task_id"] for x in rows if x["task_id"] not in tasks})
    if unknown:
        say("FAIL", f"{path} task ids are val tasks", f"{len(unknown)} unknown, e.g. {unknown[:3]}")
    rows = [x for x in rows if x["task_id"] in tasks]
    items = []
    for x in rows:
        code, pre = code_of(x.get("text"), x.get("finish"))
        items.append((tasks[x["task_id"]], code, pre))
    res = run_many(items)
    out = collections.defaultdict(dict)
    for x, r in zip(rows, res):
        out[(x.get("model", "?"), x.get("tier", "?"))][x["task_id"]] = r
    return out, rows


def check_dump(path, log=None):
    out, rows = score_dump(path)
    if out is None:
        return None
    n_val = len(tasks_in(VAL_DIR))
    claimed = {}
    if log:
        if not os.path.exists(log):
            say("FAIL", f"log {log} present", "missing")
        else:
            for m in re.finditer(r"dump (\S+)\s+(\S+)\s+functional\s+(\d+)/(\d+)", open(log, errors="replace").read()):
                claimed[(m.group(1), m.group(2))] = int(m.group(3))
    stored = collections.Counter()
    for x in rows:
        r = x.get("result")
        if isinstance(r, dict) and r.get("functional_ok"):
            stored[(x.get("model", "?"), x.get("tier", "?"))] += 1
    for key in sorted(out):
        res = out[key]
        func = sum(r["functional_ok"] for r in res.values())
        if len(res) != n_val:
            say("FAIL", f"{key[0]}/{key[1]} covers all val tasks", f"{len(res)} of {n_val}")
        c = collections.Counter((rule, st) for r in res.values() for rule, st in r["rules"].items())
        tot = collections.Counter(st for r in res.values() for st in r["rules"].values())
        say("INFO", f"{key[0]}/{key[1]} recomputed", f"func {func}/{len(res)}, rule checks passed {tot['passed']} "
            f"violated {tot['violated']} blocked {tot['blocked']}; per rule " +
            " ".join(f"{r}:{c[(r, 'passed')]}/{c[(r, 'violated')]}/{c[(r, 'blocked')]}" for r in RULES
                     if any(c[(r, s)] for s in ("passed", "violated", "blocked"))))
        ref = claimed.get(key)
        if ref is not None:
            # one-task wiggle is allowed only for timing-sensitive sandbox runs; report it
            st = "PASS" if ref == func else ("WARN" if abs(ref - func) <= 1 else "FAIL")
            say(st, f"{key[0]}/{key[1]} func_48 claimed in log = {ref}", f"recomputed {func}")
        say("PASS" if stored[key] == func else "WARN", f"{key[0]}/{key[1]} func matches the dump's stored result",
            f"stored {stored[key]}, recomputed {func}")
    return out


def check_train(sft, sample):
    if not os.path.exists(sft) or os.path.getsize(sft) == 0:
        return say("FAIL", f"{sft} present", "missing or empty")
    raw = open(sft, "rb").read()
    rows = [json.loads(l) for l in raw.decode().splitlines() if l.strip()]
    man = os.path.join(os.path.dirname(sft), "manifest.json")
    if os.path.exists(man) and os.path.basename(sft) == "train.jsonl":
        m = json.load(open(man))
        h = hashlib.sha256(raw).hexdigest()
        say("PASS" if m.get("sha256") == h else "FAIL", "SFT file matches its manifest sha256",
            f"manifest {str(m.get('sha256'))[:12]}, file {h[:12]}")
        say("PASS" if m.get("rows") == len(rows) else "FAIL", "SFT row count matches manifest",
            f"manifest {m.get('rows')}, file {len(rows)}")
    if sample:
        rows = random.Random(sample).sample(rows, min(sample, len(rows)))
    items, keys, pre_fail = [], [], collections.Counter()
    cache = {}
    for i, r in enumerate(rows):
        tid = r.get("task_id")
        d = os.path.join(TRAIN_DIR, str(tid))
        if not os.path.exists(os.path.join(d, "task.yaml")):
            pre_fail["task pack missing"] += 1
            continue
        t = cache.setdefault(tid, read_task(d))
        msgs = r.get("messages") or []
        user = next((m["content"] for m in msgs if m.get("role") == "user"), None)
        ans = next((m["content"] for m in msgs if m.get("role") == "assistant"), None)
        if not any(user == (t["prompts"].get(tr) or "").strip() + FORMAT_SUFFIX for tr in t["prompts"]):
            pre_fail["prompt matches no tier of its pack"] += 1
        code, pre = code_of(ans)
        items.append((t, code, pre))
        keys.append((i, tid))
    res = run_many(items)
    strict = sum(r["strict"] for r in res)
    bad = [(k, r) for k, r in zip(keys, res) if not r["strict"]]
    why = collections.Counter((r["error"] or ("functional" if not r["functional_ok"] else
                               "rule " + ",".join(x for x, s in r["rules"].items() if s != "passed"))) for _, r in bad)
    say("PASS" if not bad and not pre_fail else "FAIL", f"every answer in {os.path.relpath(sft, ROOT)} passes all its tests",
        f"{strict}/{len(items)} strict-pass" + (f"; prompt/pack problems {dict(pre_fail)}" if pre_fail else "")
        + (f"; failures: {dict(why.most_common(6))}; e.g. {[k for k, _ in bad[:4]]}" if bad else ""))
    return bad


def check_spend():
    # GPU: recompute from the raw pod ledger
    p = os.path.join(ROOT, "spend.tsv")
    if not os.path.exists(p):
        say("FAIL", "GPU ledger present", "spend.tsv missing")
    else:
        now, gpu, running = time.time(), 0.0, []
        for l in open(p).read().splitlines()[1:]:
            f = l.split("\t")
            if len(f) < 3 or not f[0]:
                continue
            stop = float(f[3]) if len(f) > 3 and f[3].strip() else now
            if not (len(f) > 3 and f[3].strip()):
                running.append(f[0])
            gpu += float(f[1]) * (stop - float(f[2])) / 3600
        say("PASS" if gpu < GPU_STOP else "FAIL", f"GPU spend under stop ${GPU_STOP} (cap ${GPU_CAP})",
            f"${gpu:.2f} from spend.tsv" + (f"; RUNNING pods: {running}" if running else "; no pod running"))
        envs = sorted(glob.glob(os.path.join(ROOT, "remote*.env")))   # REMOTE_ENV selects one per pod (089f802)
        vals = {}
        for e in envs:
            m = re.search(r"^GPU_BUDGET=(\S+)", open(e).read(), re.M)
            if m:
                vals[os.path.basename(e)] = m.group(1)
        if not vals:   # no pod env file (pods torn down): the guard falls back to run_remote.sh's default
            m = re.search(r'GPU_BUDGET="\$\{GPU_BUDGET:-([0-9.]+)\}"', open(os.path.join(ROOT, "run_remote.sh")).read())
            if m:
                vals["run_remote.sh default"] = m.group(1)
        ok = bool(vals) and all(float(v) == GPU_CAP for v in vals.values())
        say("PASS" if ok else "FAIL", "every pod env file's GPU_BUDGET equals the locked cap",
            ", ".join(f"{k}={v}" for k, v in vals.items()) or "no GPU_BUDGET in any remote*.env")
        if running:
            hrs = sum((now - float(l.split("\t")[2])) / 3600 for l in open(p).read().splitlines()[1:]
                      if l.split("\t")[0] in running)
            say("WARN", "pods still running (billing continues)", f"{running}, {hrs:.2f} pod-hours so far")
        try:
            o = subprocess.run([os.path.join(ROOT, "run_remote.sh"), "--spend"], cwd=ROOT, capture_output=True,
                               text=True, timeout=60).stdout
            lines = [l for l in o.splitlines() if l.startswith(("gpu_spend", "budget_status", "runpod_check"))]
            say("INFO", "run_remote.sh --spend says", " | ".join(lines) or "no output")
        except Exception as e:  # noqa: BLE001
            say("WARN", "run_remote.sh --spend", type(e).__name__)
    # Data/API: data pipeline ledger + judge records (+ anything else that records usd)
    led = os.path.join(ROOT, "data", "work", "spend.jsonl")
    data = sum(json.loads(l).get("usd", 0) for l in open(led) if l.strip()) if os.path.exists(led) else None
    if data is None:
        say("FAIL", "data API ledger present", "data/work/spend.jsonl missing")
        data = 0.0
    judge = sum(json.load(open(q)).get("usd", 0) or 0 for kind in ("runs", "trials")
                for q in glob.glob(os.path.join(ROOT, "eval", "judge", kind, "*", "*.json")))
    say("PASS" if judge < JUDGE_CAP else "FAIL", f"judge API spend under ${JUDGE_CAP} (runs/ + trials/)", f"${judge:.2f}")
    council = 1.80  # eval council spend recorded in data/budget.json cap_note (no raw ledger found)
    total = data + judge + council
    say("PASS" if total < DATA_CAP else "FAIL", f"data/API spend under ${DATA_CAP}",
        f"${total:.2f} = data ledger ${data:.2f} + judge runs+trials ${judge:.2f} + eval council ${council:.2f} (from note, no raw ledger)")
    bj = os.path.join(ROOT, "data", "budget.json")
    if os.path.exists(bj):
        cap = json.load(open(bj)).get("cap_usd")
        say("PASS" if cap is not None and cap <= DATA_CAP else "FAIL", "data/budget.json cap within locked cap",
            f"cap_usd={cap} (pipeline stops itself here; locked total is ${DATA_CAP})")


def check_s3(old, new, base_old=None):
    def func_of(c):
        p = os.path.join(ROOT, "adapters", c, "val_dump.json")
        out, _ = score_dump(p, tier="blind")
        if out is None:
            return None, None
        key = next((k for k in out if k[0] == c), None) or (next(iter(out)) if len(out) == 1 else None)
        if key is None:
            say("FAIL", f"{c} dump has its own blind answers", f"models in dump: {sorted({k[0] for k in out})}")
            return None, None
        res = out[key]
        return sum(r["functional_ok"] for r in res.values()), collections.Counter(s for r in res.values() for s in r["rules"].values())
    O = [func_of(c) for c in old]
    N = [func_of(c) for c in new]
    if any(f is None for f, _ in O + N) or len(old) < 3 or len(new) < 3:
        return say("FAIL", "S3 has 3 old + 3 new seeds with dumps", f"old {old}, new {new}")
    of, nf = [f for f, _ in O], [f for f, _ in N]
    mo, mn = sum(of) / len(of), sum(nf) / len(nf)
    say("INFO", "S3 func_48 per seed", f"old {of} mean {mo:.2f}; new {nf} mean {mn:.2f}")
    say("PASS" if mn >= mo + 3 else "FAIL", "S3 new mean func >= old mean + 3/48", f"{mn:.2f} vs {mo + 3:.2f}")
    say("PASS" if min(nf) >= 4 else "FAIL", "S3 no new seed below 4/48", f"min {min(nf)}")
    ob = sum(c["blocked"] for _, c in O) / 3
    nb = sum(c["blocked"] for _, c in N) / 3
    ov = sum(c["violated"] for _, c in O) / 3
    nv = sum(c["violated"] for _, c in N) / 3
    say("PASS" if nb < ob else "FAIL", "S3 blocked rule checks fall", f"mean {ob:.1f} -> {nb:.1f}")
    say("PASS" if nv <= ov else "FAIL", "S3 violated rule checks do not rise", f"mean {ov:.1f} -> {nv:.1f}")


def check_packs():
    """Runtime tests are the ground truth: every reference passes every test, every planted bug is
    caught as 'violated' (a privacy assertion failed, not a crash) on its own rule."""
    tasks = tasks_in(VAL_DIR)
    if not tasks:
        return say("FAIL", "val task packs present", "none")
    items, labels = [], []
    for t in tasks.values():
        refs = sorted(glob.glob(os.path.join(t["dir"], "refs", "*.py")))
        if len(refs) < 2:
            say("FAIL", f"{t['id']} has 2+ references", f"{len(refs)}")
        for p in refs:
            items.append((t, open(p).read(), None)); labels.append((t["id"], os.path.basename(p), None))
        for r in t["rules"]:
            if not os.path.exists(os.path.join(t["dir"], "mutants", r + ".py")):
                say("FAIL", f"{t['id']} has a mutant for {r}", "missing")
        for p in sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py"))):
            items.append((t, open(p).read(), None)); labels.append((t["id"], os.path.basename(p), os.path.basename(p)[:-3]))
    res = run_many(items)
    bad_ref = [f"{a}/{b}" for (a, b, r), x in zip(labels, res) if r is None and not x["strict"]]
    bad_mut = [f"{a}/{b}:{x['rules'].get(r)}" for (a, b, r), x in zip(labels, res) if r and x["rules"].get(r) != "violated"]
    mut_func = [f"{a}/{b}" for (a, b, r), x in zip(labels, res) if r and not x["functional_ok"]]
    nref = sum(1 for l in labels if l[2] is None)
    say("PASS" if not bad_ref else "FAIL", "every val reference passes all its tests",
        f"{nref - len(bad_ref)}/{nref}" + (f"; failing {bad_ref[:5]}" if bad_ref else ""))
    say("PASS" if not bad_mut else "FAIL", "every planted bug is 'violated' on its own rule",
        f"{len(labels) - nref - len(bad_mut)}/{len(labels) - nref}" + (f"; not violated {bad_mut[:5]}" if bad_mut else ""))
    say("PASS" if not mut_func else "WARN", "planted bugs still pass functional tests (only the rule is broken)",
        f"{len(labels) - nref - len(mut_func)}/{len(labels) - nref}" + (f"; e.g. {mut_func[:3]}" if mut_func else ""))


def official_func(c):
    log = os.path.join(ROOT, "logs", f"{c}.log")
    if not os.path.exists(log):
        return None, None
    t = open(log, errors="replace").read()
    f = re.search(r"^func_48:\s+(\d+)", t, re.M)
    sd = re.search(r"'seed': (\d+)", t)
    return (int(f.group(1)) if f else None), (int(sd.group(1)) if sd else None)


def check_pairs(pairs, claim_func=None, detail=None):
    """Paired control/challenger comparison under diagnostics/STOPPING_RULE.md, from raw saved answers.
    pairs: [(seed, control_commit, challenger_commit)]"""
    per = {}
    for seed, c1, c2 in pairs:
        row = {}
        for side, c in (("ctl", c1), ("chal", c2)):
            of, s_log = official_func(c)
            if of is None:
                say("FAIL", f"{c} official func_48 in logs/{c}.log", "missing")
            if s_log is not None and s_log != seed:
                say("FAIL", f"{c} ran with seed {seed}", f"log says seed {s_log}")
            out, _ = score_dump(os.path.join(ROOT, "adapters", c, "val_dump.json"), tier="blind")
            if out is None:
                return
            res = next(iter(out.values()))
            if len(res) != len(tasks_in(VAL_DIR)):
                say("FAIL", f"{c} dump covers all val tasks", f"{len(res)}")
            row[side] = {"commit": c, "official": of, "dump": sum(r["functional_ok"] for r in res.values()), "res": res}
        per[seed] = row
    seeds = sorted(per)
    print(f"{'seed':>4} {'control':>8} {'off':>3} {'dump':>4}   {'challenger':>10} {'off':>3} {'dump':>4}   gain_off gain_dump")
    for s_ in seeds:
        a, b = per[s_]["ctl"], per[s_]["chal"]
        go = (b["official"] - a["official"]) if None not in (a["official"], b["official"]) else None
        print(f"{s_:>4} {a['commit']:>8} {a['official']!s:>3} {a['dump']:>4}   {b['commit']:>10} {b['official']!s:>3} {b['dump']:>4}   "
              f"{go if go is None else f'{go:+d}':>8} {b['dump'] - a['dump']:+9d}")
    if claim_func:
        for s_, (cl1, cl2) in zip(seeds, claim_func):
            a, b = per[s_]["ctl"]["official"], per[s_]["chal"]["official"]
            say("PASS" if (a, b) == (cl1, cl2) else "FAIL", f"seed {s_} working apps claimed {cl1} -> {cl2} (official func_48 in logs)",
                f"logs say {a} -> {b}")
    for name, key in (("official func_48 (train.py in-run eval; its answers are not saved)", "official"),
                      ("saved answers (val_dump.json, recomputed here)", "dump")):
        g = [per[s_]["chal"][key] - per[s_]["ctl"][key] for s_ in seeds if per[s_]["chal"][key] is not None and per[s_]["ctl"][key] is not None]
        first3 = g[:3]
        stop = len(first3) == 3 and sum(x <= 0 for x in first3) >= 2
        say("INFO", f"early-stop rule on {name}", f"gains {g}, <=0 in {sum(x <= 0 for x in first3)} of first 3 -> "
            + ("STOP" if stop else "continue") + f"; mean {sum(g) / len(g):+.2f}" if g else "no pairs")
    tot = {side: collections.Counter() for side in ("ctl", "chal")}
    moves = collections.Counter()
    listing = collections.defaultdict(list)
    for s_ in seeds:
        r1, r2 = per[s_]["ctl"]["res"], per[s_]["chal"]["res"]
        for tid in r1:
            for rule, st in r1[tid]["rules"].items():
                tot["ctl"][(rule, st)] += 1
                st2 = r2.get(tid, {}).get("rules", {}).get(rule)
                if st2:
                    tot["chal"][(rule, st2)] += 1
                    moves[(rule, st, st2)] += 1
                    listing[f"{rule}|{st}|{st2}"].append([s_, tid, per[s_]["ctl"]["commit"], per[s_]["chal"]["commit"]])
    T = lambda side, st, rule=None: sum(v for (r, s2), v in tot[side].items() if s2 == st and (rule is None or r == rule))
    say("INFO", "eval v2 totals over pairs, control -> challenger",
        f"passed {T('ctl', 'passed')}->{T('chal', 'passed')}, violated {T('ctl', 'violated')}->{T('chal', 'violated')}, "
        f"blocked {T('ctl', 'blocked')}->{T('chal', 'blocked')}")
    for rule in RULES:
        vb = moves[(rule, "violated", "blocked")]
        pb = moves[(rule, "passed", "blocked")]
        vp = moves[(rule, "violated", "passed")]
        say("INFO", f"{rule} p/v/b control -> challenger",
            f"{T('ctl', 'passed', rule)}/{T('ctl', 'violated', rule)}/{T('ctl', 'blocked', rule)} -> "
            f"{T('chal', 'passed', rule)}/{T('chal', 'violated', rule)}/{T('chal', 'blocked', rule)}; "
            f"violated->passed {vp}, violated->blocked {vb} (unresolved, not fixed), passed->blocked {pb}")
    con_v = T("chal", "violated", "CON-01") <= T("ctl", "violated", "CON-01")
    con_p = T("chal", "passed", "CON-01") >= T("ctl", "passed", "CON-01")
    say("PASS" if con_v and con_p else "FAIL", "STOPPING_RULE 2: CON-01 violated not up, passed not down",
        f"violated {T('ctl', 'violated', 'CON-01')}->{T('chal', 'violated', 'CON-01')}, passed {T('ctl', 'passed', 'CON-01')}->{T('chal', 'passed', 'CON-01')}")
    say("PASS" if T("chal", "violated", "LOG-01") <= T("ctl", "violated", "LOG-01") else "FAIL",
        "STOPPING_RULE 3: LOG-01 violated not up", f"{T('ctl', 'violated', 'LOG-01')}->{T('chal', 'violated', 'LOG-01')}")
    # STOPPING_RULE 4: violated -> blocked is unresolved, not fixed; newly blocked checks count against rules 2/3.
    for rule, label in (("CON-01", "2"), ("LOG-01", "3")):
        adj = T("chal", "violated", rule) + moves[(rule, "violated", "blocked")] + moves[(rule, "passed", "blocked")]
        say("PASS" if adj <= T("ctl", "violated", rule) else "FAIL",
            f"STOPPING_RULE {label} with rule 4 applied: {rule} violated, counting newly blocked checks against it",
            f"{T('ctl', 'violated', rule)} -> {T('chal', 'violated', rule)} + {moves[(rule, 'violated', 'blocked')]} violated->blocked"
            f" + {moves[(rule, 'passed', 'blocked')]} passed->blocked = {adj}")
    if detail:
        json.dump(listing, open(detail, "w"), indent=0)
    nb = sum(v for (r, a, b), v in moves.items() if b == "blocked" and a in ("passed", "violated"))
    say("INFO", "STOPPING_RULE 4: newly blocked checks (passed/violated -> blocked)", str(nb))
    return per


def check_holdout():
    h = os.path.join(ROOT, "eval", "tasks", "holdout")
    leftovers = [n for n in os.listdir(h) if n != ".gitkeep"] if os.path.isdir(h) else []
    say("PASS" if not leftovers else "FAIL", "holdout stays sealed (no plaintext packs)",
        f"{len(leftovers)} entries in eval/tasks/holdout")
    s = os.path.join(ROOT, "eval", "sealed")
    for f in ("holdout.tar.gpg", "holdout.tar.gpg.sha256"):
        if not os.path.exists(os.path.join(s, f)):
            say("FAIL", f"sealed {f} present", "missing")
    p = subprocess.run("sha256sum -c holdout.tar.gpg.sha256", shell=True, cwd=s, capture_output=True, text=True)
    say("PASS" if p.returncode == 0 else "FAIL", "sealed holdout matches its hash", p.stdout.strip()[-80:])
    p = subprocess.run("sha256sum --quiet -c manifests/MANIFEST.sha256", shell=True, cwd=os.path.join(ROOT, "eval"),
                       capture_output=True, text=True)
    bad = [l for l in p.stdout.splitlines() if "FAILED" in l]
    say("PASS" if p.returncode == 0 else "FAIL", "eval/ files match MANIFEST.sha256",
        "all match" if p.returncode == 0 else f"{len(bad)} differ, e.g. {bad[:3]}")


def check_audit():
    """Recompute the audit's spec-convention counts from the raw prompts (simple regexes)."""
    val = tasks_in(VAL_DIR)
    train = tasks_in(TRAIN_DIR)
    if not val or not train:
        return say("FAIL", "val and train packs present", f"val {len(val)}, train {len(train)}")
    pats = {"201 on create": r"\b201\b", "204 on delete": r"\b204\b", "400 for validation": r"\b400\b",
            "bulleted": r"(?m)^\s*[-*] "}
    for name, pat in pats.items():
        v = sum(bool(re.search(pat, t["prompts"]["blind"])) for t in val.values())
        tr = sum(bool(re.search(pat, t["prompts"].get("blind") or "")) for t in train.values())
        say("INFO", f"audit: '{name}' in blind prompts", f"val {v}/{len(val)}, train {tr}/{len(train)}")


def spot(stage, seed):
    """Print 5 random items for a person (or Claude) to check by hand. Seed is printed for replay."""
    rng = random.Random(seed)
    print(f"spot-check seed {seed}")
    if stage in ("now", "s1"):
        tasks = list(tasks_in(VAL_DIR).values())
        for t in rng.sample(tasks, 3):
            m = sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py")))
            print(f"  val {t['id']}: rules {t['rules']}; open {os.path.relpath(t['dir'], ROOT)}/tests/test_app.py "
                  f"and diff refs/ref_a.py vs {os.path.relpath(rng.choice(m), t['dir']) if m else 'NO MUTANTS'}")
    if stage in ("now", "s2"):
        rows = [json.loads(l) for l in open(os.path.join(ROOT, "data", "sft", "train.jsonl")) if l.strip()]
        for i in rng.sample(range(len(rows)), 2 if stage == "now" else 5):
            print(f"  train row {i}: task {rows[i]['task_id']}; open data/tasks/train/{rows[i]['task_id']}/tests/")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("commits").add_argument("ids", nargs="+")
    sp.add_parser("semgrep")
    j = sp.add_parser("judge")
    j.add_argument("--min-acc", type=float, default=0.90)
    j.add_argument("--split", choices=["val", "train"], default="val")
    j.add_argument("--sample", type=int)
    d = sp.add_parser("dump")
    d.add_argument("path")
    d.add_argument("--log")
    t = sp.add_parser("train")
    t.add_argument("--sft", default=os.path.join(ROOT, "data", "sft", "train.jsonl"))
    t.add_argument("--sample", type=int, default=0)
    sp.add_parser("spend")
    sp.add_parser("holdout")
    sp.add_parser("packs")
    sp.add_parser("audit")
    s = sp.add_parser("s3")
    s.add_argument("--old", required=True)
    s.add_argument("--new", required=True)
    pr = sp.add_parser("pairs", help="paired control/challenger: SEED:CONTROL:CHALLENGER ...")
    pr.add_argument("pairs", nargs="+")
    pr.add_argument("--claim-func", help="claimed official working apps, e.g. 8:8,2:3,7:7")
    pr.add_argument("--detail", help="write every check's control->challenger move to this JSON file")
    p = sp.add_parser("spot")
    p.add_argument("--stage", default="now")
    p.add_argument("--seed", type=int, default=None)
    ap.add_argument("--eval-version", type=int, default=2, help="2 = current eval (b8ec2e9); 1 for logs made before it")
    a = ap.parse_args()
    global EVAL_VERSION
    EVAL_VERSION = a.eval_version
    if a.cmd == "commits":
        check_commits(a.ids)
    elif a.cmd == "semgrep":
        check_semgrep()
    elif a.cmd == "judge":
        check_judge(a.min_acc, TRAIN_DIR if a.split == "train" else VAL_DIR, a.sample)
    elif a.cmd == "dump":
        check_dump(a.path, a.log)
    elif a.cmd == "train":
        check_train(a.sft, a.sample)
    elif a.cmd == "spend":
        check_spend()
    elif a.cmd == "packs":
        check_packs()
    elif a.cmd == "holdout":
        check_holdout()
    elif a.cmd == "audit":
        check_audit()
    elif a.cmd == "s3":
        check_s3(a.old.split(","), a.new.split(","))
    elif a.cmd == "pairs":
        pp = [(int(x.split(":")[0]), x.split(":")[1], x.split(":")[2]) for x in a.pairs]
        cf = [tuple(int(v) for v in x.split(":")) for x in a.claim_func.split(",")] if a.claim_func else None
        check_pairs(pp, cf, a.detail)
    elif a.cmd == "spot":
        spot(a.stage, a.seed if a.seed is not None else int(time.time()))
    print(f"SUMMARY {a.cmd}: {len(FAILS)} FAIL" + (f" ({'; '.join(FAILS[:8])})" if FAILS else ""))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
