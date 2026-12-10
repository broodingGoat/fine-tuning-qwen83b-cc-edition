"""Seed ideas from regulated open-source projects and Q&A sites. PLACEHOLDER (later refresh).

Sources: OpenEMR, HAPI FHIR, Medplum, Apache Fineract issue trackers and security-fix
commits, and StackOverflow questions about these kinds of apps.

What we keep, and what we never keep:
  - feature requests  -> a one-paragraph idea in our own words  -> task prompt seeds
  - security fixes    -> a short description of the bug class   -> mutant / red-team ideas
  - code patterns     -> a description, not code                -> task ideas
  - raw source code   -> NEVER stored, never used as SFT answers (GPL/AGPL and CC BY-SA terms)

Seed record (JSONL), one per idea:
  {"source": "openemr", "url": "...", "license": "GPL-3.0", "kind": "feature_request|security_fix|pattern",
   "idea": "<our paraphrase, no copied code>"}

Time box: the first ~120 tasks are generated WITHOUT seeds so the first H100 run can
start today. Seeds feed `generate tasks --seeds work/seeds.jsonl` in a later refresh.
Fetching from GitHub/StackOverflow is a network action and waits for an explicit go.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SOURCES = {
    "openemr": "https://github.com/openemr/openemr",
    "hapi-fhir": "https://github.com/hapifhir/hapi-fhir",
    "medplum": "https://github.com/medplum/medplum",
    "fineract": "https://github.com/apache/fineract",
}
KINDS = {"feature_request", "security_fix", "pattern"}
_CODEY = re.compile(r"```|;\s*$|\bdef \w+\(|\bclass \w+[:(]|\bfunction\s*\(|[{}]\s*$", re.M)


def validate(seed: dict) -> list[str]:
    p = []
    for k in ("source", "kind", "idea"):
        if not seed.get(k):
            p.append(f"missing {k}")
    if seed.get("kind") not in KINDS:
        p.append("bad kind")
    if _CODEY.search(seed.get("idea", "")):
        p.append("idea looks like copied code; paraphrase it")
    if len(seed.get("idea", "")) > 800:
        p.append("idea too long; summarize")
    return p


def load(path: Path) -> list[dict]:
    seeds = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    bad = {i: validate(s) for i, s in enumerate(seeds) if validate(s)}
    if bad:
        raise ValueError(f"invalid seeds: {bad}")
    return seeds


def fetch(*_a, **_k):
    raise NotImplementedError("Seeding is a later refresh and needs an explicit go (network access).")
