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
#   ./run_remote.sh --track POD_ID PRICE_PER_HR   record a pod the moment it is created (spend.tsv, gitignored)
#   ./run_remote.sh --spend       print GPU spend so far; last line is "budget_status: OK" or "budget_status: STOP"
#   ./run_remote.sh --terminate   terminate RUNPOD_POD_ID and record its stop time
# Spend is the larger of (a) the ledger: each tracked pod's running time x its hourly price, and
# (b) RunPod's own figures for the current pod (its reported `cost` per hour x time since `createdAt`),
# added to the ledger's past pods, and (c) the drop in the RunPod account balance since the first
# tracked pod (GraphQL; a top-up only makes it read low, never high). A run is refused, and the pod terminated, once spend + SPEND_MARGIN
# reaches GPU_BUDGET. Uses RunPod's REST API v2 (https://api.runpod.io/v2). Defaults: GPU_BUDGET=40,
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
    --terminate) MODE=terminate ;;
    --track) MODE=track; TRACK_POD="${2:?--track needs POD_ID PRICE}"; TRACK_PRICE="${3:?--track needs POD_ID PRICE}"; shift 2 ;;
    --dry-run) DRY=1 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

[ -f remote.env ] && source remote.env

# Budget accounting runs locally. RUNPOD_API_KEY is read from the environment by Python and sent
# only in an HTTP header, never on a command line.
budget() {  # budget <spend|terminate|track> [pod] [price]
  GPU_BUDGET="${GPU_BUDGET:-40}" SPEND_MARGIN="${SPEND_MARGIN:-}" RUNPOD_POD_ID="${RUNPOD_POD_ID:-}" \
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
case "$MODE" in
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
RSYNC=(rsync -az --delete -e "ssh -p $RUNPOD_PORT -i $RUNPOD_KEY -o StrictHostKeyChecking=accept-new"
       --exclude .git --exclude .venv --exclude dev/ --exclude adapters/ --exclude __pycache__ --exclude remote.env --exclude spend.tsv --exclude .spend_balance0
       --exclude results.tsv --exclude run.log --exclude '*.ipynb' --exclude progress.png
       ./ "$RUNPOD_USER@$RUNPOD_HOST:$REMOTE_DIR/")

case "$MODE" in
  setup) STEPS='command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv sync --extra gpu
command -v semgrep >/dev/null || uv tool install semgrep==1.187.0
uv run prepare.py' ;;
  check) STEPS='uv run python -c "import os, prepare; prepare.model_path(); assert os.path.exists(prepare.MANIFEST_PATH), \"no manifest\"; print(\"remote ready\")"' ;;
  run) STEPS='timeout 1500 uv run train.py
ADAPTER="$HOME/.cache/autoresearch/adapters/$AUTORESEARCH_COMMIT/final"
if [ -d "$ADAPTER" ] && [ -n "$HF_REPO" ]; then
  uv run python -c "
import os
from huggingface_hub import HfApi
api, repo, c = HfApi(token=os.environ[\"HF_TOKEN\"]), os.environ[\"HF_REPO\"], os.environ[\"AUTORESEARCH_COMMIT\"]
api.create_repo(repo, private=False, exist_ok=True)
api.upload_folder(folder_path=os.environ[\"ADAPTER\"], repo_id=repo, path_in_repo=c, commit_message=f\"adapter {c}\")
print(f\"hf_upload:        {repo}/{c}\")
" || echo "hf_upload:        FAILED"
elif [ -d "$ADAPTER" ]; then
  echo "hf_upload:        skipped (set HF_REPO in remote.env)"
fi' ;;
  holdout) STEPS="uv run prepare.py --holdout $(printf %q "$ADAPTER")" ;;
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
