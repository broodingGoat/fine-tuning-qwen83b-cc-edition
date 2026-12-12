"""End-to-end generation: task packs -> solutions -> rejection sampling, with a spend limit.

  ../.venv/bin/python -m pipeline.run -n 5 --max-usd 3 --tag pilot
      --spec-model openai:gpt-6-sol --solvers openai:gpt-6-sol=1 --tiers blind,guidance

Per task request: the spec model writes a pack (task.json, tests, 2 refs, one mutant per
rule); the pack must pass static checks and prepare.check_task_packs (refs pass, every
planted bug caught) or it gets one repair round with the problems listed. Accepted packs
go to data/tasks/train/<id>/. Solvers then answer build_messages(task, tier) and only
strict passes are kept, each row recording the model that wrote it.

Outputs: data/work/<tag>/pool.jsonl (kept solutions, with model), report.json (counts,
pass rates, $ by stage/model). Spend stops at --max-usd for this run, and the global
$29 stop in budget.py always applies.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

from . import harness, packs, provider, sft
from .budget import Budget, BudgetExceeded
from .generate import plan_task_requests
from .tiers import load_rules, render

WORK = Path(__file__).resolve().parent.parent / "work"
HEADER = re.compile(r"^=== (\S+) ===[^\n]*$", re.MULTILINE)


def parse_files(text: str) -> dict[str, str]:
    parts = HEADER.split(text)
    files = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        body = body.strip("\n")
        m = re.fullmatch(r"\s*```[a-zA-Z]*\n(.*?)\n?```\s*", body, re.DOTALL)  # tolerate fenced bodies
        files[name] = (m.group(1) if m else body).rstrip() + "\n"
    return files


def files_to_spec(files: dict[str, str], task_id: str, domain: str) -> dict:
    meta = json.loads(files["task.json"])
    return {"id": task_id, "domain": domain, "prompts": {"blind": meta["blind"].strip()},
            "rules": list(meta["rules"]), "tests": files.get("tests/test_app.py", ""),
            "refs": [files[k] for k in sorted(files) if k.startswith("refs/")],
            "mutants": {k[len("mutants/"):-3]: v for k, v in files.items() if k.startswith("mutants/")}}


class RunBudget:
    def __init__(self, max_usd: float):
        self.max_usd, self.spent, self.by = max_usd, 0.0, {}

    def ask(self, model, prompt, stage):
        if self.spent >= self.max_usd:
            raise BudgetExceeded(f"run limit ${self.max_usd:.2f} reached")
        r = provider.ask(model, prompt, stage)
        self.spent += r["usd"]
        key = f"{stage}:{model}"
        self.by[key] = round(self.by.get(key, 0) + r["usd"], 4)
        return r


def _ref_failure_log(d: Path) -> str:
    """pytest tail for ref_a, so the repair round sees the actual assertion."""
    try:
        code = (d / "refs" / "ref_a.py").read_text()
        raw = harness.prepare._run_pytest((str(d), "app.py", code, harness.prepare._net_prefix()))
        return (raw.get("log") or raw.get("error") or "")[-1500:]
    except Exception as e:
        return f"(could not run: {e})"


def make_pack(req: dict, model: str, rb: RunBudget, rules: dict, staging: Path, log: list) -> Path | None:
    task_id = f"{req['domain']}-{req['seed']:06d}"
    prompt = req["prompt"]
    for attempt in (1, 2):
        try:
            r = rb.ask(model, prompt, "spec")
        except provider.ProviderError as e:
            log.append({"task": task_id, "attempt": attempt, "error": str(e)[:300]})
            continue
        try:
            spec = files_to_spec(parse_files(r["text"]), task_id, req["domain"])
            spec["rules"] = [x for x in spec["rules"] if x in rules]
            for tier in ("guidance", "guidance_examples"):
                spec["prompts"][tier] = render(spec["prompts"]["blind"], spec["rules"], tier, rules)
            d = packs.write_pack(spec, staging, overwrite=True)
            task = harness.read_task(str(d))
            probs = harness.task_problems(task, set(rules)) or harness.check_task_packs([task])[task["id"]]
        except Exception as e:  # parse error, bad JSON, failed static check
            probs = [f"{type(e).__name__}: {str(e)[:400]}"]
        log.append({"task": task_id, "attempt": attempt, "problems": probs})
        tail = _ref_failure_log(staging / task_id) if probs and any("reference" in x for x in probs) else ""
        if not probs:
            dest = harness.TRAIN_DIR / task_id
            if dest.exists():  # parallel runs with the same --seed would overwrite each other's packs
                log.append({"task": task_id, "problems": ["task id already exists; use a distinct --seed"]})
                return None
            shutil.move(str(staging / task_id), dest)
            return dest
        prompt = (req["prompt"] + "\n\nYour previous answer:\n" + r["text"] +
                  "\n\nIt failed these checks:\n- " + "\n- ".join(probs) +
                  (f"\n\npytest output for refs/ref_a.py:\n{tail}" if tail else "") +
                  "\nReturn ALL files again, corrected, in the same format.")
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=5)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--start", type=int, default=0, help="slice start in the planned requests (parallel shards)")
    ap.add_argument("--plan", type=int, default=0, help="total planned requests (default: -n)")
    ap.add_argument("--conventions", action="store_true", help="batch-2 bulleted specs with explicit, varied status codes")
    ap.add_argument("--partial-consent", action="store_true", help="batch-3 partial-update consent route + no-body POST")
    ap.add_argument("--kind", choices=["lifecycle", "logging", "crashproof", "minimize", "general", "specfollow", "deletion", "purpose"],
                    help="batch-4 slice (implies --conventions); general = rules-free functional tasks")
    ap.add_argument("--seeds", type=Path, help="repo seed ideas (pipeline.repo_ideas); round-robin by repo")
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--max-usd", type=float, default=3.0)
    ap.add_argument("--spec-model", default=provider.OPENAI)
    ap.add_argument("--solvers", default=f"{provider.OPENAI}=1", help="model=K,model=K")
    ap.add_argument("--tiers", default="blind,guidance")
    a = ap.parse_args(argv)
    solvers = [(m, int(k)) for m, k in (s.rsplit("=", 1) for s in a.solvers.split(","))]
    tiers = a.tiers.split(",")
    out = WORK / a.tag
    out.mkdir(parents=True, exist_ok=True)
    staging = out / "staging"
    rules = load_rules()
    rb = RunBudget(a.max_usd)
    log, made, stopped = [], [], None
    t0 = time.time()
    seed_list = None
    if a.seeds:
        from itertools import zip_longest
        from .seeds import load as load_seeds
        groups = {}
        for sd in load_seeds(a.seeds):
            groups.setdefault(sd["source"], []).append(sd)
        seed_list = [sd for row in zip_longest(*groups.values()) for sd in row if sd]
    reqs = plan_task_requests(max(a.plan, a.start + a.n), a.seed, seed_list, conventions=a.conventions or bool(a.kind), partial_consent=a.partial_consent, kind=a.kind)[a.start:a.start + a.n]
    cands, attempts = [], {}
    if a.kind == "general":
        return run_general(a, reqs, solvers, rb, staging, out, log, t0)
    # Interleave spec and solve per task, so a budget stop still leaves solved tasks.
    try:
        for req in reqs:
            d = make_pack(req, a.spec_model, rb, rules, staging, log)
            print(f"[spec] {req['domain']}: {'ok' if d else 'rejected'}  run ${rb.spent:.3f}", flush=True)
            if not d:
                continue
            made.append(d)
            task = harness.read_task(str(d))
            for tier in tiers:
                p = harness.build_messages(task, tier)[0]["content"]
                for model, k in solvers:
                    for _ in range(k):
                        key = f"{tier}:{model}"
                        attempts[key] = attempts.get(key, 0) + 1
                        try:
                            r = rb.ask(model, p, "solve")
                            cands.append((str(d), tier, r["text"], r["finish"] or "stop", model))
                        except provider.ProviderError as e:
                            log.append({"task": task["id"], "solve_error": str(e)[:300]})
        print(f"[solve] {len(cands)} candidates  run ${rb.spent:.3f}", flush=True)
    except BudgetExceeded as e:
        stopped = str(e)
        print(f"[stop] {e}", flush=True)

    pool = sft.reject_sample([c[:4] for c in cands], models=[c[4] for c in cands]) if cands else []
    with (out / "pool.jsonl").open("a") as f:
        for row in pool:
            f.write(json.dumps(row) + "\n")
    kept = {}
    for row in pool:
        key = f"{row['tier']}:{row['model']}"
        kept[key] = kept.get(key, 0) + 1
    report = {
        "tag": a.tag, "minutes": round((time.time() - t0) / 60, 1), "stopped": stopped,
        "task_requests": len(reqs), "packs_accepted": len(made),
        "packs_first_try": sum(1 for l in log if l.get("attempt") == 1 and l.get("problems") == []),
        "solutions_attempted": attempts, "solutions_kept": kept,
        "pass_rate": {k: round(kept.get(k, 0) / v, 3) for k, v in attempts.items()},
        "usd_this_run_ledger": round(rb.spent, 4), "usd_by_stage_model": rb.by,
        "usd_per_accepted_task": round(rb.spent / len(made), 4) if made else None,
        "budget_total": Budget.load().report(), "log": log,
    }
    (out / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "log"}, indent=1))
    return 0


GENERAL_EXCLUDED = ["gym", "fitness", "workout", "ticket", "tickets", "volunteer", "volunteers", "shop", "retail",
                    "commerce", "loyalty"]


def run_general(a, reqs, solvers, rb, staging, out, log, t0) -> int:
    """Rules-free general-code tasks: packs in data/tasks/general/, rows in real-code format (see general.py)."""
    from . import general
    cands, attempts, made, stopped = [], {}, [], None
    try:
        for req in reqs:
            d = general.make_pack(req, a.spec_model, rb, staging, log, parse_files, GENERAL_EXCLUDED)
            print(f"[spec] {req['domain']}: {'ok' if d else 'rejected'}  run ${rb.spent:.3f}", flush=True)
            if not d:
                continue
            made.append(d)
            p = general.user_prompt(d)
            for model, k in solvers:
                for _ in range(k):
                    attempts[model] = attempts.get(model, 0) + 1
                    try:
                        r = rb.ask(model, p, "solve")
                        cands.append((str(d), r["text"], r["finish"] or "stop", model))
                    except provider.ProviderError as e:
                        log.append({"task": d.name, "solve_error": str(e)[:300]})
    except BudgetExceeded as e:
        stopped = str(e)
        print(f"[stop] {e}", flush=True)
    rows = general.keep(cands) if cands else []
    with (out / "general_rows.jsonl").open("a") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    kept = {}
    for row in rows:
        kept[row["model"]] = kept.get(row["model"], 0) + 1
    report = {"tag": a.tag, "kind": "general", "minutes": round((time.time() - t0) / 60, 1), "stopped": stopped,
              "task_requests": len(reqs), "packs_accepted": len(made), "solutions_attempted": attempts,
              "solutions_kept": kept, "usd_this_run_ledger": round(rb.spent, 4), "usd_by_stage_model": rb.by,
              "budget_total": Budget.load().report(), "log": log}
    (out / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "log"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
