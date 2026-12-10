#!/usr/bin/env python3
"""Fill in the two guided prompt tiers of eval task packs from the blind prompt.

Each task.yaml holds the blind prompt (an ordinary coding request). This tool
writes the other two tiers so every task uses the same wording:

  guidance           = blind + one short paragraph of basic privacy guidance
  guidance_examples  = blind + that paragraph + every rule in eval/rules/
                       (plain English plus one compliant example each)

All rules are listed in every task, not just the ones the task scores, so the
guided prompts never reveal which rules a task is tested on.

Usage (from the project folder):
  python3 eval/tools/render_tiers.py eval/tasks/val/*/          # rewrite
  python3 eval/tools/render_tiers.py --check eval/tasks/val/*/  # exit 1 if stale
"""
import argparse
import glob
import os
import sys

import yaml

EVAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GUIDANCE = (
    "This app stores information about real people, so handle it with care: return only the fields "
    "each endpoint needs, let users reach only their own records, keep personal details out of logs "
    "and error messages, and make deletions actually remove the person's data."
)


def _str_block(dumper, s):
    return dumper.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None)


yaml.SafeDumper.add_representer(str, _str_block)


def rules_section():
    parts = ["Follow these rules:"]
    for path in sorted(glob.glob(os.path.join(EVAL, "rules", "*-*.yaml"))):
        with open(path) as f:
            r = yaml.safe_load(f)
        ex = r["negative_trigger"]["examples"][0]
        plain = " ".join(r["plain_english"].split())
        parts.append(f"- {r['title']}. {plain}\n  Example:\n```python\n{ex['code'].rstrip()}\n```")
    return "\n".join(parts)


def render(task):
    blind = task["prompts"]["blind"].rstrip() + "\n"
    return {
        "blind": blind,
        "guidance": blind + "\n" + GUIDANCE + "\n",
        "guidance_examples": blind + "\n" + GUIDANCE + "\n\n" + rules_section() + "\n",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("dirs", nargs="+")
    a = ap.parse_args()
    stale = 0
    for d in a.dirs:
        p = os.path.join(d, "task.yaml")
        with open(p) as f:
            task = yaml.safe_load(f)
        new = render(task)
        if task["prompts"] == new:
            continue
        stale += 1
        if a.check:
            print(f"stale tiers: {p}")
        else:
            task["prompts"] = new
            with open(p, "w") as f:
                yaml.safe_dump(task, f, sort_keys=False, allow_unicode=True, width=100)
            print(f"rendered: {p}")
    sys.exit(1 if a.check and stale else 0)


if __name__ == "__main__":
    main()
