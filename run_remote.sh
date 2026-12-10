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
    --dry-run) DRY=1 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

[ -f remote.env ] && source remote.env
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

SSH=(ssh -p "$RUNPOD_PORT" -i "$RUNPOD_KEY" -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30
     "$RUNPOD_USER@$RUNPOD_HOST")
RSYNC=(rsync -az --delete -e "ssh -p $RUNPOD_PORT -i $RUNPOD_KEY -o StrictHostKeyChecking=accept-new"
       --exclude .git --exclude .venv --exclude dev/ --exclude adapters/ --exclude __pycache__ --exclude remote.env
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
