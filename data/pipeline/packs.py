"""Write and check training task packs in the exact format prepare.py reads.

    data/tasks/train/<task_id>/
      task.yaml            id, split=train, prompts{blind[, guidance, guidance_examples]}, rules, expected_tests
      tests/test_app.py    `from app import app`; each test @pytest.mark.functional or @pytest.mark.rule("ID")
      refs/ref_*.py        2+ independent passing solutions
      mutants/<RULE>.py    one planted bug per rule

Usage:
  python -m pipeline packs check [--mutation]     # static checks (+ refs pass / mutants caught)
  python -m pipeline packs drop REPORT.json       # remove tasks + SFT rows a leak report flagged
"""
from __future__ import annotations

import argparse
import ast
import json
import shutil
import sys
from pathlib import Path

import yaml

from . import harness


def count_marked_tests(test_src: str) -> tuple[int, list[str]]:
    """Number of test functions, plus names of tests missing a functional/rule mark."""
    tree = ast.parse(test_src)
    n, unmarked = 0, []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            n += 1
            marks = [ast.unparse(d) for d in node.decorator_list]
            if not any(m.startswith(("pytest.mark.functional", "pytest.mark.rule(")) for m in marks):
                unmarked.append(node.name)
    return n, unmarked


def spec_problems(spec: dict) -> list[str]:
    """Checks that do not need running anything."""
    p = []
    m = harness.BANNED_BLIND_WORDS.search(spec["prompts"]["blind"])
    if m:
        p.append(f"blind prompt mentions '{m.group(0)}'")
    if "from app import app" not in spec["tests"]:
        p.append("tests must do `from app import app`")
    _, unmarked = count_marked_tests(spec["tests"])
    if unmarked:
        p.append(f"unmarked tests: {unmarked}")
    if len(spec["refs"]) < 2:
        p.append("needs at least 2 refs")
    missing = [r for r in spec["rules"] if r not in spec.get("mutants", {})]
    if missing:
        p.append(f"no mutant for rules {missing}")
    if not spec["rules"]:
        p.append("needs at least one rule (scoring divides by rule count)")
    from .domains import excluded_hits, load_exclusions
    ex = load_exclusions()
    text = " ".join([spec.get("domain") or "", *[v for v in spec["prompts"].values() if v], spec["tests"]])
    hits = excluded_hits(text, ex)
    if hits:
        p.append(f"touches an excluded (eval-holdout) domain: {hits}")
    return p


def write_pack(spec: dict, root: Path | None = None, overwrite: bool = False) -> Path:
    """spec: {id, prompts{blind,...}, rules[], tests: str, refs: [str], mutants: {rule: str}}"""
    probs = spec_problems(spec)
    if probs:
        raise ValueError(f"{spec['id']}: {probs}")
    d = (root or harness.TRAIN_DIR) / spec["id"]
    if d.exists():
        if not overwrite:
            raise FileExistsError(d)
        shutil.rmtree(d)
    (d / "tests").mkdir(parents=True)
    (d / "refs").mkdir()
    (d / "mutants").mkdir()
    n, _ = count_marked_tests(spec["tests"])
    meta = {"id": spec["id"], "split": "train",
            "prompts": {k: v for k, v in spec["prompts"].items() if v},
            "rules": list(spec["rules"]), "expected_tests": n}
    if spec.get("domain"):
        meta["domain"] = spec["domain"]
    (d / "task.yaml").write_text(yaml.safe_dump(meta, sort_keys=False, allow_unicode=True))
    (d / "tests" / "test_app.py").write_text(spec["tests"])
    stub = harness.SHARED / "integrations.py"   # every eval pack ships it as tests/integrations.py
    if stub.exists():
        shutil.copyfile(stub, d / "tests" / "integrations.py")
    for i, ref in enumerate(spec["refs"]):
        (d / "refs" / f"ref_{chr(97 + i)}.py").write_text(ref)
    for rule, src in spec["mutants"].items():
        (d / "mutants" / f"{rule}.py").write_text(src)
    return d


def check(root: Path | None = None, locked_rules: set[str] | None = None, mutation: bool = False) -> dict:
    root = root or harness.TRAIN_DIR
    dirs = sorted(p for p in root.iterdir() if (p / "task.yaml").exists()) if root.exists() else []
    tasks, problems = [], {}
    for d in dirs:
        t = harness.read_task(str(d))
        p = harness.task_problems(t, locked_rules)
        if t.get("split") != "train":
            p.append("split must be train")
        if p:
            problems[t.get("id", d.name)] = p
        else:
            tasks.append(t)
    if mutation and tasks:
        for tid, p in harness.check_task_packs(tasks).items():
            if p:
                problems[tid] = p
    return {"packs": len(dirs), "ok": len(dirs) - len(problems), "problems": problems}


def drop_flagged(report: dict, root: Path | None = None, sft_path: Path | None = None) -> dict:
    root = root or harness.TRAIN_DIR
    sft_path = sft_path or harness.SFT_PATH
    ids = set(report.get("flagged_task_ids", []))
    removed = [i for i in sorted(ids) if (root / i).is_dir()]
    for i in removed:
        shutil.rmtree(root / i)
    rows_removed = 0
    if sft_path.exists():
        keep = []
        for l in sft_path.read_text().splitlines():
            if l.strip() and json.loads(l).get("task_id") in ids:
                rows_removed += 1
            elif l.strip():
                keep.append(l + "\n")
        sft_path.write_text("".join(keep))
    return {"tasks_removed": len(removed), "sft_rows_removed": rows_removed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "drop"])
    ap.add_argument("report", nargs="?", type=Path)
    ap.add_argument("--root", type=Path)
    ap.add_argument("--mutation", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "drop":
        print(json.dumps(drop_flagged(json.loads(a.report.read_text()), a.root), indent=2))
        return 0
    from .tiers import locked_rule_ids
    rep = check(a.root, locked_rule_ids(), a.mutation)
    print(json.dumps(rep, indent=2))
    return 1 if rep["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
