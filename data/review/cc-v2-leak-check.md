# cc-v2 leak check (batch 4), 2026-12-12

Run on the local GPU (embeddings only), from data/:

    ../.venv-demo/bin/python -m pipeline.leak_check --eval-dir ../eval/tasks/val --train-tasks tasks/train --train-sft sft/train.jsonl --embed --device cuda
    ../.venv-demo/bin/python -m pipeline.leak_check --eval-dir ../eval/tasks/val --train-sft sft/real_code.jsonl --embed --device cuda
    # same two against a folder holding the 2 demo prompts and the 48 diagnostic prompt sets (a/b/c)

Thresholds: 13-gram hits, 8-gram overlap >= 50%, Jaccard >= 0.5, embedding cosine >= 0.80. Reports: data/work/leak_*.json.

| Check | New batch-4 items flagged | Kind |
|---|---|---|
| val vs train packs + SFT rows | 30 units (final build, 124 rows) | 13-gram hits only (1-5 each): shared FastAPI/integrations import lines, e.g. "from fastapi import FastAPI, Request ... from integrations import send_email" |
| val vs general-code rows | 0 | - |
| demo + diagnostic prompts vs SFT | 0 | - |
| demo + diagnostic prompts vs general rows | 0 | - |

No new item has an 8-gram, Jaccard or embedding-cosine flag. The older cc-v1 rows show the same import-line 13-gram
pattern (549 units) and passed the harness check before. The harness's own val/holdout leak checks run again at setup.
