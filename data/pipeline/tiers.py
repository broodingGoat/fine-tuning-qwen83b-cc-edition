"""Locked-rule loading (from shared/ only) and prompt-tier rendering.

Tier names match prepare.TIERS:
  blind             : the ordinary feature request, nothing about privacy.
  guidance          : request + one short guidance line per applicable rule.
  guidance_examples : request + guidance + a compliant example per rule.

Rules are read ONLY from shared/ (exported by the eval side after Vibha approves
them), never from eval/. Guidance and examples are written in our own words; the
leak check verifies nothing is copied from eval.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from .harness import SHARED


def load_rules(shared: Path | None = None) -> dict[str, dict]:
    """Accepts shared/rules/*.yaml (status: locked) or shared/rules.locked.{json,yaml}."""
    shared = shared or SHARED
    rules: list[dict] = []
    rdir = shared / "rules"
    if rdir.is_dir():
        for p in sorted(rdir.glob("*.y*ml")):
            r = yaml.safe_load(p.read_text())
            if isinstance(r, dict) and r.get("status", "locked") == "locked":
                rules.append(r)
    for name in ("rules.locked.json", "rules.locked.yaml", "rules.yaml"):
        p = shared / name
        if p.exists() and not rules:
            data = yaml.safe_load(p.read_text())  # yaml parses json too
            rules = data["rules"] if isinstance(data, dict) else data
    if not rules:
        raise FileNotFoundError(
            f"Locked rules not exported yet (looked in {shared}). Solution generation waits for them.")
    return {r["id"]: r for r in rules}


def locked_rule_ids() -> set[str] | None:
    try:
        return set(load_rules())
    except FileNotFoundError:
        return None


def render(blind_prompt: str, rule_ids: list[str], tier: str, rules: dict[str, dict] | None = None) -> str:
    if tier == "blind":
        return blind_prompt.strip()
    rules = rules if rules is not None else load_rules()
    applicable = [rules[i] for i in rule_ids if i in rules]
    lines = [f"- {r.get('guidance') or r.get('statement') or r.get('title')}" for r in applicable]
    out = blind_prompt.strip() + "\n\nRequirements:\n" + "\n".join(lines)
    if tier == "guidance_examples":
        ex = [r.get("training_example") for r in applicable if r.get("training_example")]
        if ex:
            out += "\n\nExamples of compliant code:\n" + "\n\n".join(f"```python\n{e}\n```" for e in ex)
    return out
