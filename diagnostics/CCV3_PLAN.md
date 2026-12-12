# cc-v3 challenger plan (pre-registered 2026-12-12 ~22:55Z; NOT launched, needs Vibha's OK)

## What changes
cc-v3 = cc-v2 exactly (train.py of 59a2f8f: cc-v1 recipe from base, REAL_SFT_WEIGHT 0.20, B4_UPSAMPLE 3,
TIME_BUDGET 600 from prepare.py) + batch 5 merged into data/sft/train.jsonl at 1x (no upsample).
Batch 5 (cacdfb4): 218 test-verified rows on 67 tasks, specfollow 123, deletion 44, purpose 51, consent 0.
Nothing else changes. The long budget is not used (LONG_TRAINING.md pilot failed its bar).

Why: the blocked-check probe (diagnostics/probe_del_pur_trn.json) shows cc-v1/cc-v2 block DEL/PUR/TRN mostly because
the app crashes (43% 5xx) or rejects the test's request (21-22% 422) on profile/choices updates. Batch 5 targets
exactly that: spec-following CRUD plus deletion and purpose apps that pass their own tests.

## Steps
1. Vibha unseals the holdout; one pod setup runs the leak check over the 93 new packs; she reseals once the
   prepare output appears. Flagged packs are dropped (`python -m pipeline packs drop REPORT`), then
   `python -m pipeline.assemble_b5` rebuilds train.jsonl. Leak-check report saved under data/review/.
2. Commit train.jsonl + manifest; tag ccv3/s42..s46 (train.py identical to cc-v2 except SEED).
3. Controls: cc-v2 s45 and s46 (tags ccv2/s45 = 671e9c9, ccv2/s46 = 16c6b21 already exist; killed earlier,
   never scored). cc-v2 s42-44 scores (8/3/7) are reused, since they are the same commit and data.
4. 3 pods in parallel (REMOTE_ENV), secure H100: 5 cc-v3 seeds + 2 cc-v2 controls = 7 runs.
5. Score every run with eval/tools/rule_report.py (eval v2); results.tsv rows written before each launch.

## Bar (STOPPING_RULE.md, paired vs cc-v2 on the same seed)
Keep only if ALL hold over 5 pairs:
- mean func_48 gain >= +2/48, and positive in >= 4 of 5 pairs;
- CON-01 and LOG-01 violations (eval v2, summed) do not rise; CON-01 passes do not fall;
- val_runaway stays 0.
Early stop: gain <= 0 in >= 2 of the first 3 pairs (42-44).
Secondary, reported only (not part of keep): DEL/PUR/TRN checks that run (not blocked), and the probe's
5xx/422 shares, vs cc-v2. Also reported vs cc-v1 (5 seeds) and Glimmer for context.

## Cost
GPU: setup ~20 min per pod x 3 (~$4.40) + 7 runs x ~17 min (~$8.70) + idle/rsync margin ~$2 = ~$15.
GPU spend now $75.59 of $122 (stop $118.71); RunPod balance $178. Data/API: $0 (batch 5 already paid).
If the early stop hits after pairs 42-44, cost is ~$10 and seeds 45/46 are not run.

## Not done here
No new data generation (OpenAI quota ran out ~21:50Z). Consent has no batch-5 rows, so a consent gain is not
expected; the bar only requires consent not to get worse.
