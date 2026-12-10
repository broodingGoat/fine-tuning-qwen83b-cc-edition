"""Single place where the data pipeline touches the harness's prepare.py.

Only format/verifier helpers are used: build_messages, BANNED_BLIND_WORDS,
read_task, task_problems, check_task_packs, verify_batch, TRAIN_DIR, SFT_PATH.
Nothing here loads val/holdout tasks or anything under eval/.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import prepare  # noqa: E402

SHARED = ROOT / "shared"          # locked rules + domain exclusions are exported here
TRAIN_DIR = Path(prepare.TRAIN_DIR)
SFT_PATH = Path(prepare.SFT_PATH)
TIERS = prepare.TIERS             # ("blind", "guidance", "guidance_examples")
BANNED_BLIND_WORDS = prepare.BANNED_BLIND_WORDS
FORMAT_SUFFIX = prepare.FORMAT_SUFFIX
build_messages = prepare.build_messages
read_task = prepare.read_task
task_problems = prepare.task_problems
check_task_packs = prepare.check_task_packs
verify_batch = prepare.verify_batch
extract_code = prepare.extract_code
prepare = prepare  # for run._ref_failure_log (internal pytest runner)
