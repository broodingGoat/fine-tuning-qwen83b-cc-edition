#!/usr/bin/env bash
# After a checkpoint run: confirm the readable holdout is unchanged, then delete it.
# No passphrase needed; the encrypted copy is untouched.
source "$(dirname "${BASH_SOURCE[0]}")/_holdout_common.sh"

[ -s "$CONTENT_SUM" ] || { echo "No recorded hash; the holdout was never sealed. Run holdout_seal.sh." >&2; exit 1; }
holdout_has_files || { echo "Nothing to remove; the holdout is already sealed."; exit 0; }
got=$(holdout_tar | sha256sum | cut -d' ' -f1)
if [ "$got" != "$(cat "$CONTENT_SUM")" ]; then
  echo "The readable holdout CHANGED since it was sealed. Not deleting it, so you can inspect it." >&2
  exit 1
fi
clear_holdout_plaintext
echo "Readable holdout removed. Encrypted copy unchanged."
