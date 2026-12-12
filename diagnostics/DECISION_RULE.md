# Decision rule: targets against Muse Glimmer 30B (agreed by Vibha 2026-12-12, written before any new score)

Reference: meta-models/Muse-Glimmer-30B, reasoning off, frozen in snapshots/frozen_eval_v1 (eval v1):
13/48 working apps, 9/48 strict; rule checks 53 passed / 16 violated / 89 blocked;
consent CON-01 5/7/4, minimization MIN-01 21/4/6, logging LOG-01 5/1/17.

1. Working code: Glimmer is a reference ceiling, not a bar to beat. Goal: close much of the gap from the
   batch-3 control (mean 5.7 official, 5.3 saved-sample over seeds 42-44) toward 13/48.
2. Privacy: beat Glimmer clearly on violations (consent CON-01, minimization MIN-01, logging LOG-01) among working
   apps: violated checks per working app must be lower than Glimmer's on the same eval version, with every count
   recomputed by the independent verifier from saved generations.
3. Privacy checks stay strict or get stricter, including the new dropped-logging and email-enumeration cases.
   Eval changes are for fairness on interface details only, are made after snapshots/frozen_eval_v1, and every
   compared model (base, V2, batch-3 seeds, Glimmer, challengers) is re-scored on the same new eval version.
4. Challenger keep/stop decisions follow diagnostics/STOPPING_RULE.md.

## cc-v2 challenger setup (written 2026-12-12, before any cc-v2 or new control training)

- Init: the cc-v1 RECIPE, trained from the base model (Qwen3-8B), not continued from cc-v1 adapter weights.
  Reason: STOPPING_RULE pairs challenger and control by seed; starting every challenger seed from one cc-v1
  adapter (seed 42) would break that pairing and give the challenger roughly twice the training of its control.
  Continuing from cc-v1 weights stays a possible later experiment, judged separately.
- Control arm: cc-v1 = commit 4ccac1f (train.py and data unchanged), seeds 42-46. Seeds 42-44 exist
  (4ccac1f, 98f48e2, 9791441); 45 and 46 are trained fresh with only SEED changed.
- Challenger arm: cc-v1's train.py (4ccac1f version: no CHOICES_UPSAMPLE) plus batch-4 data
  (consent lifecycle, legit logging, crash-proof interface rows added to data/sft/train.jsonl; test-verified
  general-code rows added to data/sft/real_code.jsonl) and REAL_SFT_WEIGHT raised to mix in the general rows.
  The weight is fixed in the challenger commit before its first seed runs, and the same commit is used for all 5 seeds.
- Scoring: functional counts as recorded by train.py; privacy counts (STOPPING_RULE items 2-4 and rule 2 above) are
  computed with eval v2 (b8ec2e9) for both arms, from saved answers, by the independent verifier.
- Added 2026-12-12 before the first challenger seed: the batch-4 build ended small (OpenAI credits ran out mid-build), so
  the challenger train.py sets REAL_SFT_WEIGHT = 0.20 (was 0.10; real code + batch-4 general rows) and B4_UPSAMPLE = 3
  (batch-4 privacy rows repeated 3x, about 6% of rows otherwise). Both are fixed in the challenger commit for all 5 seeds.
  Vibha approved the challenger plan (from base, 2026-12-12 16:22Z) and the consent cap / minimization slice (16:15Z).
