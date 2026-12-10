"""Gather every kept-solution pool, dedupe, and write data/sft/train.jsonl plus a manifest.

  ../.venv/bin/python -m pipeline.assemble [--max-per-task 6]

All tiers are kept as generated (blind and guidance); rows whose task pack is not on disk are dropped.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

import yaml

from . import harness, sft
from .dedupe import dedupe

WORK = Path(__file__).resolve().parent.parent / "work"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-task", type=int, default=6)
    a = ap.parse_args(argv)
    pool = []
    for f in sorted(WORK.glob("*/pool.jsonl")):
        if f.parent.name == "pilot":  # pilot 1 prompts hinted at the answers; never used
            continue
        pool += [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
    live = {p.name: yaml.safe_load((p / "task.yaml").read_text())
            for p in harness.TRAIN_DIR.iterdir() if (p / "task.yaml").exists()}
    pool = [r for r in pool if r["task_id"] in live]
    kept, rep = dedupe(pool, max_per_task=a.max_per_task)
    rows = sft.pool_to_sft_rows(kept)
    path = sft.write_sft(rows)
    per_task = collections.Counter(r["task_id"] for r in kept)
    rule_cov = collections.Counter(rule for t in per_task for rule in live[t]["rules"])
    manifest = {
        "rows": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "train_packs_on_disk": len(live), "tasks_with_rows": len(per_task),
        "repo_seeded_tasks_with_rows": sum(1 for t in per_task if t.startswith("repo-")),
        "rows_per_task": dict(collections.Counter(per_task.values())),
        "by_tier": dict(collections.Counter(r["tier"] for r in kept)),
        "by_model": dict(collections.Counter(r.get("model") for r in kept)),
        "tasks_per_rule": dict(sorted(rule_cov.items())),
        "dedupe": rep,
    }
    (path.parent / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
