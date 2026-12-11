"""Extra solutions for existing train packs (more verified answers per task, no new tasks).

  ../.venv/bin/python -m pipeline.topup --tag topup1 --k 1 --tiers blind,guidance [--only-sources pilot2,batch1]

Asks each solver K more times per tier for every pack in data/tasks/train/ whose id is NOT
a repo-seeded task (those already get 3 per tier), scores with the harness verifier, and
appends strict passes to data/work/<tag>/pool.jsonl with the model that wrote them.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import harness, provider, sft
from .budget import BudgetExceeded

WORK = Path(__file__).resolve().parent.parent / "work"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="topup1")
    ap.add_argument("--k", type=int, default=1)
    ap.add_argument("--model", default=provider.OPENAI)
    ap.add_argument("--tiers", default="blind,guidance")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--max-usd", type=float, default=6.0)
    ap.add_argument("--only-tasks", help="file with one task id per line (limits the run to those packs)")
    a = ap.parse_args(argv)
    dirs = sorted(d for d in harness.TRAIN_DIR.iterdir()
                  if (d / "task.yaml").exists() and not d.name.startswith("repo-"))
    if a.only_tasks:
        keep = Path(a.only_tasks).read_text().split()
        dirs = [harness.TRAIN_DIR / t for t in keep if (harness.TRAIN_DIR / t / "task.yaml").exists()]
    jobs = [(d, tier) for d in dirs for tier in a.tiers.split(",") for _ in range(a.k)]
    spent, cands, errors = [0.0], [], 0

    def one(job):
        d, tier = job
        if spent[0] >= a.max_usd:
            return None
        task = harness.read_task(str(d))
        r = provider.ask(a.model, harness.build_messages(task, tier)[0]["content"], "topup")
        spent[0] += r["usd"]
        return (str(d), tier, r["text"], r["finish"] or "stop", a.model)

    with ThreadPoolExecutor(a.threads) as ex:
        for res in ex.map(lambda j: _safe(one, j), jobs):
            if isinstance(res, tuple):
                cands.append(res)
            elif res is not None:
                errors += 1
    pool = sft.reject_sample([c[:4] for c in cands], models=[c[4] for c in cands]) if cands else []
    out = WORK / a.tag
    out.mkdir(parents=True, exist_ok=True)
    with (out / "pool.jsonl").open("a") as f:
        for row in pool:
            f.write(json.dumps(row) + "\n")
    print(json.dumps({"tasks": len(dirs), "asked": len(cands), "kept": len(pool), "errors": errors,
                      "usd": round(spent[0], 4)}, indent=1))
    return 0


def _safe(fn, job):
    try:
        return fn(job)
    except (provider.ProviderError, BudgetExceeded) as e:
        return str(e)


if __name__ == "__main__":
    sys.exit(main())
