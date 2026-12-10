"""Aggressive dedupe of a sample pool, plus a diversity report.

Lesson from earlier attempts: a dataset that repeats a few snippets gets memorized.
This step removes exact and near-duplicate completions and prompts, caps how many
solutions any single task contributes, and reports the counts that matter.

Usage:
  python -m pipeline.dedupe IN.jsonl OUT.jsonl [--max-per-task 3] [--near 0.8]
  python -m pipeline.dedupe --stats-only IN.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .textsim import code_sig, jaccard_est, lsh_candidates, normalize_code, sha, text_sig


def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def write_jsonl(p: Path, rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


class UnionFind:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        self.p[self.find(a)] = self.find(b)


def stats(rows: list[dict], near: float = 0.8) -> dict:
    """Diversity counts. Near-dup clustering is over normalized completions."""
    norm = {r["sample_id"]: sha(normalize_code(r["completion"])) for r in rows}
    sigs = {r["sample_id"]: code_sig(r["completion"]) for r in rows}
    uf = UnionFind()
    for sid in sigs:
        uf.find(sid)
    for a, b in lsh_candidates(sigs):
        if jaccard_est(sigs[a], sigs[b]) >= near:
            uf.union(a, b)
    clusters = Counter(uf.find(s) for s in sigs)
    line_counts: Counter[str] = Counter()
    total_lines = 0
    for r in rows:
        lines = {l.strip() for l in r["completion"].splitlines() if len(l.strip()) > 20}
        line_counts.update(lines)
        total_lines += len(lines)
    n = len(rows)
    repeated = sum(c for c in line_counts.values() if c > max(5, n * 0.05))
    per_task = Counter(r["task_id"] for r in rows)
    return {
        "samples": n,
        "distinct_tasks": len(per_task),
        "distinct_prompts_exact": len({sha(r["prompt"]) for r in rows}),
        "distinct_completions_exact": len({sha(r["completion"]) for r in rows}),
        "distinct_completions_normalized": len(set(norm.values())),
        "near_dup_clusters": len(clusters),
        "largest_near_dup_cluster": max(clusters.values(), default=0),
        "max_samples_per_task": max(per_task.values(), default=0),
        "tiers": dict(Counter(r.get("tier", "?") for r in rows)),
        "domains": len({r.get("domain") or r["task_id"].split(":")[0] for r in rows}),
        "share_of_lines_that_repeat_in_>5%_of_samples": round(repeated / total_lines, 4) if total_lines else 0.0,
    }


def dedupe(rows: list[dict], max_per_task: int = 3, near: float = 0.8, prompt_near: float = 0.9) -> tuple[list[dict], dict]:
    dropped = Counter()
    # 1. exact + normalized completion dupes (keep first)
    seen: set[str] = set()
    stage: list[dict] = []
    for r in rows:
        h = sha(normalize_code(r["completion"]))
        if h in seen:
            dropped["normalized_completion_dup"] += 1
            continue
        seen.add(h)
        r.setdefault("hashes", {}).update(exact=sha(r["completion"]), normalized=h)
        stage.append(r)
    # 2. near-dup completions: keep one per cluster
    sigs = {r["sample_id"]: code_sig(r["completion"]) for r in stage}
    uf = UnionFind()
    for a, b in lsh_candidates(sigs):
        if jaccard_est(sigs[a], sigs[b]) >= near:
            uf.union(a, b)
    keep_cluster: set[str] = set()
    stage2 = []
    for r in stage:
        c = uf.find(r["sample_id"])
        if c in keep_cluster:
            dropped["near_dup_completion"] += 1
            continue
        keep_cluster.add(c)
        stage2.append(r)
    # 3. near-dup prompts across different tasks (same task text under two ids)
    psig = {r["task_id"]: text_sig(r["prompt"]) for r in stage2}
    alias: dict[str, str] = {}
    for a, b in lsh_candidates(psig):
        if jaccard_est(psig[a], psig[b]) >= prompt_near:
            alias[b] = alias.get(a, a)
    # 4. cap per task (per canonical task id)
    per = defaultdict(int)
    out = []
    for r in stage2:
        t = alias.get(r["task_id"], r["task_id"])
        if per[t] >= max_per_task:
            dropped["over_per_task_cap"] += 1
            continue
        per[t] += 1
        out.append(r)
    return out, {"input": len(rows), "kept": len(out), "dropped": dict(dropped)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("inp", type=Path)
    ap.add_argument("out", type=Path, nargs="?")
    ap.add_argument("--max-per-task", type=int, default=3)
    ap.add_argument("--near", type=float, default=0.8)
    ap.add_argument("--stats-only", action="store_true")
    a = ap.parse_args(argv)
    rows = read_jsonl(a.inp)
    if a.stats_only or not a.out:
        print(json.dumps(stats(rows, a.near), indent=2))
        return 0
    kept, report = dedupe(rows, a.max_per_task, a.near)
    write_jsonl(a.out, kept)
    print(json.dumps({"dedupe": report, "after": stats(kept, a.near)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
