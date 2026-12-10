#!/usr/bin/env bash
# Encrypt eval/tasks/holdout/ into eval/sealed/holdout.tar.gpg with a
# passphrase you type at the prompt, then delete the readable copy.
#
#   bash eval/tools/holdout_seal.sh            first seal
#   bash eval/tools/holdout_seal.sh --replace  re-seal after adding tasks
#
# Never put the passphrase on the command line, in a file or in a variable.
source "$(dirname "${BASH_SOURCE[0]}")/_holdout_common.sh"
need_tty

if ! holdout_has_files; then
  echo "Nothing to seal: $HOLDOUT_DIR has no files." >&2; exit 1
fi
if [ -e "$SEALED" ] && [ "${1:-}" != "--replace" ]; then
  echo "$SEALED already exists. Use --replace to overwrite it." >&2; exit 1
fi

tmp="$SEALED.tmp.$$"; sumtmp="$CONTENT_SUM.tmp.$$"
trap 'rm -f "$tmp" "$sumtmp"' EXIT
echo "Choose a passphrase for the holdout. Losing it loses the holdout; nobody can recover it."
holdout_tar | tee >(sha256sum | cut -d' ' -f1 > "$sumtmp") \
  | gpg "${GPG_OPTS[@]}" --symmetric --cipher-algo AES256 \
        --s2k-mode 3 --s2k-digest-algo SHA512 --s2k-count 65011712 -o "$tmp"
sleep 0.2   # let the hashing subprocess finish writing
[ -s "$tmp" ] && [ -s "$sumtmp" ] || { echo "Encryption failed; nothing changed." >&2; exit 1; }

echo "Now type the same passphrase again to confirm it opens. The readable copy is kept until this works."
got=$(gpg "${GPG_OPTS[@]}" --decrypt "$tmp" | sha256sum | cut -d' ' -f1) || got=""
if [ "$got" != "$(cat "$sumtmp")" ]; then
  echo "Confirmation failed (passphrase mismatch?). Nothing was sealed and the readable copy is kept." >&2
  exit 1
fi
mv "$tmp" "$SEALED"; mv "$sumtmp" "$CONTENT_SUM"
(cd "$EVAL_DIR/sealed" && sha256sum holdout.tar.gpg > "$(basename "$SEALED_SUM")")
n=$(find "$HOLDOUT_DIR" -type f | wc -l)
clear_holdout_plaintext
echo "Sealed $n files into eval/sealed/holdout.tar.gpg and removed the readable copy."
echo "Check it opens with:  bash eval/tools/holdout_unseal.sh --check"
