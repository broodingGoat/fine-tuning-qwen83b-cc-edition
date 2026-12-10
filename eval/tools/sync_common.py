#!/usr/bin/env python3
"""Copy the shared files in eval/tasks/_common/ (probes.py, integrations.py) into every task
pack's tests/. Packs must be self-contained, because prepare.py copies only tests/ into the
sandbox. integrations.py is copied only into packs whose tests use it.

    python3 eval/tools/sync_common.py          copy
    python3 eval/tools/sync_common.py --check  exit 1 if any copy differs
"""
import filecmp
import glob
import os
import shutil
import sys

EVAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMON = os.path.join(EVAL, "tasks", "_common")
stale = 0
for tests in sorted(glob.glob(os.path.join(EVAL, "tasks", "*", "*", "tests"))):
    uses = " ".join(open(p).read() for p in glob.glob(os.path.join(tests, "test_*.py")))
    for name in ("probes.py", "integrations.py"):
        if name == "integrations.py" and "integrations" not in uses:
            continue
        src, dst = os.path.join(COMMON, name), os.path.join(tests, name)
        if os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False):
            continue
        stale += 1
        if "--check" in sys.argv:
            print(f"stale: {dst}")
        else:
            shutil.copyfile(src, dst)
            print(f"copied: {dst}")
sys.exit(1 if "--check" in sys.argv and stale else 0)
