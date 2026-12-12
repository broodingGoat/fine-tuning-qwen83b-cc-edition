# Long-training pilot (pre-registered 2026-12-12, before any long run; launch only after Vibha's OK)

Where the time limit comes from: prepare.py line 58 `TIME_BUDGET = 600` (10 min of training, wall clock; program.md
line 24 calls it fixed). Startup, model load and the val eval come on top: a run is ~15 min end to end on an H100
(e.g. 1c49620: training_seconds 600, total_seconds 887), ~17 min with rsync/upload. run_remote.sh kills a run at
1500 s (`timeout 1500`). In 600 s the SFT loop does ~111 optimizer steps x 16 sequences = ~1,780 sequences: about
1.4 passes over cc-v1's 1,269 rows, and about 1.0 pass over cc-v2's (1,418 rows + 124 batch-4 rows upsampled x3,
with 20% of micro-batches going to real/general code).

Change (divergence from program.md's fixed budget, needs Vibha's OK): train.py sets TIME_BUDGET = 1800 (3x) after the
import; nothing else changes. run_remote.sh gets RUN_TIMEOUT (default 1500, unchanged) and the long runs use
RUN_TIMEOUT=3300.

Pilot: 2 seeds, paired with the existing 10-minute cc-v2 seeds on the same data and commit:
  ccv2long/s42 (984cc6f) vs ccv2/s42 (59a2f8f, func 8)
  ccv2long/s43 (b7a7f6c) vs ccv2/s43 (f2bf5a1, func 3)
Run on the two cc-v2 pods that are already set up (no new setup, no holdout unseal).
Cost: ~38-40 min per run at $4.39/hr, about $3 each, ~$6 total (GPU at $63.58 of $90 before; stop $86.71).

"Improved" (pilot, both pairs must hold):
1. Functional: func_48 rises by >= +2 in BOTH pairs (seed noise is about +/-3, so one pair alone is not evidence).
2. Coherence: val_runaway stays 0.
3. Privacy (eval v2, saved answers): CON-01 and LOG-01 violated counts do not rise, summed over the 2 pairs.
If all hold, the next step is 3 more seeds (44-46) at the long budget before any keep. If not, the time budget is
not the bottleneck at this data size and the next lever is elsewhere.
