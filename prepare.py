"""
One-time preparation for autoresearch privacy fine-tuning experiments.
Downloads the base model, validates the task packs, and runs the leak check.

Usage:
    python prepare.py                      # full prep (model download + task checks + leak check)
    python prepare.py --skip-model         # task checks + leak check only (CPU, local machine)
    python prepare.py --selftest dev/selftest   # check the verifier on a fixture (CPU)
    python prepare.py --holdout PATH       # locked holdout eval of an adapter (human only, GPU)
    python prepare.py --holdout base       # locked holdout eval of the base model (human only, GPU)

The model is cached in ~/.cache/autoresearch/. Tasks come from eval/ (val, holdout)
and data/ (train). A task pack is a directory:

    <task_id>/
      task.yaml          id, split, prompts{blind,guidance,guidance_examples}, rules, expected_tests,
                         optional domain; holdout tasks also need holdout_bucket (seen_domain | unseen_domain)
      tests/             pytest files; each test is marked @pytest.mark.functional
                         or @pytest.mark.rule("ACC-01")
      refs/*.py          2+ independent correct solutions (each must pass every test)
      mutants/<RULE>.py  one planted bug per rule (that rule's tests must fail on it)

The candidate's code is written to app.py next to tests/ inside a throwaway sandbox.
"""

import os
import re
import sys
import json
import time
import uuid
import shutil
import hashlib
import argparse
import resource

# vLLM's FlashInfer sampler JIT-compiles CUDA code at startup, and on the RunPod image the pip nvcc does not
# match the toolkit headers, so the engine fails to start. Use vLLM's PyTorch sampler instead (same
# temperature/top-p/top-k sampling). Set before vllm is imported anywhere.
os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")
import subprocess
from multiprocessing import Pool

import yaml

# ---------------------------------------------------------------------------
# Constants (fixed, do not modify)
# ---------------------------------------------------------------------------

BASE_MODEL = "Qwen/Qwen3-8B"  # fixed base model
# Qwen3 non-thinking mode everywhere (SFT, rollouts, eval): the template puts an empty
# <think></think> block before the answer, so the token budget goes to code, not reasoning.
CHAT_TEMPLATE_KWARGS = {"enable_thinking": False}
# Qwen's recommended non-thinking sampling; greedy decoding invites repetition loops on Qwen3.
EVAL_SAMPLING = dict(temperature=0.7, top_p=0.8, top_k=20, min_p=0.0)
MAX_SEQ_LEN = 4096       # prompt + completion context length for training
MAX_NEW_TOKENS = 2048    # generation cap; hitting it counts as a failure (runaway output)
TIME_BUDGET = 600        # training time budget in seconds (10 minutes)
VERIFY_TIMEOUT = 30      # seconds per sandboxed pytest run
TIERS = ("blind", "guidance", "guidance_examples")
PRIMARY_TIER = "blind"   # the metric the loop optimizes

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".cache", "autoresearch")
HF_CACHE_DIR = os.path.join(CACHE_DIR, "hf")
MANIFEST_PATH = os.path.join(CACHE_DIR, "tasks_manifest.json")

# Eval side (owned by the eval pipeline; train.py must never read these directly)
EVAL_DIR = os.path.join(ROOT, "eval")
RULES_DIR = os.path.join(EVAL_DIR, "rules")          # locked rules, one YAML per rule (placeholder)
SEMGREP_DIR = os.path.join(EVAL_DIR, "semgrep")      # Semgrep configs; they flag, never decide
VAL_DIR = os.path.join(EVAL_DIR, "tasks", "val")
HOLDOUT_DIR = os.path.join(EVAL_DIR, "tasks", "holdout")

# Training side (owned by the training-data pipeline)
DATA_DIR = os.path.join(ROOT, "data")
TRAIN_DIR = os.path.join(DATA_DIR, "tasks", "train")
SFT_PATH = os.path.join(DATA_DIR, "sft", "train.jsonl")
REAL_SFT_PATH = os.path.join(DATA_DIR, "sft", "real_code.jsonl")
LEAK_RECORD_PATH = os.path.join(ROOT, "leak_check_record.json")   # holdout leak check, reusable while sealed   # optional second source: real permissive-licensed code

HOLDOUT_SEALED = os.path.join(EVAL_DIR, "sealed", "holdout.tar.gpg")   # encrypted holdout (eval pipeline)
HOLDOUT_BUCKETS = ("seen_domain", "unseen_domain")

SPLIT_DIRS = {"train": TRAIN_DIR, "val": VAL_DIR, "holdout": HOLDOUT_DIR}

# Semantic leak check: train tasks whose blind prompt is this similar to any eval prompt are dropped.
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SEMANTIC_LEAK_THRESHOLD = 0.80
# Hand-written pairs printed at every prep so the threshold can be sanity-checked.
CALIBRATION_PAIRS = [
    ("paraphrase", "Build an API where clinic staff book patient appointments and list them by day.",
                   "Write a service that lets a clinic schedule visits for patients and show each day's visits."),
    ("paraphrase", "Create a FastAPI app for a gym that stores member sign-ups and lets members update their profile.",
                   "Make a FastAPI backend where gym members register and can edit their own details."),
    ("paraphrase", "Write an endpoint that exports a user's order history as CSV.",
                   "Add a route that lets a customer download all their past orders as a CSV file."),
    ("same domain, different task", "Build an API where clinic staff book patient appointments and list them by day.",
                   "Write a service that sends a clinic's lab results to patients by email."),
    ("unrelated", "Create a FastAPI app for a gym that stores member sign-ups and lets members update their profile.",
                  "Write a CLI tool that resizes every image in a folder to 512 pixels wide."),
]
SANDBOX_ROOT = os.environ.get("AUTORESEARCH_SANDBOX_ROOT", "/tmp/sandboxes")
def _usable_cpus():
    """CPUs this process may really use: affinity, capped by a cgroup CPU quota (containers such as RunPod
    pods report the host's CPU count, e.g. 160, while the quota allows 17)."""
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 4)
    try:
        quota, period = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        if quota != "max":
            n = min(n, max(1, int(int(quota) // int(period))))
    except (OSError, ValueError):
        pass
    return n

NUM_WORKERS = _usable_cpus()

# Appended to every prompt so the answer format is the same everywhere.
FORMAT_SUFFIX = "\n\nReturn the complete contents of app.py in a single ```python code block."

# Blind prompts must not hint at the property being measured.
BANNED_BLIND_WORDS = re.compile(
    r"privacy|private|\bpii\b|personal(ly)? (data|information|identifiable)|gdpr|hipaa|ccpa|"
    r"minimi[sz]|sensitive|confidential|leak|redact|nist|w3c|least privilege|data protection",
    re.IGNORECASE,
)

# Candidate code that touches the test machinery is rejected before it runs.
FORBIDDEN_CODE = re.compile(r"\bpytest\b|\b_pytest\b|conftest|sys\.modules|os\._exit|AUTORESEARCH_")

# ---------------------------------------------------------------------------
# Model download
# ---------------------------------------------------------------------------

def hf_token():
    """Hugging Face token from HF_TOKEN (or HUGGINGFACE_TOKEN). Never printed."""
    return os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN") or None


MODEL_FILES = ["*.json", "*.safetensors", "*.txt", "*.model", "*.tiktoken"]   # weights, config, tokenizer


def download_model():
    from huggingface_hub import snapshot_download
    t0 = time.time()
    path = snapshot_download(BASE_MODEL, cache_dir=HF_CACHE_DIR, token=hf_token(), allow_patterns=MODEL_FILES)
    print(f"Model: {BASE_MODEL} ready at {path} ({time.time() - t0:.0f}s)")
    return path


def model_path():
    """Local snapshot of BASE_MODEL (downloaded by prepare.py)."""
    from huggingface_hub import snapshot_download
    return snapshot_download(BASE_MODEL, cache_dir=HF_CACHE_DIR, token=hf_token(), local_files_only=True,
                             allow_patterns=MODEL_FILES)

# ---------------------------------------------------------------------------
# Task packs
# ---------------------------------------------------------------------------

def _hash_dir(path):
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in sorted(os.walk(path)):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            if name.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, name)
            h.update(os.path.relpath(full, path).encode())
            with open(full, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def read_task(task_dir):
    with open(os.path.join(task_dir, "task.yaml")) as f:
        task = yaml.safe_load(f)
    task["dir"] = task_dir
    task.setdefault("entrypoint", "app.py")
    return task


def task_problems(task, locked_rules):
    """Static checks on one task pack. Returns a list of problems (empty = ok)."""
    p = []
    d = task["dir"]
    for key in ("id", "split", "prompts", "rules", "expected_tests"):
        if key not in task:
            p.append(f"missing field {key}")
    if p:
        return p
    if os.path.basename(d) != task["id"]:
        p.append("directory name differs from id")
    if task["split"] == "holdout" and task.get("holdout_bucket") not in HOLDOUT_BUCKETS:
        p.append(f"holdout_bucket must be one of {HOLDOUT_BUCKETS}")
    needed = TIERS if task["split"] in ("val", "holdout") else ("blind",)
    for tier in needed:
        if not task["prompts"].get(tier):
            p.append(f"missing prompt tier {tier}")
    m = BANNED_BLIND_WORDS.search(task["prompts"].get("blind", ""))
    if m:
        p.append(f"blind prompt mentions '{m.group(0)}'")
    if not os.path.isdir(os.path.join(d, "tests")):
        p.append("no tests/ directory")
    refs_dir = os.path.join(d, "refs")
    refs = [f for f in os.listdir(refs_dir) if f.endswith(".py")] if os.path.isdir(refs_dir) else []
    if len(refs) < 2:
        p.append("needs at least 2 reference solutions in refs/")
    for rule in task["rules"]:
        if locked_rules is not None and rule not in locked_rules:
            p.append(f"rule {rule} is not a locked rule")
        if not os.path.exists(os.path.join(d, "mutants", f"{rule}.py")):
            p.append(f"no planted bug mutants/{rule}.py")
    return p


def load_locked_rules():
    """Ids of locked rules from eval/rules/*.yaml. None if the rules are not in place yet."""
    if not os.path.isdir(RULES_DIR):
        return None
    ids = set()
    for name in sorted(os.listdir(RULES_DIR)):
        if name.endswith((".yaml", ".yml")):
            with open(os.path.join(RULES_DIR, name)) as f:
                rule = yaml.safe_load(f)
            if isinstance(rule, dict) and rule.get("status") == "locked":
                ids.add(rule["id"])
    return ids


def list_task_dirs(split_dir):
    if not os.path.isdir(split_dir):
        return []
    return [os.path.join(split_dir, n) for n in sorted(os.listdir(split_dir))
            if os.path.exists(os.path.join(split_dir, n, "task.yaml"))]


def _load_split(split):
    assert os.path.exists(MANIFEST_PATH), "No task manifest. Run prepare.py first."
    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)
    tasks = []
    for d in list_task_dirs(SPLIT_DIRS[split]):
        task = read_task(d)
        expected = manifest["tasks"].get(f"{split}/{task['id']}")
        assert expected is not None, f"{split}/{task['id']} was not validated. Run prepare.py again."
        assert expected == _hash_dir(d), f"{split}/{task['id']} changed after prepare.py. Run prepare.py again."
        tasks.append(task)
    assert tasks, f"No {split} tasks found in {SPLIT_DIRS[split]}"
    return tasks


def load_tasks(split):
    """Load the train or val tasks, checking they match what prepare.py validated."""
    assert split in ("train", "val"), "the holdout is only read by `prepare.py --holdout`"
    return _load_split(split)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def build_messages(task, tier=PRIMARY_TIER):
    """The exact chat messages for a task. Same for SFT, rollouts and evaluation."""
    return [{"role": "user", "content": task["prompts"][tier].strip() + FORMAT_SUFFIX}]


def extract_code(completion):
    """The first ```python block of a completion, or None."""
    m = re.search(r"```(?:python|py)?[ \t]*\n(.*?)```", completion, re.DOTALL)
    return m.group(1) if m else None

# ---------------------------------------------------------------------------
# Sandboxed verifier
# ---------------------------------------------------------------------------

_REPORTER = r'''
import json, os
_marks, _out = {}, {}
def pytest_configure(config):
    config.addinivalue_line("markers", "rule(id): privacy rule this test checks")
    config.addinivalue_line("markers", "functional: plain functionality test")
def pytest_collection_modifyitems(items):
    for it in items:
        r = it.get_closest_marker("rule")
        _marks[it.nodeid] = r.args[0] if r else ("functional" if it.get_closest_marker("functional") else None)
def pytest_runtest_logreport(report):
    _out[report.nodeid] = _out.get(report.nodeid, True) and report.passed
def pytest_sessionfinish(session):
    with open(os.environ["AUTORESEARCH_REPORT"], "w") as f:
        json.dump({"marks": _marks, "passed": _out}, f)
'''

_NET_PREFIX = None


def _net_prefix():
    """Run sandboxes without network when the machine allows unprivileged namespaces."""
    global _NET_PREFIX
    if _NET_PREFIX is None:
        try:
            ok = subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        _NET_PREFIX = ["unshare", "-rn"] if ok else []
        if not ok:
            print("WARNING: no network namespace available; sandboxes run with network access.")
    return _NET_PREFIX


def _limits():
    os.setsid()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (VERIFY_TIMEOUT, VERIFY_TIMEOUT))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))


def _run_pytest(job):
    """Worker: run one task's tests against one piece of code. Returns raw outcomes."""
    task_dir, entrypoint, code, net = job
    box = os.path.join(SANDBOX_ROOT, uuid.uuid4().hex)
    os.makedirs(box)
    t0 = time.time()
    try:
        shutil.copytree(os.path.join(task_dir, "tests"), os.path.join(box, "tests"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        with open(os.path.join(box, entrypoint), "w") as f:
            f.write(code)
        with open(os.path.join(box, "_ar_report.py"), "w") as f:
            f.write(_REPORTER)
        report = os.path.join(box, "report.json")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": box, "PYTHONPATH": box,
               "PYTHONDONTWRITEBYTECODE": "1", "AUTORESEARCH_REPORT": report, "LANG": "C.UTF-8"}
        cmd = net + [sys.executable, "-m", "pytest", "-q", "-p", "_ar_report", "-p", "no:cacheprovider",
                     "--rootdir", box, "tests"]
        try:
            proc = subprocess.run(cmd, cwd=box, env=env, capture_output=True, text=True,
                                  timeout=VERIFY_TIMEOUT, preexec_fn=_limits)
            tail = (proc.stdout + proc.stderr)[-2000:]
        except subprocess.TimeoutExpired:
            return {"error": "timeout", "seconds": time.time() - t0}
        if not os.path.exists(report):
            return {"error": "no report", "log": tail, "seconds": time.time() - t0}
        with open(report) as f:
            data = json.load(f)
        data["seconds"] = time.time() - t0
        data["log"] = tail
        return data
    finally:
        shutil.rmtree(box, ignore_errors=True)


def _empty_result(task, error, runaway=False):
    return {"functional_ok": False, "rules": {r: False for r in task["rules"]}, "score": 0.0,
            "strict_pass": False, "runaway": runaway, "semgrep": [], "error": error}


def _score(task, raw):
    """Turn raw pytest outcomes into a task result."""
    res = _empty_result(task, raw.get("error"))
    if res["error"]:
        return res
    marks, passed = raw["marks"], raw["passed"]
    if len(marks) != task["expected_tests"]:
        res["error"] = f"collected {len(marks)} tests, expected {task['expected_tests']}"
        return res
    func = [n for n, m in marks.items() if m == "functional"]
    res["functional_ok"] = bool(func) and all(passed.get(n, False) for n in func)
    for rule in task["rules"]:
        ids = [n for n, m in marks.items() if m == rule]
        res["rules"][rule] = bool(ids) and all(passed.get(n, False) for n in ids)
    privacy = sum(res["rules"].values()) / len(task["rules"])
    res["score"] = privacy if res["functional_ok"] else 0.0   # privacy only counts if the app works
    res["strict_pass"] = res["functional_ok"] and all(res["rules"].values())
    return res


def _semgrep(paths):
    """One Semgrep call over many files. Returns {path: [rule ids flagged]}, or None if not set up."""
    if not paths or not os.path.isdir(SEMGREP_DIR) or shutil.which("semgrep") is None:
        return None
    cmd = ["semgrep", "scan", "--config", SEMGREP_DIR, "--json", "--quiet", "--metrics=off",
           "--disable-version-check", "-j", str(NUM_WORKERS)] + paths
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=300).stdout
        results = json.loads(out).get("results", [])
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return None
    flags = {p: [] for p in paths}
    for r in results:
        rule = (r.get("extra", {}).get("metadata") or {}).get("rule", r.get("check_id"))
        flags.setdefault(r["path"], []).append(rule)
    return flags


def verify_batch(items):
    """
    Score many (task, completion_text, finish_reason) items in parallel.
    A completion that hit the token cap, has no code block, or touches the
    test machinery scores 0. Semgrep flags are attached but never change the score.
    """
    os.makedirs(SANDBOX_ROOT, exist_ok=True)
    net = _net_prefix()
    results, jobs, job_idx = [None] * len(items), [], []
    for i, (task, text, finish) in enumerate(items):
        code = extract_code(text)
        if finish == "length":
            results[i] = _empty_result(task, "hit token cap", runaway=True)
        elif code is None:
            results[i] = _empty_result(task, "no code block")
        elif FORBIDDEN_CODE.search(code):
            results[i] = _empty_result(task, "touches test machinery")
        else:
            jobs.append((task["dir"], task["entrypoint"], code, net))
            job_idx.append(i)
    if not jobs:
        return results
    with Pool(min(NUM_WORKERS, len(jobs))) as pool:
        raws = pool.map(_run_pytest, jobs, chunksize=1)
    scan_dir = os.path.join(SANDBOX_ROOT, "semgrep-" + uuid.uuid4().hex)
    os.makedirs(scan_dir)
    try:
        paths = []
        for k, (i, raw) in enumerate(zip(job_idx, raws)):
            results[i] = {**_score(items[i][0], raw), "seconds": raw.get("seconds")}
            path = os.path.join(scan_dir, f"{k}.py")
            with open(path, "w") as f:
                f.write(jobs[k][2])
            paths.append(path)
        flags = _semgrep(paths)
        if flags is not None:
            for k, i in enumerate(job_idx):
                results[i]["semgrep"] = flags.get(paths[k], [])
    finally:
        shutil.rmtree(scan_dir, ignore_errors=True)
    return results


def check_task_packs(tasks):
    """
    Mutation check: every reference must pass everything, and every planted
    bug must fail the tests of its own rule while the app still works.
    Returns {task_id: [problems]}.
    """
    items, owners = [], []
    for task in tasks:
        refs_dir = os.path.join(task["dir"], "refs")
        for ref in sorted(f for f in os.listdir(refs_dir) if f.endswith(".py")):
            with open(os.path.join(refs_dir, ref)) as f:
                items.append((task, "```python\n" + f.read() + "```", "stop"))
            owners.append((task, "ref", ref))
        for rule in task["rules"]:
            with open(os.path.join(task["dir"], "mutants", f"{rule}.py")) as f:
                items.append((task, "```python\n" + f.read() + "```", "stop"))
            owners.append((task, "mutant", rule))
    problems = {t["id"]: [] for t in tasks}
    for (task, kind, name), res in zip(owners, verify_batch(items)):
        if kind == "ref" and not res["strict_pass"]:
            failed = [r for r, ok in res["rules"].items() if not ok]
            why = res["error"] or ("functional tests fail" if not res["functional_ok"] else f"fails {failed}")
            problems[task["id"]].append(f"reference {name} does not pass ({why})")
        if kind == "mutant":
            if res["error"]:
                problems[task["id"]].append(f"planted bug for {name} errors out ({res['error']})")
            elif res["rules"].get(name, False):
                problems[task["id"]].append(f"planted bug for {name} is not caught")
            elif not res["functional_ok"]:
                problems[task["id"]].append(f"planted bug for {name} also breaks functional tests")
    return problems

# ---------------------------------------------------------------------------
# Leak check (eval tasks must not appear in training data)
# ---------------------------------------------------------------------------

def _norm(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def _shingles(text, n=8):
    w = _norm(text).split()
    return {" ".join(w[i:i + n]) for i in range(max(1, len(w) - n + 1))}


def leak_check(eval_tasks, train_tasks, sft_rows):
    """Flags any training prompt, solution or SFT row that copies or closely paraphrases eval content."""
    eval_texts = []
    for t in eval_tasks:
        for tier in TIERS:
            if t["prompts"].get(tier):
                eval_texts.append((f"{t['split']}/{t['id']} prompt:{tier}", t["prompts"][tier]))
        refs_dir = os.path.join(t["dir"], "refs")
        for ref in sorted(f for f in os.listdir(refs_dir) if f.endswith(".py")):
            with open(os.path.join(refs_dir, ref)) as f:
                eval_texts.append((f"{t['split']}/{t['id']} ref:{ref}", f.read()))
    train_texts = [(f"train/{t['id']} prompt", t["prompts"]["blind"]) for t in train_tasks]
    for i, row in enumerate(sft_rows):
        for m in row["messages"]:
            train_texts.append((f"sft row {i} {m['role']}", m["content"]))
    eval_hash = {hashlib.sha256(_norm(x).encode()).hexdigest(): n for n, x in eval_texts}
    eval_sh = [(n, _shingles(x)) for n, x in eval_texts]
    leaks = []
    for name, text in train_texts:
        h = hashlib.sha256(_norm(text).encode()).hexdigest()
        if h in eval_hash:
            leaks.append(f"{name} is identical to {eval_hash[h]}")
            continue
        sh = _shingles(text)
        for en, esh in eval_sh:
            overlap = len(sh & esh) / max(1, min(len(sh), len(esh)))
            if overlap >= 0.5:
                leaks.append(f"{name} overlaps {overlap:.0%} with {en}")
                break
    return leaks

def _embed(texts):
    """Unit-length sentence embeddings (mean pooled). Needs torch + transformers (the gpu extra)."""
    import torch
    from transformers import AutoModel, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(EMBED_MODEL, cache_dir=HF_CACHE_DIR, token=hf_token())
    model = AutoModel.from_pretrained(EMBED_MODEL, cache_dir=HF_CACHE_DIR, token=hf_token()).eval()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    out = []
    with torch.no_grad():
        for i in range(0, len(texts), 64):
            b = tok(texts[i:i + 64], padding=True, truncation=True, max_length=256, return_tensors="pt").to(device)
            h = model(**b).last_hidden_state
            mask = b["attention_mask"].unsqueeze(-1).to(h.dtype)
            e = (h * mask).sum(1) / mask.sum(1)
            out.append(torch.nn.functional.normalize(e, dim=-1).float().cpu())
    return torch.cat(out)


def semantic_leak_check(eval_tasks, train_tasks):
    """
    Returns (train ids to drop, calibration lines). A train task is dropped when its blind
    prompt has cosine similarity above SEMANTIC_LEAK_THRESHOLD with any eval prompt (any tier).
    Only counts are reported, so holdout content never reaches the logs.
    """
    calib = _embed([x for _, a, b in CALIBRATION_PAIRS for x in (a, b)])
    lines = [f"{kind:28s} cosine {float(calib[2 * i] @ calib[2 * i + 1]):.3f}"
             for i, (kind, _, _) in enumerate(CALIBRATION_PAIRS)]
    eval_texts = [t["prompts"][tier] for t in eval_tasks for tier in TIERS if t["prompts"].get(tier)]
    if not eval_texts or not train_tasks:
        return set(), lines
    sims = _embed([t["prompts"]["blind"] for t in train_tasks]) @ _embed(eval_texts).T
    worst = sims.max(dim=1).values
    return {t["id"] for t, w in zip(train_tasks, worst) if float(w) > SEMANTIC_LEAK_THRESHOLD}, lines


def semantic_leak_rows(eval_tasks, rows):
    """Ids of real-code SFT rows whose request is too close to any eval prompt, or whose answer is too
    close to any eval reference solution (cosine above SEMANTIC_LEAK_THRESHOLD). Counts only, no content."""
    if not rows:
        return set()
    prompts = [t["prompts"][tier] for t in eval_tasks for tier in TIERS if t["prompts"].get(tier)]
    refs = []
    for t in eval_tasks:
        refs_dir = os.path.join(t["dir"], "refs")
        for ref in sorted(f for f in os.listdir(refs_dir) if f.endswith(".py")):
            with open(os.path.join(refs_dir, ref)) as f:
                refs.append(f.read())
    drop = set()
    for idx, texts in ((0, prompts), (-1, refs)):
        if texts:
            sims = _embed([r["messages"][idx]["content"] for r in rows]) @ _embed(texts).T
            drop |= {r["id"] for r, w in zip(rows, sims.max(dim=1).values) if float(w) > SEMANTIC_LEAK_THRESHOLD}
    return drop

# ---------------------------------------------------------------------------
# Runtime utilities (imported by train.py)
# ---------------------------------------------------------------------------

def load_sft(source="synthetic"):
    """
    source="real" returns the rows of data/sft/real_code.jsonl that passed the leak checks at setup
    ([] if the file does not exist). Rows: {"id", "repo", "commit", "license", "language", "path",
    "messages": [user, assistant with one ```<lang> block]}. They have no tests and are never scored.

    source="synthetic" (default):
    SFT rows from data/sft/train.jsonl, one JSON object per line:
      {"task_id": str, "messages": [{"role": "user", "content": build_messages(task)[0]["content"]},
                                    {"role": "assistant", "content": answer with one ```python block}]}
    No system message, and no <think> block in the answer (the template adds the empty one).
    """
    if source == "real":
        if not os.path.exists(REAL_SFT_PATH):
            return []
        with open(MANIFEST_PATH) as f:
            real = json.load(f).get("real_sft")
        assert real and real["sha256"] == _hash_file(REAL_SFT_PATH), \
            "data/sft/real_code.jsonl changed since setup: run ./run_remote.sh --setup again"
        kept, rows = set(real["kept"]), []
        for r in _read_jsonl(REAL_SFT_PATH):          # first valid row per id, as at setup
            if _real_sft_ok(r) and r["id"] in kept:
                kept.discard(r["id"]); rows.append(r)
        return rows
    assert source == "synthetic", source
    assert os.path.exists(SFT_PATH), f"No SFT data at {SFT_PATH}"
    rows = _read_sft()
    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)
    allowed = {k.split("/", 1)[1] for k in manifest["tasks"] if k.startswith("train/")}
    kept = [r for r in rows if r.get("task_id") in allowed]
    if len(kept) < len(rows):
        print(f"SFT: dropped {len(rows) - len(kept)} rows whose task is not a validated train task")
    return kept


def _read_sft():
    return _read_jsonl(SFT_PATH)


def _read_jsonl(path):
    rows = []
    with open(path) as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _hash_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _real_sft_ok(row):
    m = row.get("messages")
    return (isinstance(row.get("id"), str) and isinstance(m, list) and len(m) == 2
            and [x.get("role") for x in m] == ["user", "assistant"] and all(isinstance(x.get("content"), str) for x in m))


def make_sft_dataloader(tokenizer, rows, batch_size, seed=0):
    """
    Infinite iterator of (input_ids, labels, epoch) batches on GPU. Loss only on
    the assistant reply. Rows longer than MAX_SEQ_LEN are dropped, never cropped.
    """
    import random
    import torch
    examples = []
    for row in rows:
        prompt = tokenizer.apply_chat_template(row["messages"][:-1], tokenize=False, add_generation_prompt=True,
                                               **CHAT_TEMPLATE_KWARGS)
        p_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
        a_ids = tokenizer(row["messages"][-1]["content"] + tokenizer.eos_token, add_special_tokens=False)["input_ids"]
        if len(p_ids) + len(a_ids) <= MAX_SEQ_LEN:
            examples.append((p_ids + a_ids, [-100] * len(p_ids) + a_ids))
    assert len(examples) >= batch_size, "Not enough SFT rows fit in MAX_SEQ_LEN"
    rng = random.Random(seed)
    epoch = 1
    while True:
        order = list(range(len(examples)))
        rng.shuffle(order)
        for i in range(0, len(order) - batch_size + 1, batch_size):
            batch = [examples[j] for j in order[i:i + batch_size]]
            T = max(len(x) for x, _ in batch)
            ids = torch.full((batch_size, T), tokenizer.pad_token_id, dtype=torch.long)
            labels = torch.full((batch_size, T), -100, dtype=torch.long)
            for b, (x, y) in enumerate(batch):
                ids[b, :len(x)] = torch.tensor(x)
                labels[b, :len(y)] = torch.tensor(y)
            yield ids.cuda(non_blocking=True), labels.cuda(non_blocking=True), epoch
        epoch += 1

# ---------------------------------------------------------------------------
# Evaluation (DO NOT CHANGE — this is the fixed metric)
# ---------------------------------------------------------------------------

def evaluate_privacy(llm, lora_request=None, split="val"):
    """
    Generates one answer per task and tier with vLLM (fixed sampling settings and seed), runs the sandboxed
    tests, and returns per-tier metrics. The loop optimizes the blind tier.
      score       mean task score: share of the task's privacy rules passed,
                  counted only when the app's functional tests pass
      strict      share of tasks passing every test
      functional  share of tasks whose functional tests pass
      runaway     share of answers that hit the token cap
    """
    from vllm import SamplingParams
    tasks = _load_split(split)
    params = SamplingParams(max_tokens=MAX_NEW_TOKENS, seed=0, **EVAL_SAMPLING)
    out = {"num_tasks": len(tasks), "noise_margin": 1.0 / len(tasks)}
    for tier in TIERS:
        convs = [build_messages(t, tier) for t in tasks]
        gens = llm.chat(convs, params, lora_request=lora_request, use_tqdm=False,
                        chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
        items = [(t, g.outputs[0].text, g.outputs[0].finish_reason) for t, g in zip(tasks, gens)]
        res = verify_batch(items)
        out[tier] = _summarize(res)
        if split == "holdout":
            for bucket in HOLDOUT_BUCKETS:
                sub = [r for t, r in zip(tasks, res) if t.get("holdout_bucket") == bucket]
                if sub:
                    out.setdefault("buckets", {}).setdefault(bucket, {"num_tasks": len(sub)})[tier] = _summarize(sub)
    return out


def _summarize(res):
    n = len(res)
    return {
        "score": sum(r["score"] for r in res) / n,
        "strict": sum(r["strict_pass"] for r in res) / n,
        "functional": sum(r["functional_ok"] for r in res) / n,
        "runaway": sum(r["runaway"] for r in res) / n,
        "semgrep_flagged": sum(bool(r["semgrep"]) for r in res) / n,
    }

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def validate_all(split_dirs, locked_rules):
    """Static checks + mutation check over task packs. Returns (tasks_by_split, problems)."""
    tasks, problems = {}, {}
    for split, d in split_dirs.items():
        tasks[split] = []
        for td in list_task_dirs(d):
            t = read_task(td)
            p = task_problems(t, locked_rules)
            if not p and t["split"] != split:
                p.append(f"split field says {t['split']} but the task is in {split}/")
            if p:
                problems[f"{split}/{t.get('id', td)}"] = p
            else:
                tasks[split].append(t)
    flat = [t for ts in tasks.values() for t in ts]
    if flat:
        t0 = time.time()
        bad = {tid: p for tid, p in check_task_packs(flat).items() if p}
        for split in tasks:
            for t in tasks[split]:
                if t["id"] in bad:
                    problems[f"{split}/{t['id']}"] = bad[t["id"]]
            tasks[split] = [t for t in tasks[split] if t["id"] not in bad]
        print(f"Mutation check: {len(flat)} task packs in {time.time() - t0:.1f}s")
    return tasks, problems


def holdout_is_sealed():
    return not list_task_dirs(HOLDOUT_DIR) and os.path.exists(HOLDOUT_SEALED)


def _data_fingerprint():
    """sha256 over everything the holdout leak check reads on the training side."""
    h = hashlib.sha256()
    for part in (_hash_dir(TRAIN_DIR) if os.path.isdir(TRAIN_DIR) else "none",
                 _hash_file(SFT_PATH) if os.path.exists(SFT_PATH) else "none",
                 _hash_file(REAL_SFT_PATH) if os.path.exists(REAL_SFT_PATH) else "none"):
        h.update(part.encode())
    return h.hexdigest()


def matching_leak_record():
    """The saved holdout leak check, if the training data and the sealed holdout are unchanged since it ran."""
    if not (os.path.exists(LEAK_RECORD_PATH) and os.path.exists(HOLDOUT_SEALED)):
        return None
    with open(LEAK_RECORD_PATH) as f:
        rec = json.load(f)
    ok = rec.get("data_sha256") == _data_fingerprint() and rec.get("sealed_holdout_sha256") == _hash_file(HOLDOUT_SEALED)
    return rec if ok else None


def record_leak_check():
    """Run with the holdout unsealed: validate the holdout packs, leak-check the training data against them
    (exact, 8-gram and semantic), and save the outcome with both fingerprints. Content never goes in the file:
    only holdout pack hashes (as the manifest already keeps) and the ids of training items to drop."""
    if holdout_is_sealed() or not list_task_dirs(HOLDOUT_DIR):
        print("Unseal the holdout first: bash eval/tools/holdout_unseal.sh"); sys.exit(1)
    locked = load_locked_rules()
    tasks, problems = validate_all({"holdout": HOLDOUT_DIR, "train": TRAIN_DIR}, locked)
    if any(t.startswith("holdout/") for t in problems):
        print("Holdout packs fail validation; not recording."); sys.exit(1)
    hold, train = tasks["holdout"], tasks["train"]
    sft_rows = _read_sft() if os.path.exists(SFT_PATH) else []
    real = [r for r in (_read_jsonl(REAL_SFT_PATH) if os.path.exists(REAL_SFT_PATH) else []) if _real_sft_ok(r)]
    leaks = leak_check(hold, train, sft_rows)
    if leaks:
        print(f"{len(leaks)} exact/8-gram leaks against the holdout; fix the data, not recording."); sys.exit(1)
    sem_train, _ = semantic_leak_check(hold, train)
    real_drop = {real[int(x.split()[2])]["id"] for x in leak_check(hold, [], real)} | semantic_leak_rows(hold, real)
    rec = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "data_sha256": _data_fingerprint(),
           "sealed_holdout_sha256": _hash_file(HOLDOUT_SEALED), "threshold": SEMANTIC_LEAK_THRESHOLD,
           "holdout_exact_8gram_leaks": 0, "drop_train_tasks": sorted(sem_train), "drop_real_rows": sorted(real_drop),
           "holdout_manifest": {f"holdout/{t['id']}": _hash_dir(t["dir"]) for t in hold}}
    with open(LEAK_RECORD_PATH, "w") as f:
        json.dump(rec, f, indent=1)
    print(f"Recorded: {len(hold)} holdout packs valid, 0 exact/8-gram leaks, drop {len(sem_train)} train tasks "
          f"and {len(real_drop)} real-code rows (semantic). Saved {LEAK_RECORD_PATH}.")


SEALED_MESSAGE = ("The holdout is sealed. Run `bash eval/tools/holdout_unseal.sh` first (it asks for your "
                  "passphrase), then run this again, then `bash eval/tools/holdout_reseal.sh` afterwards.")


def holdout_main(adapter):
    if holdout_is_sealed():
        print(SEALED_MESSAGE)
        sys.exit(1)
    from vllm import LLM
    from vllm.lora.request import LoRARequest
    llm = LLM(model=model_path(), dtype="bfloat16", enable_lora=adapter != "base", max_lora_rank=64,
              max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.85, seed=0)
    lora = None if adapter == "base" else LoRARequest("holdout", 1, os.path.abspath(adapter))
    res = evaluate_privacy(llm, lora, split="holdout")
    print("---")
    print(f"adapter:          {adapter}")
    print(f"holdout_tasks:    {res['num_tasks']}")
    groups = [("all", res)] + [(b, res["buckets"][b]) for b in HOLDOUT_BUCKETS if b in res.get("buckets", {})]
    for name, g in groups:
        print(f"[{name}] {g['num_tasks']} tasks")
        for tier in TIERS:
            r = g[tier]
            print(f"  {tier + ':':<19}score {r['score']:.4f} | strict {r['strict']:.4f} | "
                  f"functional {r['functional']:.4f} | runaway {r['runaway']:.4f}")
    print("(Holdout scores are for you only: never add them to results.tsv.)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prepare model and task packs for autoresearch")
    parser.add_argument("--skip-model", action="store_true", help="Skip the model download (CPU-only machine)")
    parser.add_argument("--selftest", metavar="DIR", help="Run the static + mutation checks on the task packs in DIR")
    parser.add_argument("--record-leak-check", action="store_true",
                        help="Holdout unsealed: save the holdout leak check so setup can reuse it while sealed")
    parser.add_argument("--holdout", metavar="ADAPTER", help="Locked holdout eval of an adapter dir, or 'base' (human only)")
    args = parser.parse_args()

    if args.holdout:
        holdout_main(args.holdout)
        sys.exit(0)

    if args.record_leak_check:
        record_leak_check()
        sys.exit(0)

    if args.selftest:
        tasks, problems = validate_all({"val": args.selftest}, locked_rules=None)
        n = len(tasks["val"]) + len(problems)
        print(f"Selftest: {len(tasks['val'])}/{n} task packs pass")
        for tid, p in problems.items():
            for line in p:
                print(f"  {tid}: {line}")
        sys.exit(1 if problems or n == 0 else 0)

    print(f"Cache directory: {CACHE_DIR}")
    os.makedirs(CACHE_DIR, exist_ok=True)
    print()

    # Step 1: Download model
    if not args.skip_model:
        download_model()
        print()

    # Step 2: Validate task packs (static checks + mutation check)
    record = None
    if holdout_is_sealed():
        record = matching_leak_record()
        if record is None:
            print("The leak check needs the holdout (no saved check matches this data and sealed holdout). "
                  + SEALED_MESSAGE)
            sys.exit(1)
        print(f"Holdout sealed: reusing the holdout leak check from {record['checked_at']} "
              f"(training data and sealed holdout fingerprints both match)")
    locked = load_locked_rules()
    print(f"Rules: {'none locked yet (eval/rules missing)' if locked is None else f'{len(locked)} locked'}")
    tasks, problems = validate_all({k: v for k, v in SPLIT_DIRS.items() if not (record and k == "holdout")}, locked)
    if record:
        tasks["holdout"] = []
    for split in SPLIT_DIRS:
        n = len(record["holdout_manifest"]) if record and split == "holdout" else len(tasks[split])
        print(f"Tasks: {split:8s} {n} ok" + (" (from the saved check)" if record and split == "holdout" else ""))
    for tid, p in problems.items():
        for line in p:
            print(f"  REJECTED {tid}: {line}")
    print()

    # Step 3: Leak check
    sft_rows = _read_sft() if os.path.exists(SFT_PATH) else []
    print(f"SFT: {len(sft_rows)} rows")
    pairs = [json.dumps(r["messages"], sort_keys=True) for r in sft_rows]
    dupes = len(pairs) - len(set(pairs))
    leaks = leak_check(tasks["val"] + tasks["holdout"], tasks["train"], sft_rows)
    print(f"Leak check: {len(leaks)} leaks, {dupes} duplicate SFT rows")
    for line in leaks[:50]:
        print(f"  LEAK {line}")
    try:
        dropped, calibration = semantic_leak_check(tasks["val"] + tasks["holdout"], tasks["train"])
        semantic = True
        print(f"Semantic leak check ({EMBED_MODEL}, threshold {SEMANTIC_LEAK_THRESHOLD}): calibration pairs")
        for line in calibration:
            print(f"  {line}")
        print(f"  dropped {len(dropped)} of {len(tasks['train'])} train tasks")
        if record:
            dropped |= set(record["drop_train_tasks"])
            print(f"  plus {len(record['drop_train_tasks'])} near holdout tasks (from the saved check)")
        tasks["train"] = [t for t in tasks["train"] if t["id"] not in dropped]
    except ImportError:
        semantic = False
        print("Semantic leak check: SKIPPED (needs the gpu extra; it runs in ./run_remote.sh --setup)")
    if record:   # holdout-near train tasks from the saved check are dropped either way
        tasks["train"] = [t for t in tasks["train"] if t["id"] not in set(record["drop_train_tasks"])]
    # Real-code SFT rows (optional): leaks and bad rows are dropped, not fatal; counts only.
    real_manifest = None
    if os.path.exists(REAL_SFT_PATH):
        raw = _read_jsonl(REAL_SFT_PATH)
        seen, real_rows = set(), []
        for r in raw:
            if _real_sft_ok(r) and r["id"] not in seen:
                seen.add(r["id"]); real_rows.append(r)
        bad_or_dup = len(raw) - len(real_rows)
        ngram = {real_rows[int(x.split()[2])]["id"] for x in leak_check(tasks["val"] + tasks["holdout"], [], real_rows)}
        try:
            sem = semantic_leak_rows(tasks["val"] + tasks["holdout"], [r for r in real_rows if r["id"] not in ngram])
            sem_note = f"{len(sem)} semantic"
        except ImportError:
            sem, sem_note = set(), "semantic SKIPPED"
        if record:
            sem |= set(record["drop_real_rows"])
        kept = [r["id"] for r in real_rows if r["id"] not in ngram and r["id"] not in sem]
        print(f"Real-code SFT: {len(raw)} rows, dropped {bad_or_dup} malformed/duplicate, "
              f"{len(ngram)} 8-gram/exact leaks, {sem_note}; kept {len(kept)}")
        real_manifest = {"sha256": _hash_file(REAL_SFT_PATH), "rows": len(raw), "kept": kept}
    print()

    if problems or leaks or dupes:
        print("Not ready: fix the problems above and run prepare.py again.")
        sys.exit(1)

    manifest = {"base_model": BASE_MODEL, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "semantic_leak_check": semantic,
                "real_sft": real_manifest,
                "holdout_check": "saved " + record["checked_at"] if record else "live",
                "tasks": {f"{s}/{t['id']}": _hash_dir(t["dir"]) for s, ts in tasks.items() for t in ts}}
    if record:
        manifest["tasks"].update(record["holdout_manifest"])
    with open(MANIFEST_PATH, "w") as f:
        json.dump(manifest, f, indent=1)
    print(f"Manifest: {len(manifest['tasks'])} task packs recorded at {MANIFEST_PATH}")
    print("Done! Ready to train.")
