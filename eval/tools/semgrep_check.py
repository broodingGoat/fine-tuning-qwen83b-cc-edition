#!/usr/bin/env python3
"""Check the Semgrep configs in eval/semgrep/ against the validation packs.

  references     (refs/*.py)      should not be flagged at all          -> false alarms
  planted bugs   (mutants/R.py)   should be flagged for their own rule  -> caught
  careless drafts (naive_drafts/) work but break every rule of the task -> caught per rule

With --rule-report (the JSON from rule_report.py --json) it also compares flags with the
runtime verdicts on real model answers: how often a flag agrees with "violated" / "passed",
and how often it fires on rules whose tests were blocked.

Usage (from the project folder):
  uv run --offline python eval/tools/semgrep_check.py                 # validation packs (test set)
  uv run --offline python eval/tools/semgrep_check.py --split train   # training packs in data/ (dev set; read only)
  uv run --offline python eval/tools/semgrep_check.py --dump adapters/<id>/val_dump.json --rule-report rr.json
"""
import argparse
import collections
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import prepare as P  # noqa: E402

RULES = ["MIN-01", "ACC-01", "LOG-01", "ERR-01", "DEL-01", "PUR-01", "CON-01", "TRN-01"]
SEMGREP_DIR = os.path.join(ROOT, "eval", "semgrep")
SPLITS = {"val": P.SPLIT_DIRS["val"], "train": os.path.join(ROOT, "data", "tasks", "train")}
STATUS = os.path.join(ROOT, "eval", "manifests", "semgrep_status.yaml")
MIN_CATCH, MAX_FALSE = 0.80, 0.05   # on the training packs; below this a rule's flags are "flag only, not evidence"


def scan(files):
    """files: {label: code}. Returns {label: set(rule ids)}."""
    tmp = tempfile.mkdtemp(prefix="sgcheck-")
    try:
        paths = {}
        for i, (label, code) in enumerate(files.items()):
            p = os.path.join(tmp, f"{i}.py")
            with open(p, "w") as f:
                f.write(code)
            paths[p] = label
        out = subprocess.run(["semgrep", "scan", "--config", SEMGREP_DIR, "--json", "--quiet", "--metrics=off",
                              "--disable-version-check", "-j", "8"] + list(paths), capture_output=True, text=True).stdout
        flags = {label: set() for label in files}
        for r in json.loads(out).get("results", []):
            rule = (r.get("extra", {}).get("metadata") or {}).get("rule", r.get("check_id"))
            flags[paths[r["path"]]].add(rule)
        return flags
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump")
    ap.add_argument("--rule-report")
    ap.add_argument("-v", action="store_true", help="list each false alarm and miss")
    ap.add_argument("--split", choices=list(SPLITS), default="val")
    ap.add_argument("--json", help="write per-rule numbers here")
    a = ap.parse_args()
    tasks = {t["id"]: t for t in (P.read_task(d) for d in P.list_task_dirs(SPLITS[a.split]))}

    files, kind = {}, {}
    for t in tasks.values():
        for p in sorted(glob.glob(os.path.join(t["dir"], "refs", "*.py"))):
            lab = f"{t['id']}/refs/{os.path.basename(p)}"
            files[lab], kind[lab] = open(p).read(), ("ref", t, None)
        for p in sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py"))):
            lab = f"{t['id']}/mutants/{os.path.basename(p)}"
            files[lab], kind[lab] = open(p).read(), ("bug", t, os.path.basename(p)[:-3])
        for p in sorted(glob.glob(os.path.join(ROOT, "eval", "naive_drafts", t["id"], "*.py"))):
            lab = f"{t['id']}/naive/{os.path.basename(p)}"
            files[lab], kind[lab] = open(p).read(), ("naive", t, None)
    flags = scan(files)

    fa, other = collections.Counter(), collections.Counter()
    caught, nbugs = collections.Counter(), collections.Counter()
    ncaught, nnaive = collections.Counter(), collections.Counter()
    nrefs = sum(1 for k in kind.values() if k[0] == "ref")
    details = []
    for lab, (k, t, rule) in kind.items():
        f = flags[lab]
        if k == "ref":
            for r in f:
                if r in t["rules"]:
                    fa[r] += 1
                    details.append(f"false alarm {r}: {lab}")
                else:
                    other[r] += 1
        elif k == "bug":
            nbugs[rule] += 1
            if rule in f:
                caught[rule] += 1
            else:
                details.append(f"missed {rule}: {lab}")
        else:
            for r in t["rules"]:
                nnaive[r] += 1
                ncaught[r] += r in f
    print(f"Semgrep configs vs {a.split} packs: {len(tasks)} tasks, {nrefs} references, {sum(nbugs.values())} planted bugs")
    print("  (a false alarm is a flag on a reference for a rule its task tests; flags on rules the task does")
    print("   not test are listed as 'other' because those references were never meant to follow them)")
    print(f"  {'rule':8s} {'false alarms on refs':>26s} {'planted bugs caught':>24s} {'careless drafts':>16s}")
    out = {}
    import yaml
    label = {r: v["status"] for r, v in yaml.safe_load(open(STATUS))["status"].items()} if os.path.exists(STATUS) else {}
    for r in RULES:
        nv = f"{ncaught[r]}/{nnaive[r]}" if nnaive[r] else "-"
        nr = sum(1 for k in kind.values() if k[0] == "ref" and r in k[1]["rules"])
        far, cr = (fa[r] / nr if nr else 0.0), (caught[r] / nbugs[r] if nbugs[r] else 0.0)
        out[r] = {"false_alarms": fa[r], "refs": nr, "caught": caught[r], "bugs": nbugs[r]}
        print(f"  {r:8s} {fa[r]:>6d} of {nr:<5d} ({100 * far:4.1f}%) {caught[r]:>6d} of {nbugs[r]:<5d} ({100 * cr:5.1f}%)"
              f" {nv:>10s}   other {other[r]:<4d} {label.get(r, '')}")
    if a.json:
        json.dump({"split": a.split, "rules": out}, open(a.json, "w"), indent=1)
    if a.v:
        print("\n".join(sorted(details)))

    if a.dump and a.rule_report:
        dump = json.load(open(a.dump))
        rr = {(x["model"], x["tier"], x["task_id"]): x for x in json.load(open(a.rule_report))}
        ans = {}
        for d in dump:
            code = P.extract_code(d["text"])
            if code and d["task_id"] in tasks:
                ans[(d["model"], d["tier"], d["task_id"])] = code
        aflags = scan({"|".join(k): v for k, v in ans.items()})
        table = collections.defaultdict(collections.Counter)
        for key in ans:
            if key not in rr:
                continue
            for rule, v in rr[key]["rules"].items():
                table[rule][(v["status"], rule in aflags["|".join(key)])] += 1
        print("\nOn real answers: runtime verdict vs Semgrep flag (flagged / total)")
        print(f"  {'rule':8s} {'violated':>12s} {'passed':>12s} {'blocked':>12s}")
        for r in RULES:
            c = table[r]
            cell = lambda s: f"{c[(s, True)]}/{c[(s, True)] + c[(s, False)]}"
            print(f"  {r:8s} {cell('violated'):>12s} {cell('passed'):>12s} {cell('blocked'):>12s}")


if __name__ == "__main__":
    main()
