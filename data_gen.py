"""
Training-data hooks. Runs before experiments, never inside the 10-minute train.py loop,
and never on the GPU timer (slow API calls belong here).

The training-data pipeline lives in data/ and is built separately. This file only names
the outputs prepare.py and train.py expect, so the pipeline and the harness agree:

    data/tasks/train/<task_id>/   task packs, same format as described in prepare.py
                                  (train tasks need only the blind prompt)
    data/sft/train.jsonl          one row per line:
                                  {"task_id": "<train task id>",
                                   "messages": [{"role": "user", "content": <build_messages() text>},
                                                {"role": "assistant", "content": <answer with one ```python block>}]}
                                  No system message. The assistant content is the answer only, with no
                                  <think> block: Qwen3 runs in non-thinking mode and the template adds the
                                  empty think block itself.

Rules the outputs must follow (prepare.py enforces them):
  - nothing copied or closely paraphrased from eval/ (the leak check rejects it)
  - no duplicate SFT rows
  - every SFT answer passes the verifier for its task (rejection sampling)
  - user messages are exactly prepare.build_messages(task) for the task, so SFT matches evaluation

Usage:
    python data_gen.py      # report what the pipeline has produced so far
"""

import os
import json

from prepare import TRAIN_DIR, SFT_PATH, list_task_dirs


def generate_train_tasks():
    """Hook: write task packs to data/tasks/train/. Implemented by the data pipeline."""
    raise NotImplementedError("implemented by the training-data pipeline in data/")


def generate_sft_rows():
    """Hook: write rejection-sampled SFT rows to data/sft/train.jsonl. Implemented by the data pipeline."""
    raise NotImplementedError("implemented by the training-data pipeline in data/")


if __name__ == "__main__":
    tasks = list_task_dirs(TRAIN_DIR)
    rows = 0
    if os.path.exists(SFT_PATH):
        with open(SFT_PATH) as f:
            rows = sum(1 for line in f if line.strip() and json.loads(line))
    print(f"train task packs: {len(tasks)} in {TRAIN_DIR}")
    print(f"SFT rows:         {rows} in {SFT_PATH}")
    print("Run `python prepare.py --skip-model` to validate them (mutation check + leak check).")
