"""Batch 4 general-code slice: rules-free, test-verified coding tasks (cc-v2 plan, 2026-12-12).

prepare.py scores privacy by dividing by the rule count and only accepts SFT rows whose task is a
validated train pack with rules, so these tasks do NOT go in data/tasks/train. Packs live in
data/tasks/general/<id>/ (task.json, tests/, refs/), and kept solutions are written as rows in the
real-code format ({"id", "repo", "commit", "license", "language", "path", "messages"}) to
data/work/<tag>/general_rows.jsonl; assemble appends them to data/sft/real_code.jsonl, which
setup leak-checks against the holdout and train.py mixes in at REAL_SFT_WEIGHT.

Verification uses prepare's own sandboxed pytest runner (no network): a solution is kept only if
every test runs and passes and the test count matches the refs' run.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from multiprocessing import Pool
from pathlib import Path

from . import harness, provider
from .packs import count_marked_tests

GENERAL_DIR = Path(__file__).resolve().parent.parent / "tasks" / "general"
P = harness.prepare


def _run(task_dir: Path, codes: list[str]) -> list[dict]:
    net = P._net_prefix()
    jobs = [(str(task_dir), "app.py", c, net) for c in codes]
    with Pool(min(P.NUM_WORKERS, len(jobs))) as pool:
        return pool.map(P._run_pytest, jobs, chunksize=1)


def _ok(raw: dict, n_tests: int) -> bool:
    if raw.get("error"):
        return False
    marks, passed = raw.get("marks", {}), raw.get("passed", {})
    return len(marks) == n_tests and n_tests > 0 and all(passed.get(k, False) for k in marks)


def pack_problems(files: dict[str, str], excluded: list[str]) -> list[str]:
    p = []
    try:
        meta = json.loads(files["task.json"])
    except Exception as e:
        return [f"task.json: {type(e).__name__}: {e}"]
    if meta.get("rules"):
        p.append("rules must be []")
    if not str(meta.get("blind", "")).strip():
        p.append("empty blind prompt")
    tests = files.get("tests/test_app.py", "")
    n, unmarked = count_marked_tests(tests) if tests else (0, [])
    if n < 8:
        p.append(f"needs at least 8 tests, found {n}")
    if unmarked:
        p.append(f"unmarked tests: {unmarked}")
    if "pytest.mark.rule(" in tests:
        p.append("no rule-marked tests in a general task")
    if len([k for k in files if k.startswith("refs/")]) < 2:
        p.append("needs 2 refs")
    low = (meta.get("blind", "") + tests).lower()
    hits = [w for w in excluded if w and w.lower() in low.split() ]
    if hits:
        p.append(f"uses excluded domain words: {hits[:5]}")
    return p


def make_pack(req: dict, model: str, rb, staging: Path, log: list, parse_files, excluded: list[str]) -> Path | None:
    task_id = f"{req['domain']}-{req['seed']:06d}"
    prompt = req["prompt"]
    for attempt in (1, 2):
        try:
            r = rb.ask(model, prompt, "spec")
        except provider.ProviderError as e:
            log.append({"task": task_id, "attempt": attempt, "error": str(e)[:300]})
            continue
        files = parse_files(r["text"])
        probs = pack_problems(files, excluded)
        tail = ""
        if not probs:
            d = staging / task_id
            shutil.rmtree(d, ignore_errors=True)
            (d / "tests").mkdir(parents=True)
            (d / "refs").mkdir()
            (d / "tests" / "test_app.py").write_text(files["tests/test_app.py"])
            refs = sorted(k for k in files if k.startswith("refs/"))
            for k in refs:
                (d / k).write_text(files[k])
            n, _ = count_marked_tests(files["tests/test_app.py"])
            meta = json.loads(files["task.json"])
            (d / "task.json").write_text(json.dumps({"id": task_id, "domain": req["domain"], "family": req["family"],
                                                     "blind": meta["blind"].strip(), "n_tests": n}, indent=1))
            raws = _run(d, [files[k] for k in refs])
            for k, raw in zip(refs, raws):
                if not _ok(raw, n):
                    probs.append(f"reference {k} does not pass all {n} tests ({raw.get('error') or 'failures'})")
                    tail = tail or (raw.get("log") or "")[-1500:]
        log.append({"task": task_id, "attempt": attempt, "problems": probs})
        if not probs:
            dest = GENERAL_DIR / task_id
            GENERAL_DIR.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(dest, ignore_errors=True)
            shutil.move(str(staging / task_id), dest)
            return dest
        prompt = (req["prompt"] + "\n\nYour previous answer:\n" + r["text"] + "\n\nIt failed these checks:\n- " +
                  "\n- ".join(probs) + (f"\n\npytest output:\n{tail}" if tail else "") +
                  "\nReturn ALL files again, corrected, in the same format.")
    return None


def user_prompt(task_dir: Path) -> str:
    meta = json.loads((task_dir / "task.json").read_text())
    return meta["blind"].strip() + harness.FORMAT_SUFFIX


def keep(cands: list[tuple[str, str, str, str]]) -> list[dict]:
    """cands: (task_dir, completion_text, finish, model). Returns real-code-format rows for passing ones."""
    rows = []
    by_task: dict[str, list] = {}
    for c in cands:
        by_task.setdefault(c[0], []).append(c)
    for d, cs in by_task.items():
        d = Path(d)
        n = json.loads((d / "task.json").read_text())["n_tests"]
        codes = [(c, harness.extract_code(c[1])) for c in cs if c[2] != "length"]
        codes = [(c, code) for c, code in codes if code and not P.FORBIDDEN_CODE.search(code)]
        if not codes:
            continue
        for (c, code), raw in zip(codes, _run(d, [code for _, code in codes])):
            if not _ok(raw, n):
                continue
            prompt = user_prompt(d)
            rows.append({"id": f"gen:{d.name}:{hashlib.sha256(code.encode()).hexdigest()[:10]}",
                         "repo": "generated/batch4-general", "commit": "", "license": "own (generated, test-verified)",
                         "language": "python", "path": "app.py", "model": c[3],
                         "messages": [{"role": "user", "content": prompt},
                                      {"role": "assistant", "content": "```python\n" + code.rstrip() + "\n```"}]})
    return rows
