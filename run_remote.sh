#!/usr/bin/env bash
# Run one experiment on the remote GPU machine (RunPod). Code and git stay on this machine;
# this machine's GPU is never used.
#
# Usage:
#   ./run_remote.sh             copy the committed code to the GPU machine, run train.py, print its output
#   ./run_remote.sh --setup     one-time: install dependencies and run prepare.py on the GPU machine
#   ./run_remote.sh --check     confirm the GPU machine has the model and the task manifest
#   ./run_remote.sh --holdout ADAPTER   locked holdout eval (human only, never the agent)
#   add --dry-run to any of these to print what would happen without connecting
#
# GPU budget (Vibha: loop until the GPU budget is spent, never over):
#   ./run_remote.sh --create      create an H100 SXM pod (RUNPOD_CLOUD=COMMUNITY|SECURE, default COMMUNITY), wait until ssh works, write remote.env,
#                                 and track it (refuses if RunPod's price is above MAX_PRICE_HR, default 3.00)
#   ./run_remote.sh --track POD_ID PRICE_PER_HR   record a pod the moment it is created (spend.tsv, gitignored)
#   ./run_remote.sh --spend       print GPU spend so far; last line is "budget_status: OK" or "budget_status: STOP"
#   ./run_remote.sh --terminate   terminate RUNPOD_POD_ID and record its stop time
# Spend is the larger of (a) the ledger: each tracked pod's running time x its hourly price, and
# (b) RunPod's own figures for the current pod (its reported `cost` per hour x time since `createdAt`),
# added to the ledger's past pods, and (c) the drop in the RunPod account balance since the first
# tracked pod (GraphQL; a top-up only makes it read low, never high). A run is refused, and the pod terminated, once spend + SPEND_MARGIN
# reaches GPU_BUDGET. Uses RunPod's REST API v2 (https://api.runpod.io/v2). Defaults: GPU_BUDGET=144.53 (raised 40->50->60->90->122 by Vibha 2026-12-11/12; +$60 campaign 2026-12-13 from $84.53),
# SPEND_MARGIN = 0.75 h of the pod's price (one more run of up to 25 min, plus slack).
#
# Connection settings live in remote.env (never committed):
#   RUNPOD_HOST=1.2.3.4
#   RUNPOD_PORT=22
#   RUNPOD_KEY=~/.ssh/id_ed25519
#   RUNPOD_USER=root
#   REMOTE_DIR=/workspace/autoresearch
#   HF_REPO=SamvibhaOpen/<repo>     public Hugging Face repo that keeps every trained adapter
#
# After each run the adapter is uploaded from the GPU machine to HF_REPO under <commit>/
# (the canonical copy) and downloaded to ./adapters/<commit>/ (gitignored, never pushed).
# HF_TOKEN (or HUGGINGFACE_TOKEN) is forwarded from this shell over ssh stdin, never on a command line.
set -euo pipefail
cd "$(dirname "$0")"

MODE=run
DRY=0
ADAPTER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --setup) MODE=setup ;;
    --check) MODE=check ;;
    --holdout) MODE=holdout; ADAPTER="${2:?--holdout needs an adapter path or 'base'}"; shift ;;
    --spend) MODE=spend ;;
    --create) MODE=create ;;
    --terminate) MODE=terminate ;;
    --track) MODE=track; TRACK_POD="${2:?--track needs POD_ID PRICE}"; TRACK_PRICE="${3:?--track needs POD_ID PRICE}"; shift 2 ;;
    --dry-run) DRY=1 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

ENVF="${REMOTE_ENV:-remote.env}"; export REMOTE_ENV="$ENVF"   # REMOTE_ENV=remote-b.env etc. for parallel pods (spend.tsv stays shared)
[ -f "$ENVF" ] && source "$ENVF"

# Budget accounting runs locally. RUNPOD_API_KEY is read from the environment by Python and sent
# only in an HTTP header, never on a command line.
budget() {  # budget <spend|terminate|track> [pod] [price]
  GPU_BUDGET="${GPU_BUDGET:-144.53}" SPEND_MARGIN="${SPEND_MARGIN:-}" RUNPOD_POD_ID="${RUNPOD_POD_ID:-}" \
  python3 - "$@" <<'PY'
import json, os, sys, time, urllib.request
LEDGER = "spend.tsv"   # pod_id  price_per_hr  start_epoch  stop_epoch(blank while running)
BALANCE0 = ".spend_balance0"   # account balance when the first pod was tracked (gitignored)
from datetime import datetime
def rest(method, path):
    key = os.environ.get("RUNPOD_API_KEY", "")
    if not key:
        raise RuntimeError("RUNPOD_API_KEY not set")
    req = urllib.request.Request("https://api.runpod.io/v2" + path, method=method,
                                 headers={"Authorization": f"Bearer {key}", "User-Agent": "autoresearch-run-remote"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
    return json.loads(body) if body else {}
def balance():
    try:
        req = urllib.request.Request("https://api.runpod.io/graphql",
                                     data=json.dumps({"query": "{ myself { clientBalance } }"}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "autoresearch-run-remote",
                                              "Authorization": "Bearer " + os.environ.get("RUNPOD_API_KEY", "")})
        with urllib.request.urlopen(req, timeout=20) as r:
            return float(json.load(r)["data"]["myself"]["clientBalance"])
    except Exception as e:
        print(f"balance_check:    unavailable ({type(e).__name__})")
        return None
def rows():
    if not os.path.exists(LEDGER):
        return []
    return [(l.rstrip("\n").split("\t") + [""] * 4)[:4] for l in open(LEDGER) if l.strip() and not l.startswith("pod_id")]
def write(rs):
    with open(LEDGER, "w") as f:
        f.write("pod_id\tprice_per_hr\tstart_epoch\tstop_epoch\n")
        for r in rs:
            f.write("\t".join(r) + "\n")
def hours(r, now):
    return ((float(r[3]) if r[3] else now) - float(r[2])) / 3600
mode, now = sys.argv[1], time.time()
pod = os.environ["RUNPOD_POD_ID"]
if mode == "track":
    rs = rows()
    if not os.path.exists(BALANCE0):
        b = balance()
        if b is not None:
            open(BALANCE0, "w").write(f"{b:.6f}\n")
    rs.append([sys.argv[2], f"{float(sys.argv[3]):.4f}", f"{now:.0f}", ""])
    write(rs); print(f"tracked pod {sys.argv[2]} at ${float(sys.argv[3]):.2f}/hr"); sys.exit(0)
if mode == "terminate":
    if not pod:
        sys.exit("set RUNPOD_POD_ID in remote.env")
    rest("DELETE", f"/pods/{pod}")
    rs = rows()
    for r in rs:
        if r[0] == pod and not r[3]:
            r[3] = f"{now:.0f}"
    write(rs); print(f"terminated pod {pod}")
# spend (also printed after terminate)
rs = rows()
ledger = sum(float(r[1]) * hours(r, now) for r in rs)
runpod = None
live = [r for r in rs if r[0] == pod and not r[3]]
if live:
    try:
        info = rest("GET", f"/pods/{pod}")
        created = datetime.fromisoformat(info["createdAt"].replace("Z", "+00:00")).timestamp()
        past = sum(float(r[1]) * hours(r, now) for r in rs if r not in live)
        runpod = past + float(info["cost"]) * (now - min(created, float(live[0][2]))) / 3600
    except Exception as e:
        print(f"runpod_check:     unavailable ({type(e).__name__})")
drop = None
if os.path.exists(BALANCE0):
    b = balance()
    if b is not None:
        drop = float(open(BALANCE0).read()) - b
spend = max(ledger, runpod or 0.0, drop or 0.0)
price = next((float(r[1]) for r in reversed(rs) if r[0] == pod), max([float(r[1]) for r in rs], default=3.0))
budget_ = float(os.environ["GPU_BUDGET"])
margin = float(os.environ["SPEND_MARGIN"]) if os.environ["SPEND_MARGIN"] else 0.75 * price
print(f"gpu_spend_ledger: ${ledger:.2f}")
print(f"gpu_spend_runpod: " + ("n/a" if runpod is None else f"${runpod:.2f}"))
print(f"gpu_spend_balance: " + ("n/a" if drop is None else f"${drop:.2f}"))
print(f"gpu_spend:        ${spend:.2f} of ${budget_:.2f} (stop at ${budget_ - margin:.2f}, margin ${margin:.2f})")
tracked = any(r[0] == pod for r in rs)
if mode == "spend" and not tracked:
    print("budget_status: STOP (RUNPOD_POD_ID is not in spend.tsv; run --track first)"); sys.exit(3)
if spend + margin >= budget_:
    print("budget_status: STOP"); sys.exit(3)
print("budget_status: OK")
PY
}
# Pod creation (RunPod REST v2). A dedicated ssh key lives in .runpod/ (gitignored, never copied to the pod).
create_pod() {
  [ -f "$ENVF" ] && grep -q '^RUNPOD_POD_ID=' "$ENVF" && { echo "$ENVF already names a pod; --terminate it first" >&2; exit 1; }
  mkdir -p .runpod && chmod 700 .runpod
  [ -f .runpod/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -C autoresearch-runpod -f .runpod/id_ed25519
  MAX_PRICE_HR="${MAX_PRICE_HR:-3.00}" python3 - <<'PY'
import json, os, subprocess, sys, time, urllib.request, urllib.error
def rest(method, path, body=None):
    req = urllib.request.Request("https://api.runpod.io/v2" + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + os.environ["RUNPOD_API_KEY"],
                                          "Content-Type": "application/json", "User-Agent": "autoresearch-run-remote"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"RunPod {method} {path}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}")
    return json.loads(b) if b else {}
pub = open(".runpod/id_ed25519.pub").read().strip()
pod = rest("POST", "/pods", {
    "name": "autoresearch", "image": "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404",
    "gpu": {"id": "NVIDIA H100 80GB HBM3", "count": 1}, "cloud": os.environ.get("RUNPOD_CLOUD", "COMMUNITY"),
    "disk": 200, "ports": ["22/tcp"], "startSsh": True, "env": {"PUBLIC_KEY": pub}})
pid, cost = pod["id"], float(pod.get("cost") or 0)
print(f"created pod {pid} at ${cost:.2f}/hr")
def kill(msg):
    rest("DELETE", f"/pods/{pid}"); sys.exit(f"{msg}: pod {pid} terminated")
if cost > float(os.environ["MAX_PRICE_HR"]):
    kill(f"price ${cost:.2f}/hr is above MAX_PRICE_HR")
subprocess.run(["./run_remote.sh", "--track", pid, f"{cost}"], env={**os.environ, "RUNPOD_POD_ID": pid}, check=True)
deadline = time.time() + 900
while True:
    info = rest("GET", f"/pods/{pid}")
    d = (info.get("ssh") or {}).get("direct")
    if info.get("status") == "RUNNING" and d and d.get("host") and d.get("port"):
        break
    if info.get("status") in ("ERROR", "EXITED", "TERMINATED") or time.time() > deadline:
        kill(f"pod not reachable (status {info.get('status')})")
    time.sleep(10)
with open(os.environ.get("REMOTE_ENV", "remote.env"), "w") as f:
    f.write(f"RUNPOD_POD_ID={pid}\nRUNPOD_HOST={d['host']}\nRUNPOD_PORT={d['port']}\n"
            f"RUNPOD_USER={d.get('username') or 'root'}\nRUNPOD_KEY={os.getcwd()}/.runpod/id_ed25519\n"
            f"REMOTE_DIR=/workspace/autoresearch\nHF_REPO=SamvibhaOpen/qwen3-8b-privacy-autoresearch\nGPU_BUDGET=144.53\n")
os.chmod(os.environ.get("REMOTE_ENV", "remote.env"), 0o600)
for _ in range(18):
    ok = subprocess.run(["ssh", "-p", str(d["port"]), "-i", ".runpod/id_ed25519", "-o", "StrictHostKeyChecking=accept-new",
                         "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", f"{d.get('username') or 'root'}@{d['host']}", "nvidia-smi -L"]).returncode == 0
    if ok:
        print(f"pod {pid} ready: ssh works, remote.env written"); sys.exit(0)
    time.sleep(10)
print(f"pod {pid} is RUNNING but ssh with .runpod/id_ed25519 failed; remote.env written. Fix ssh or --terminate.", file=sys.stderr)
sys.exit(1)
PY
}
case "$MODE" in
  create) create_pod; exit $? ;;
  spend) budget spend; exit $? ;;
  track) budget track "$TRACK_POD" "$TRACK_PRICE"; exit $? ;;
  terminate) budget terminate || true; exit 0 ;;
esac
RUNPOD_PORT="${RUNPOD_PORT:-22}"
RUNPOD_USER="${RUNPOD_USER:-root}"
RUNPOD_KEY="${RUNPOD_KEY:-$HOME/.ssh/id_ed25519}"
REMOTE_DIR="${REMOTE_DIR:-/workspace/autoresearch}"
if [ $DRY -eq 0 ]; then
  : "${RUNPOD_HOST:?set RUNPOD_HOST in remote.env}"
else
  RUNPOD_HOST="${RUNPOD_HOST:-<RUNPOD_HOST>}"
fi

# A run must match a commit, so results.tsv rows point at real code.
if [ "$MODE" = run ] && [ -n "$(git status --porcelain -- train.py prepare.py pyproject.toml uv.lock)" ]; then
  echo "train.py/prepare.py/pyproject.toml have uncommitted changes: git commit first." >&2
  exit 1
fi
COMMIT="$(git rev-parse --short=7 HEAD)"

# Hard budget guard: no run starts once the GPU budget (minus margin) is reached; the pod is terminated.
if [ "$MODE" = run ] && [ $DRY -eq 0 ]; then
  if ! budget spend; then
    echo "GPU budget reached: terminating the pod and refusing to run." >&2
    budget terminate || echo "terminate FAILED: stop the pod in the RunPod console now" >&2
    exit 4
  fi
fi

SSH=(ssh -p "$RUNPOD_PORT" -i "$RUNPOD_KEY" -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30
     "$RUNPOD_USER@$RUNPOD_HOST")
# The GPU machine gets exactly the committed tree (git archive HEAD), so files other threads are still
# writing never reach a run, and the manifest always matches a commit. The plaintext holdout (gitignored)
# is added only for --setup (leak check) and --holdout, and setup deletes it from the pod when done.
STAGE="$(mktemp -d)"
trap 'rm -rf -- "$STAGE"' EXIT
git archive HEAD | tar -x -C "$STAGE"
# The val packs are kept out of git (gitignored, 2026-12-13) but the GPU machine still needs them to score.
if [ ! -d "$STAGE/eval/tasks/val" ] && [ -d eval/tasks/val ]; then
  mkdir -p "$STAGE/eval/tasks/val" && cp -a eval/tasks/val/. "$STAGE/eval/tasks/val/"
fi
if { [ "$MODE" = setup ] || [ "$MODE" = holdout ]; } && [ -n "$(ls -A eval/tasks/holdout 2>/dev/null)" ]; then
  mkdir -p "$STAGE/eval/tasks/holdout" && cp -a eval/tasks/holdout/. "$STAGE/eval/tasks/holdout/"
fi
RSYNC=(rsync -az --checksum --delete -e "ssh -p $RUNPOD_PORT -i $RUNPOD_KEY -o StrictHostKeyChecking=accept-new"
       --exclude .venv "$STAGE/" "$RUNPOD_USER@$RUNPOD_HOST:$REMOTE_DIR/")

case "$MODE" in
  setup) STEPS='command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv sync --extra gpu
command -v semgrep >/dev/null || uv tool install semgrep==1.187.0
status=0; uv run prepare.py || status=$?
find eval/tasks/holdout -mindepth 1 -delete 2>/dev/null || true
exit $status' ;;
  check) STEPS='uv run python -c "import os, prepare; prepare.model_path(); assert os.path.exists(prepare.MANIFEST_PATH), \"no manifest\"; print(\"remote ready\")"' ;;
  run) STEPS='timeout '"${RUN_TIMEOUT:-1500}"' uv run train.py
ADAPTER="$HOME/.cache/autoresearch/adapters/$AUTORESEARCH_COMMIT/final"
if [ -d "$ADAPTER" ] && [ -n "$HF_REPO" ]; then
  uv run python -c "
import os
from huggingface_hub import HfApi
api, repo, c = HfApi(token=os.environ[\"HF_TOKEN\"]), os.environ[\"HF_REPO\"], os.environ[\"AUTORESEARCH_COMMIT\"]
api.create_repo(repo, private=False, exist_ok=True)
# PEFT writes the pod-local snapshot path as base_model in README.md; HF rejects that (400). Use the hub id.
p = os.path.join(os.environ[\"ADAPTER\"], \"README.md\")
if os.path.exists(p):
    t = open(p).read().split(chr(10))
    open(p, \"w\").write(chr(10).join(\"base_model: Qwen/Qwen3-8B\" if l.startswith(\"base_model:\") else l for l in t))
api.upload_folder(folder_path=os.environ[\"ADAPTER\"], repo_id=repo, path_in_repo=c, commit_message=f\"adapter {c}\", ignore_patterns=[\"*dump*.json\", \"demo*.json\", \"draws*.json\", \"*.jsonl\"])
print(f\"hf_upload:        {repo}/{c}\")
" || echo "hf_upload:        FAILED"
elif [ -d "$ADAPTER" ]; then
  echo "hf_upload:        skipped (set HF_REPO in remote.env)"
fi' ;;
  holdout) STEPS="status=0; uv run prepare.py --holdout $(printf %q "$ADAPTER") || status=\$?
find eval/tasks/holdout -mindepth 1 -delete 2>/dev/null || true
exit \$status" ;;
esac

remote_script() {
  local token="$1"
  cat <<EOF
set -euo pipefail
export HF_TOKEN=$token
export AUTORESEARCH_COMMIT=$COMMIT
export HF_REPO=$(printf %q "${HF_REPO:-}")
export ADAPTER="\$HOME/.cache/autoresearch/adapters/$COMMIT/final"
export PATH="\$HOME/.local/bin:\$PATH"
cd $(printf %q "$REMOTE_DIR")
$STEPS
EOF
}

if [ $DRY -eq 1 ]; then
  echo "# commit $COMMIT, mode $MODE"
  echo "${RSYNC[*]}"
  echo "${SSH[*]} bash -s <<'SCRIPT'"
  remote_script "<redacted>"
  echo "SCRIPT"
  exit 0
fi

"${SSH[@]}" "mkdir -p $(printf %q "$REMOTE_DIR")"
"${RSYNC[@]}"
TOKEN="$(printf %q "${HF_TOKEN:-${HUGGINGFACE_TOKEN:-}}")"
remote_script "$TOKEN" | "${SSH[@]}" bash -s

# Bring the trained adapter home (gitignored); the canonical copy is on Hugging Face.
if [ "$MODE" = run ]; then
  mkdir -p "adapters/$COMMIT"
  rsync -az -e "ssh -p $RUNPOD_PORT -i $RUNPOD_KEY -o StrictHostKeyChecking=accept-new" \
    "$RUNPOD_USER@$RUNPOD_HOST:.cache/autoresearch/adapters/$COMMIT/final/" "adapters/$COMMIT/" \
    && echo "local_adapter:    adapters/$COMMIT" || echo "local_adapter:    FAILED"
fi
