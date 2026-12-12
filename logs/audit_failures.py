"""For chosen saved answers: run the val tests in the sandbox and keep only each failing test's name and its
one-line failure message (pytest --tb=line). Test code is not read or printed.
Usage: uv run --offline python logs/audit_failures.py DUMP OUT.json TASK_ID [TASK_ID ...]"""
import json, os, sys, shutil, subprocess, tempfile, re
sys.path.insert(0, ".")
from prepare import read_task, list_task_dirs, SPLIT_DIRS, extract_code, _limits
tasks = {t["id"]: t for t in (read_task(d) for d in list_task_dirs(SPLIT_DIRS["val"]))}
dump = {x["task_id"]: x for x in json.load(open(sys.argv[1]))}
out = {}
for tid in sys.argv[3:]:
    t, code = tasks[tid], extract_code(dump[tid]["text"])
    if not code: out[tid] = "no code"; continue
    box = tempfile.mkdtemp(prefix="failaudit-")
    try:
        shutil.copytree(os.path.join(t["dir"], "tests"), os.path.join(box, "tests"), ignore=shutil.ignore_patterns("__pycache__"))
        open(os.path.join(box, t["entrypoint"]), "w").write(code)
        env = {"PATH": os.environ["PATH"], "HOME": box, "PYTHONPATH": box, "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8", "COLUMNS": "400"}
        try:
            p = subprocess.run(["unshare", "-rn", sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line",
                                "-rfE", "--rootdir", box, "tests"], cwd=box, env=env, capture_output=True, text=True,
                               timeout=120, preexec_fn=_limits)
            lines = [l.replace(box, "") for l in p.stdout.splitlines() if l.startswith(("FAILED", "ERROR"))]
            out[tid] = lines or p.stdout[-600:]
        except subprocess.TimeoutExpired:
            out[tid] = "timeout"
    finally:
        shutil.rmtree(box, ignore_errors=True)
json.dump(out, open(sys.argv[2], "w"), indent=1)
