"""Batch 5 (spec-following CRUD, deletion, purpose): gather work/b5-*/pool.jsonl, dedupe, and write
data/sft/batch5.jsonl plus a manifest. data/sft/train.jsonl is NOT touched; the training side decides
whether and how to mix these rows in.

  ../.venv/bin/python -m pipeline.assemble_b5 [--max-per-task 6]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
from pathlib import Path

import yaml

from . import harness, sft
from .dedupe import dedupe

WORK = Path(__file__).resolve().parent.parent / "work"
OUT = Path(__file__).resolve().parent.parent / "sft" / "batch5.jsonl"


def kind_of(task_rules: list[str], tag: str) -> str:
    return {"sf": "specfollow", "del": "deletion", "pur": "purpose"}.get(tag.split("-")[1], tag.split("-")[-1])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-task", type=int, default=6)
    a = ap.parse_args(argv)
    pool, kinds = [], {}
    for f in sorted(WORK.glob("b5-*/pool.jsonl")):
        for l in f.read_text().splitlines():
            if l.strip():
                r = json.loads(l)
                pool.append(r)
                kinds[r["task_id"]] = kind_of([], f.parent.name)
    live = {p.name: yaml.safe_load((p / "task.yaml").read_text())
            for p in harness.TRAIN_DIR.iterdir() if (p / "task.yaml").exists()}
    pool = [r for r in pool if r["task_id"] in live]
    kept, rep = dedupe(pool, max_per_task=a.max_per_task)
    rows = sft.pool_to_sft_rows(kept)
    sft.write_sft(rows, OUT)
    per_task = collections.Counter(r["task_id"] for r in kept)
    manifest = {
        "rows": len(rows), "sha256": hashlib.sha256(OUT.read_bytes()).hexdigest(),
        "tasks_with_rows": len(per_task),
        "rows_by_kind": dict(collections.Counter(kinds[r["task_id"]] for r in kept)),
        "by_tier": dict(collections.Counter(r["tier"] for r in kept)),
        "by_model": dict(collections.Counter(r.get("model") for r in kept)),
        "tasks_per_rule": dict(sorted(collections.Counter(x for t in per_task for x in live[t]["rules"]).items())),
        "consent_tasks_with_rows": sum(1 for t in per_task if "CON-01" in live[t]["rules"]),
        "task_ids": sorted(per_task),
        "dedupe": rep,
    }
    OUT.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps({k: v for k, v in manifest.items() if k != "task_ids"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
