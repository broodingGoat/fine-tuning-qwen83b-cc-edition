"""Review sample of cc-v2 training rows, copied verbatim from the files training will use.

  ../.venv/bin/python -m pipeline.review_sample --seed 12 --per 3 --out review/cc-v2-samples.md

Sources (one per category): data/work/<tag>/pool.jsonl for the privacy slices (rows that become
data/sft/train.jsonl) and data/work/<tag>/general_rows.jsonl for general code (rows appended to
data/sft/real_code.jsonl). Rows are drawn at random with a fixed seed, stratified by category,
and printed exactly as stored (no edits). Each sampled row is re-run against its task's tests now,
and the file shows the per-test outcome, plus the row's source file, line number and sha256.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from . import harness
from .general import GENERAL_DIR, _run

DATA = Path(__file__).resolve().parent.parent
CATEGORIES = {  # category -> glob of source files, relative to data/
    "consent lifecycle": "work/b4-[lL][pi]*/pool.jsonl",      # b4-lpilot, b4-life-*
    "legit logging": "work/b4-log*/pool.jsonl",
    "crash-proof interface": "work/b4-c*/pool.jsonl",
    "minimization": "work/b4-min*/pool.jsonl",
    "general code": "work/b4-g*/general_rows.jsonl",
}


def rows_of(pattern: str):
    for f in sorted(DATA.glob(pattern)):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if line.strip():
                yield f, i, line


def outcome(task_dir: Path, code: str):
    raw = _run(task_dir, [code])[0]
    if raw.get("error"):
        return f"ERROR: {raw['error']}", []
    marks, passed = raw.get("marks", {}), raw.get("passed", {})
    lines = [f"{'PASS' if passed.get(k) else 'FAIL'}  [{m}]  {k.split('::')[-1]}" for k, m in marks.items()]
    n_ok = sum(1 for k in marks if passed.get(k))
    return f"{n_ok}/{len(marks)} tests pass", lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=12)
    ap.add_argument("--per", type=int, default=3)
    ap.add_argument("--out", type=Path, default=DATA / "review" / "cc-v2-samples.md")
    ap.add_argument("--title", default="cc-v2 data review sample")
    a = ap.parse_args(argv)
    rng = random.Random(a.seed)
    out = [f"# {a.title}", "",
           f"Rows are copied verbatim from the generated files (nothing written or tidied by hand), drawn at random "
           f"with seed {a.seed}, {a.per} per category. Reproduce with:", "",
           "```bash", f"cd {DATA} && ../.venv/bin/python -m pipeline.review_sample --seed {a.seed} --per {a.per}", "```", "",
           "Each row's tests were re-run when this file was written. Test code is shown as stored in the task pack.", ""]
    totals = []
    for cat, pat in CATEGORIES.items():
        allrows = list(rows_of(pat))
        pick = rng.sample(allrows, min(a.per, len(allrows)))
        totals.append(f"{cat}: {len(allrows)} rows so far, {len(pick)} sampled")
        out += [f"## {cat} ({len(allrows)} rows available)", ""]
        if not pick:
            out += ["No rows yet.", ""]
        for f, ln, line in pick:
            row = json.loads(line)
            rel = f.relative_to(DATA)
            if "messages" in row:  # general code row
                prompt, answer = row["messages"][0]["content"], row["messages"][1]["content"]
                rid, task_dir, tier = row["id"], GENERAL_DIR / row["id"].split(":")[1], "blind"
                rules = []
            else:
                prompt = row["prompt"]
                rid, task_dir, tier = row["sample_id"], harness.TRAIN_DIR / row["task_id"], row["tier"]
                answer = "```python\n" + row["completion"].rstrip() + "\n```"
                rules = harness.read_task(str(task_dir))["rules"]
            code = harness.extract_code(answer)
            status, lines = outcome(task_dir, code)
            tests = (task_dir / "tests" / "test_app.py").read_text()
            out += [f"### `{rid}`", "",
                    f"- Source: `data/{rel}` line {ln}, line sha256 `{hashlib.sha256(line.encode()).hexdigest()[:16]}`",
                    f"- Task pack: `{task_dir.relative_to(DATA.parent)}`, prompt tier: {tier}, solver: {row.get('model')}",
                    f"- Rules checked: {', '.join(rules) or 'none (general code)'}",
                    f"- Re-run now: **{status}**", "",
                    "**Prompt (as the model sees it)**", "", "```text", prompt, "```", "",
                    "**Answer (training target)**", "", answer, "",
                    "<details><summary>Test results</summary>", "", "```text", *lines, "```", "</details>", "",
                    "<details><summary>Tests (tests/test_app.py)</summary>", "", "```python", tests.rstrip(), "```",
                    "</details>", ""]
    out[3:3] = ["Counts: " + "; ".join(totals) + ".", ""]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(out))
    print("wrote", a.out, "|", "; ".join(totals))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
