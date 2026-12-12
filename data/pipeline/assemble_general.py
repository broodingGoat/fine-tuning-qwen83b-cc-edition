"""Add batch-4 general-code rows to data/sft/real_code.jsonl (the stream train.py mixes in at REAL_SFT_WEIGHT).

  ../.venv/bin/python -m pipeline.assemble_general [--max-per-task 2]

Keeps every existing non-generated row as is, then appends test-verified rows from
data/work/*/general_rows.jsonl (ids start with "gen:"), at most --max-per-task per task, deduped by answer.
Re-running replaces the earlier generated rows, so the result is the same each time.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent
REAL = DATA / "sft" / "real_code.jsonl"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-task", type=int, default=2)
    a = ap.parse_args(argv)
    keep = [l for l in REAL.read_text().splitlines() if l.strip() and not json.loads(l)["id"].startswith("gen:")]
    per, seen, gen = collections.Counter(), set(), []
    for f in sorted(DATA.glob("work/*/general_rows.jsonl")):
        for l in f.read_text().splitlines():
            if not l.strip():
                continue
            r = json.loads(l)
            task = r["id"].split(":")[1]
            key = hashlib.sha256(r["messages"][1]["content"].encode()).hexdigest()
            if key in seen or per[task] >= a.max_per_task:
                continue
            seen.add(key); per[task] += 1
            gen.append(json.dumps({k: v for k, v in r.items() if k != "model"}, ensure_ascii=False))
    REAL.write_text("\n".join(keep + gen) + "\n")
    print(json.dumps({"real_rows_kept": len(keep), "general_rows": len(gen), "general_tasks": len(per),
                      "sha256": hashlib.sha256(REAL.read_bytes()).hexdigest()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
