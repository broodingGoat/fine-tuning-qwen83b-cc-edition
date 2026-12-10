# Shared settings for the holdout seal/unseal scripts. Sourced, not run.
set -euo pipefail
EVAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TASKS_DIR="$EVAL_DIR/tasks"
HOLDOUT_DIR="$TASKS_DIR/holdout"
SEALED="$EVAL_DIR/sealed/holdout.tar.gpg"
SEALED_SUM="$EVAL_DIR/sealed/holdout.tar.gpg.sha256"   # hash of the encrypted file
CONTENT_SUM="$EVAL_DIR/sealed/holdout.contents.sha256" # hash of the plaintext tar stream

# The passphrase is only ever typed at gpg's own prompt on this terminal.
# --no-symkey-cache stops gpg-agent from remembering it after the command ends.
GPG_OPTS=(--no-batch --no-symkey-cache --pinentry-mode loopback --quiet)

# Deterministic tar, so the same files always give the same content hash.
holdout_tar() {
  tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
      -C "$TASKS_DIR" -cf - holdout
}

holdout_has_files() {
  [ -d "$HOLDOUT_DIR" ] && [ -n "$(find "$HOLDOUT_DIR" -type f -print -quit)" ]
}

clear_holdout_plaintext() {
  find "$HOLDOUT_DIR" -mindepth 1 -delete
}

need_tty() {
  if [ ! -t 0 ] && [ ! -e /dev/tty ]; then
    echo "Run this in an interactive terminal: it asks for the passphrase." >&2
    exit 2
  fi
}
