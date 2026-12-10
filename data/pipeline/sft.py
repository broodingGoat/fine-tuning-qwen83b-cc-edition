"""Rejection sampling and SFT export in the harness format.

Candidates are scored with the harness's own verifier (prepare.verify_batch) against
our training task packs, so "accepted" means exactly what the eval scorer means by
strict_pass. Accepted answers become rows of data/sft/train.jsonl:

  {"task_id": ..., "messages": [{"role": "user", "content": build_messages(task, tier)[0]["content"]},
                                {"role": "assistant", "content": "```python\\n<code>```"}]}

Then near-dup dedupe and the tier/general mix run on these rows before writing.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import harness


def to_answer(code: str) -> str:
    return "```python\n" + code.rstrip() + "\n```"


def reject_sample(candidates: list[tuple[str, str, str, str]], models: list[str] | None = None) -> list[dict]:
    """candidates: (task_dir, tier, completion_text, finish_reason); models: who wrote each one.
    Returns pool rows (internal format) for the strict-passing ones."""
    models = models or [None] * len(candidates)
    tasks = {d: harness.read_task(d) for d in {c[0] for c in candidates}}
    results = harness.verify_batch([(tasks[d], text, fin) for d, _, text, fin in candidates])
    pool = []
    for (d, tier, text, _), res, model in zip(candidates, results, models):
        if not res["strict_pass"]:
            continue
        task = tasks[d]
        code = harness.extract_code(text)
        prompt = harness.build_messages(task, tier)[0]["content"]
        pool.append({"sample_id": hashlib.sha256((prompt + code).encode()).hexdigest()[:16],
                     "task_id": task["id"], "domain": task.get("domain"), "tier": tier,
                     "prompt": prompt, "completion": code, "source": "rejection-sampled", "model": model,
                     "checks": {"strict_pass": True, "semgrep": res.get("semgrep", [])}})
    return pool


def pool_to_sft_rows(pool: list[dict]) -> list[dict]:
    rows, seen = [], set()
    for r in pool:
        msgs = [{"role": "user", "content": r["prompt"]},
                {"role": "assistant", "content": to_answer(r["completion"])}]
        key = json.dumps(msgs, sort_keys=True)
        if key in seen:  # prepare.py rejects duplicate rows
            continue
        seen.add(key)
        rows.append({"task_id": r["task_id"], "messages": msgs})
    return rows


def write_sft(rows: list[dict], path: Path | None = None) -> Path:
    path = path or harness.SFT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return path
