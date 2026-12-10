#!/usr/bin/env bash
# Decrypt the holdout for a checkpoint run, or just check the passphrase.
#
#   bash eval/tools/holdout_unseal.sh --check   decrypt in memory, verify, write nothing
#   bash eval/tools/holdout_unseal.sh           restore eval/tasks/holdout/ for a run
#   bash eval/tools/holdout_reseal.sh           remove it again afterwards
source "$(dirname "${BASH_SOURCE[0]}")/_holdout_common.sh"
need_tty

[ -e "$SEALED" ] || { echo "No sealed holdout at $SEALED." >&2; exit 1; }
(cd "$EVAL_DIR/sealed" && sha256sum --quiet -c "$(basename "$SEALED_SUM")") \
  || { echo "The encrypted file does not match its recorded hash. Stopping." >&2; exit 1; }
want=$(cat "$CONTENT_SUM")

if [ "${1:-}" = "--check" ]; then
  got=$(gpg "${GPG_OPTS[@]}" --decrypt "$SEALED" | sha256sum | cut -d' ' -f1)
  [ "$got" = "$want" ] && echo "OK: passphrase works and the contents match the recorded hash." \
    || { echo "Decrypted, but the contents do not match the recorded hash." >&2; exit 1; }
  exit 0
fi

if holdout_has_files; then
  echo "$HOLDOUT_DIR already has files. Run holdout_reseal.sh first." >&2; exit 1
fi
mkdir -p "$HOLDOUT_DIR"
sumtmp=$(mktemp)
trap 'rm -f "$sumtmp"' EXIT
gpg "${GPG_OPTS[@]}" --decrypt "$SEALED" \
  | tee >(sha256sum | cut -d' ' -f1 > "$sumtmp") | tar -C "$TASKS_DIR" -xf -
sleep 0.2
if [ "$(cat "$sumtmp")" != "$want" ]; then
  clear_holdout_plaintext
  echo "Contents do not match the recorded hash. Removed what was extracted." >&2; exit 1
fi
echo "Holdout restored to eval/tasks/holdout/. Run the checkpoint eval, then: bash eval/tools/holdout_reseal.sh"
