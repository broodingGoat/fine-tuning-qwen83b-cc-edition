"""Build the final SFT mix from accepted, deduped samples.

Defaults: privacy-task samples are weighted 70% blind / 20% guidance /
10% guidance_examples, and general coding data is 20% of the final set, to keep
ordinary coding skill from regressing. Writes data/sft/train.jsonl (harness format) plus a manifest with
counts and hashes so the harness can verify what it trains on.

Usage:
  python -m pipeline.mix --privacy POOL.jsonl [--general GEN.jsonl] --out sft \
      [--tiers blind=0.7,guidance=0.2,guidance_examples=0.1] [--general-frac 0.2] [--seed 0]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

from .dedupe import read_jsonl, stats, write_jsonl

DEFAULT_TIERS = {"blind": 0.7, "guidance": 0.2, "guidance_examples": 0.1}


def parse_tiers(s: str) -> dict[str, float]:
    d = {k: float(v) for k, v in (p.split("=") for p in s.split(","))}
    tot = sum(d.values())
    return {k: v / tot for k, v in d.items()}


def build(privacy: list[dict], general: list[dict], tiers: dict[str, float], general_frac: float, seed: int) -> list[dict]:
    rng = random.Random(seed)
    by_tier = defaultdict(list)
    for r in privacy:
        by_tier[r["tier"]].append(r)
    for v in by_tier.values():
        rng.shuffle(v)
    # Largest total N such that every tier can supply its share without reuse.
    n_priv = int(min((len(by_tier[t]) / w) for t, w in tiers.items() if w > 0)) if privacy else 0
    picked = []
    for t, w in tiers.items():
        picked += by_tier[t][: round(n_priv * w)]
    n_gen = min(len(general), round(len(picked) * general_frac / max(1e-9, 1 - general_frac)))
    gen = general[:]
    rng.shuffle(gen)
    out = picked + gen[:n_gen]
    rng.shuffle(out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--privacy", type=Path, required=True)
    ap.add_argument("--general", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tiers", default="blind=0.7,guidance=0.2,guidance_examples=0.1")
    ap.add_argument("--general-frac", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    priv = read_jsonl(a.privacy)
    gen = read_jsonl(a.general) if a.general else []
    rows = build(priv, gen, parse_tiers(a.tiers), a.general_frac, a.seed)
    from .sft import pool_to_sft_rows, write_sft
    a.out.mkdir(parents=True, exist_ok=True)
    write_sft(pool_to_sft_rows(rows), a.out / "train.jsonl")
    manifest = {
        "rows": len(rows),
        "sha256": hashlib.sha256((a.out / "train.jsonl").read_bytes()).hexdigest(),
        "tiers_requested": parse_tiers(a.tiers),
        "general_frac": a.general_frac,
        "seed": a.seed,
        "stats": stats(rows),
    }
    (a.out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
