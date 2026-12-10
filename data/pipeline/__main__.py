"""Single entry point for the training-data pipeline (run from data/).

  ../.venv/bin/python -m pipeline status              # packs and SFT rows produced so far
  ../.venv/bin/python -m pipeline domains|packs|dedupe|mix|generate [args...]
"""
from __future__ import annotations

import importlib
import json
import sys

from . import harness

COMMANDS = {"domains", "packs", "dedupe", "mix", "generate", "budget"}


def status() -> int:
    packs = [p for p in harness.TRAIN_DIR.glob("*/task.yaml")] if harness.TRAIN_DIR.exists() else []
    rows = 0
    if harness.SFT_PATH.exists():
        rows = sum(1 for l in harness.SFT_PATH.read_text().splitlines() if l.strip())
    from .tiers import locked_rule_ids
    from .domains import load_exclusions
    rules = locked_rule_ids()
    print(json.dumps({"train_packs": len(packs), "sft_rows": rows,
                      "locked_rules": len(rules) if rules is not None else "not exported yet",
                      "domain_exclusions": len(load_exclusions()) or "not exported yet"}, indent=2))
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] == "status":
        return status()
    cmd = sys.argv[1]
    if cmd not in COMMANDS:
        print(__doc__)
        return 2
    mod = importlib.import_module(f".{cmd}", __package__)
    return mod.main(sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
