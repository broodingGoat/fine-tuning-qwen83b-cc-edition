#!/usr/bin/env python3
"""Copy eval/tasks/_common/probes.py into every task pack's tests/ (packs must be self-contained,
because prepare.py copies only tests/ into the sandbox).

    python3 eval/tools/sync_common.py          copy
    python3 eval/tools/sync_common.py --check  exit 1 if any copy differs
"""
import filecmp
import glob
import os
import shutil
import sys

EVAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(EVAL, "tasks", "_common", "probes.py")
stale = 0
for tests in sorted(glob.glob(os.path.join(EVAL, "tasks", "*", "*", "tests"))):
    dst = os.path.join(tests, "probes.py")
    if os.path.exists(dst) and filecmp.cmp(SRC, dst, shallow=False):
        continue
    stale += 1
    if "--check" in sys.argv:
        print(f"stale: {dst}")
    else:
        shutil.copyfile(SRC, dst)
        print(f"copied: {dst}")
sys.exit(1 if "--check" in sys.argv and stale else 0)
