#!/usr/bin/env bash
# Independent stage verifier. Recomputes every headline number from raw files and prints
# PASS / FAIL / WARN / INFO per claim. Missing or empty inputs are FAIL. CPU only, no API calls.
#
#   scripts/verify/verify_stage.sh now                 # current state: baseline dump, batch-1 data, spend, S1 pieces
#   scripts/verify/verify_stage.sh s1 [ADAPTER]        # measurement: semgrep, judge, per-rule recompute on a dump
#   scripts/verify/verify_stage.sh s2 [SFT_JSONL]      # data: every training answer re-run against its tests
#   scripts/verify/verify_stage.sh s3 OLD1,OLD2,OLD3 NEW1,NEW2,NEW3   # pre-registered bar from raw dumps
#   scripts/verify/verify_stage.sh pairs SEED:CONTROL:CHALLENGER ... [--claim-func 8:8,...]   # STOPPING_RULE pairs (eval v2)
#
# Output is also saved to logs/verify/<stage>-<UTC time>.log. Exit 1 if any claim FAILs.
set -uo pipefail
cd "$(dirname "$0")/../.."
stage="${1:-now}"; shift || true
mkdir -p logs/verify
out="logs/verify/${stage}-$(date -u +%Y%m%dT%H%M%SZ).log"
V="uv run --offline python scripts/verify/verify.py"
rc=0
run() { echo "## $*"; $V "$@" || rc=1; echo; }
exec > >(tee "$out") 2>&1
  echo "# verify_stage $stage at $(date -u +%FT%TZ), HEAD $(git rev-parse --short HEAD)"
  case "$stage" in
    now)
      run commits 7b8fbee f52422c 5a33d4a abc28a2 2534a09 369ea7d
      run holdout
      run spend
      run packs
      run semgrep
      run judge
      run dump adapters/f52422c/val_dump.json --log logs/f52422c.log
      run audit
      run train
      run spot --stage now ;;
    s1)
      a="${1:-f52422c}"
      run holdout
      run packs
      run semgrep
      run judge
      run judge --split train --sample 100
      run dump "adapters/$a/val_dump.json" --log "logs/$a.log"
      run spot --stage s1 ;;
    s2)
      run holdout
      run train ${1:+--sft "$1"}
      run spend
      run spot --stage s2 ;;
    s3)
      [ $# -ge 2 ] || { echo "usage: $0 s3 OLD1,OLD2,OLD3 NEW1,NEW2,NEW3"; exit 2; }
      run commits ${1//,/ } ${2//,/ }
      run s3 --old "$1" --new "$2"
      run spend ;;
    pairs)
      # paired control/challenger under diagnostics/STOPPING_RULE.md (eval v2), e.g.
      #   verify_stage.sh pairs 42:4ccac1f:59a2f8f 43:98f48e2:f2bf5a1 44:9791441:3b9aa7b --claim-func 8:8,2:3,7:7
      [ $# -ge 1 ] || { echo "usage: $0 pairs SEED:CONTROL:CHALLENGER ... [--claim-func a:b,...]"; exit 2; }
      cs=$(for x in "$@"; do [[ "$x" =~ ^[0-9]+:[0-9a-f]+:[0-9a-f]+$ ]] && echo "${x#*:}" | tr ':' ' '; done)
      run commits $cs
      run pairs "$@"
      run train
      run spend ;;
    *) echo "unknown stage $stage"; exit 2 ;;
  esac
echo "# overall: $([ $rc -eq 0 ] && echo PASS || echo FAIL)"
echo "saved $out"
exit $rc
