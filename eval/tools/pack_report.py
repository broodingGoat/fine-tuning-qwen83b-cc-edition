#!/usr/bin/env python3
"""Per-rule report for eval task packs, using prepare.py's own sandboxed scorer.

For each task it runs every reference solution and every planted bug (mutant),
plus any extra candidate files you pass, and prints one row each:
functional pass, then pass/fail per rule. What to expect:

  refs     every column passes
  mutants  functional passes, the mutant's own rule FAILS (other rules may fail too)

Usage (from the project folder):
  uv run eval/tools/pack_report.py eval/tasks/val
  uv run eval/tools/pack_report.py eval/tasks/val --extra some_dir   # also score some_dir/<task_id>/*.py
"""
import argparse
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import prepare  # noqa: E402  (the harness scorer; read-only use)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("split_dir")
    ap.add_argument("--extra", help="dir with <task_id>/*.py candidate files to score too")
    a = ap.parse_args()
    tasks = [prepare.read_task(d) for d in prepare.list_task_dirs(a.split_dir)]
    items, labels = [], []
    for t in tasks:
        files = [("ref", p) for p in sorted(glob.glob(os.path.join(t["dir"], "refs", "*.py")))]
        files += [("mutant", os.path.join(t["dir"], "mutants", f"{r}.py")) for r in t["rules"]]
        if a.extra:
            files += [("extra", p) for p in sorted(glob.glob(os.path.join(a.extra, t["id"], "*.py")))]
        for kind, p in files:
            with open(p) as f:
                items.append((t, "```python\n" + f.read() + "```", "stop"))
            labels.append((t, kind, os.path.basename(p)))
    results = prepare.verify_batch(items)
    bad, current = 0, None
    for (t, kind, name), res in zip(labels, results):
        if t["id"] != current:
            current = t["id"]
            print(f"\n{t['id']}  ({t.get('domain', '?')})")
            print(f"  {'file':<22}{'functional':<12}" + "".join(f"{r:<9}" for r in t["rules"]) + "score")
        cells = "".join(f"{'pass' if res['rules'][r] else 'FAIL':<9}" for r in t["rules"])
        func = "pass" if res["functional_ok"] else "FAIL"
        note = f"  ({res['error']})" if res.get("error") else ""
        print(f"  {kind + ' ' + name:<22}{func:<12}{cells}{res['score']:.2f}{note}")
        if kind == "ref" and not res["strict_pass"]:
            bad += 1
        if kind == "mutant":
            rule = name[:-3]
            if res["rules"].get(rule, True) or not res["functional_ok"]:
                bad += 1
    print(f"\n{'OK' if not bad else f'{bad} PROBLEM(S)'}: refs must pass everything; "
          "each mutant must keep functional passing and fail its own rule.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
