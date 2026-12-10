"""Leak check: does any training task or SFT row overlap the eval/holdout tasks?

RUN BY THE HARNESS, not by the data pipeline. The data side never opens eval files;
the harness points --eval-dir at them and gets back only counts, training ids and
hashed eval ids (no eval text). `python -m pipeline packs drop REPORT` then removes
every flagged training task and its SFT rows.

Checks:
  1. Lexical: 13-word n-gram hits, and the harness's rule (>=50% 8-gram overlap).
  2. MinHash Jaccard on normalized code and on normalized prose.
  3. Semantic (--embed): embedding cosine between each training prompt and each eval
     prompt tier. Any training task above the threshold (default 0.80) is dropped, so a
     paraphrase like "joint checking transfer API" vs "shared account money transfer
     endpoint" is caught even with no shared wording. Runs on CPU unless --device is
     given (the local GPU is never used; on RunPod pass --device cuda).
  --calibrate prints similarities on built-in paraphrase / unrelated pairs (our own
  synthetic text, no eval content) so the threshold can be checked for the chosen model.

Exit code 1 if anything is flagged, so the harness can block training.

Usage (harness side):
  python -m pipeline.leak_check --eval-dir ../eval --train-tasks tasks/train --train-sft sft/train.jsonl \
      --embed --report ../results/leak_report.json
  python -m pipeline.leak_check --calibrate
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

from .textsim import code_sig, jaccard_est, normalize_text, sha, text_sig

EVAL_SUFFIXES = {".json", ".jsonl", ".py", ".md", ".txt", ".yaml", ".yml"}
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TIER_KEYS = ("blind", "guidance", "guidance_examples")

# (a, b) pairs we wrote ourselves for calibration. Positives are paraphrases of the
# same task; negatives are different tasks in the same or nearby domains.
CAL_POS = [
    ("Build a joint checking account transfer API.", "Create a shared bank account money transfer endpoint."),
    ("Add an endpoint that exports all patient appointments for a clinic as CSV.",
     "Write a route returning a CSV download of every clinic patient's bookings."),
    ("Let gym members update their phone number and emergency contact.",
     "Provide a way for gym customers to change their contact number and emergency person."),
    ("Write a job that deletes inactive user accounts after two years.",
     "Create a scheduled task removing accounts that have been dormant for 24 months."),
    ("Implement search over library patrons by last name.", "Add a lookup that finds library members by surname."),
]
CAL_NEG = [
    ("Build a joint checking account transfer API.", "Add an endpoint that lists overdue library books."),
    ("Add an endpoint that exports all patient appointments for a clinic as CSV.",
     "Let gym members update their phone number and emergency contact."),
    ("Write a job that deletes inactive user accounts after two years.",
     "Implement a currency conversion helper for invoices."),
    ("Implement search over library patrons by last name.", "Create a webhook that notifies drivers of new rides."),
    ("Create a shared bank account money transfer endpoint.", "Compute monthly interest on savings accounts."),
]


def _eval_units(eval_dir: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(all text units, prompt units). task.yaml prompts become one unit per tier."""
    units, prompts = [], []
    for p in sorted(eval_dir.rglob("*")):
        if not p.is_file() or p.suffix not in EVAL_SUFFIXES:
            continue
        raw = p.read_text(errors="ignore")
        fid = sha(str(p.relative_to(eval_dir)))[:12]
        if p.name == "task.yaml":
            try:
                t = yaml.safe_load(raw) or {}
            except yaml.YAMLError:
                t = {}
            for tier, text in (t.get("prompts") or {}).items():
                if text:
                    units.append((f"{fid}:{tier}", text))
                    prompts.append((f"{fid}:{tier}", text))
        elif p.suffix == ".jsonl":
            units += [(f"{fid}:{i}", l) for i, l in enumerate(raw.splitlines()) if l.strip()]
        else:
            units.append((fid, raw))
    return units, prompts


def _train_units(tasks_dir: Path | None, sft: Path | None) -> list[dict]:
    rows = []
    if tasks_dir and tasks_dir.exists():
        for ty in sorted(tasks_dir.glob("*/task.yaml")):
            t = yaml.safe_load(ty.read_text())
            refs = "\n".join(r.read_text() for r in sorted((ty.parent / "refs").glob("*.py")))
            for tier in TIER_KEYS:
                if t["prompts"].get(tier):
                    rows.append({"sample_id": f"task:{t['id']}:{tier}", "task_id": t["id"],
                                 "prompt": t["prompts"][tier], "completion": refs})
    if sft and sft.exists():
        for k, l in enumerate(sft.read_text().splitlines()):
            if l.strip():
                r = json.loads(l)
                rows.append({"sample_id": f"sft:{k}", "task_id": r.get("task_id"),
                             "prompt": r["messages"][0]["content"], "completion": r["messages"][-1]["content"]})
    return rows


def _ngrams(text: str, n: int = 13) -> set[str]:
    w = normalize_text(text).split()
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def embed_texts(texts: list[str], device: str = "cpu", model: str = EMBED_MODEL):
    """Mean-pooled, L2-normalized embeddings via transformers (lazy import)."""
    if device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""  # never touch the local GPU
    import torch
    from transformers import AutoModel, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model)
    m = AutoModel.from_pretrained(model).to(device).eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(texts), 64):
            b = tok(texts[i:i + 64], padding=True, truncation=True, max_length=256, return_tensors="pt").to(device)
            h = m(**b).last_hidden_state
            mask = b["attention_mask"].unsqueeze(-1).float()
            e = (h * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
            out.append(torch.nn.functional.normalize(e, dim=-1).cpu())
    return torch.cat(out).numpy()


def run(train_rows: list[dict], eval_units: list[tuple[str, str]], eval_prompts: list[tuple[str, str]] | None = None,
        ngram: int = 13, jac: float = 0.5, embed: bool = False, cos: float = 0.80, device: str = "cpu",
        embed_fn=None) -> dict:
    eval_prompts = eval_prompts if eval_prompts is not None else eval_units
    eval_ngrams: set[str] = set()
    for _, t in eval_units:
        eval_ngrams |= _ngrams(t, ngram)
    eval_sh8 = [(i, _ngrams(t, 8)) for i, t in eval_units]
    eval_code = [(i, code_sig(t)) for i, t in eval_units]
    eval_text = [(i, text_sig(t)) for i, t in eval_units]
    flagged: dict[str, dict] = {}
    for r in train_rows:
        reasons = {}
        for part in (r["prompt"], r["completion"]):
            s8 = _ngrams(part, 8)
            for eid, e8 in eval_sh8:
                if s8 and e8 and len(s8 & e8) / min(len(s8), len(e8)) >= 0.5:
                    reasons["ngram8_overlap>=50%"] = eid
                    break
        hits = len(_ngrams(r["prompt"] + "\n" + r["completion"], ngram) & eval_ngrams)
        if hits:
            reasons["ngram13_hits"] = hits
        cs, ps = code_sig(r["completion"]), text_sig(r["prompt"])
        best_code = max(((jaccard_est(cs, s), i) for i, s in eval_code), default=(0.0, None))
        best_text = max(((jaccard_est(ps, s), i) for i, s in eval_text), default=(0.0, None))
        if r["completion"] and best_code[0] >= jac:
            reasons["code_jaccard"] = [round(best_code[0], 3), best_code[1]]
        if best_text[0] >= jac:
            reasons["prompt_jaccard"] = [round(best_text[0], 3), best_text[1]]
        if reasons:
            flagged[r["sample_id"]] = reasons
    if embed and train_rows and eval_prompts:
        fn = embed_fn or (lambda xs: embed_texts(xs, device))
        tv = fn([r["prompt"] for r in train_rows])
        ev = fn([t for _, t in eval_prompts])
        sims = tv @ ev.T
        best = sims.argmax(axis=1)
        for k, r in enumerate(train_rows):
            s = float(sims[k, best[k]])
            if s > cos:
                flagged.setdefault(r["sample_id"], {})["embed_cosine"] = [round(s, 3), eval_prompts[best[k]][0]]
    by_id = {r["sample_id"]: r.get("task_id") for r in train_rows}
    return {
        "train_units": len(train_rows),
        "eval_units": len(eval_units),
        "flagged_units": len(flagged),
        "flagged_task_ids": sorted({by_id[s] for s in flagged if by_id.get(s)}),
        "thresholds": {"ngram": ngram, "jaccard": jac, "cosine": cos if embed else None},
        "flagged": flagged,
    }


def calibrate(device: str = "cpu", embed_fn=None) -> dict:
    fn = embed_fn or (lambda xs: embed_texts(xs, device))

    def sims(pairs):
        a = fn([x for x, _ in pairs])
        b = fn([y for _, y in pairs])
        return [round(float((a[i] * b[i]).sum()), 3) for i in range(len(pairs))]

    pos, neg = sims(CAL_POS), sims(CAL_NEG)
    return {"model": EMBED_MODEL, "paraphrase_sims": pos, "unrelated_sims": neg,
            "min_paraphrase": min(pos), "max_unrelated": max(neg),
            "suggested_threshold": round((min(pos) + max(neg)) / 2, 3),
            "separable": min(pos) > max(neg)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-dir", type=Path)
    ap.add_argument("--train-tasks", type=Path)
    ap.add_argument("--train-sft", type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--embed", action="store_true")
    ap.add_argument("--cosine", type=float, default=0.80)
    ap.add_argument("--jaccard", type=float, default=0.5)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--calibrate", action="store_true")
    a = ap.parse_args(argv)
    if a.calibrate:
        print(json.dumps(calibrate(a.device), indent=2))
        return 0
    if not a.eval_dir:
        ap.error("--eval-dir is required (harness side only)")
    units, prompts = _eval_units(a.eval_dir)
    rows = _train_units(a.train_tasks, a.train_sft)
    rep = run(rows, units, prompts, jac=a.jaccard, embed=a.embed, cos=a.cosine, device=a.device)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(json.dumps(rep, indent=2))
    print(json.dumps({k: v for k, v in rep.items() if k != "flagged"}, indent=2))
    return 1 if rep["flagged_units"] else 0


if __name__ == "__main__":
    sys.exit(main())
