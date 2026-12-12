"""Independent re-check of data/sft/train.jsonl: re-score every row against its task's tests.

  ../.venv/bin/python -m pipeline.verify_sft            # all rows
  ../.venv/bin/python -m pipeline.verify_sft --sample 100

Uses only the harness's own code (prepare.build_messages, prepare.verify_batch); nothing from the
generation run is trusted. For each row it checks that:
  - the task pack exists and the user message equals build_messages(task, tier) for some tier,
  - the answer is one python block that strict-passes the task's tests (functional + every rule),
  - the blind-tier prompt has no banned words.
Prints counts and lists any failing row ids.
"""
from __future__ import annotations

import argparse
import json
import random
import sys

from . import harness


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--path", default=None, help="SFT file to check (default data/sft/train.jsonl)")
    a = ap.parse_args(argv)
    from pathlib import Path
    rows = [json.loads(l) for l in (Path(a.path) if a.path else harness.SFT_PATH).read_text().splitlines() if l.strip()]
    if a.sample:
        rows = random.Random(0).sample(rows, min(a.sample, len(rows)))
    problems, items, owners = [], [], []
    for i, r in enumerate(rows):
        d = harness.TRAIN_DIR / r["task_id"]
        if not (d / "task.yaml").exists():
            problems.append((i, r["task_id"], "task pack missing"))
            continue
        task = harness.read_task(str(d))
        user = r["messages"][0]["content"]
        tiers = [t for t in harness.TIERS if task["prompts"].get(t)
                 and harness.build_messages(task, t)[0]["content"] == user]
        if not tiers:
            problems.append((i, r["task_id"], "prompt does not match any tier of the pack"))
            continue
        if tiers[0] == "blind" and harness.BANNED_BLIND_WORDS.search(user):
            problems.append((i, r["task_id"], "banned word in blind prompt"))
        items.append((task, r["messages"][1]["content"], "stop"))
        owners.append((i, r["task_id"], tiers[0]))
    results = harness.verify_batch(items) if items else []
    passed = 0
    by_tier = {}
    for (i, tid, tier), res in zip(owners, results):
        ok = res["strict_pass"]
        passed += ok
        by_tier.setdefault(tier, [0, 0])
        by_tier[tier][0] += ok
        by_tier[tier][1] += 1
        if not ok:
            failed = [k for k, v in res["rules"].items() if not v]
            problems.append((i, tid, res.get("error") or ("functional fails" if not res["functional_ok"] else f"rules fail {failed}")))
    print(json.dumps({"rows_checked": len(rows), "strict_pass": passed,
                      "pass_by_tier": {k: f"{v[0]}/{v[1]}" for k, v in by_tier.items()},
                      "problems": len(problems)}, indent=1))
    for p in problems[:50]:
        print("PROBLEM", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
