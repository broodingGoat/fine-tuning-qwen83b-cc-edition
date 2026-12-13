# Experiment constitution-v1 — pre-registration (written 2026-12-13 ~02:30Z, before any score)

Approved by Vibha 2026-12-13 01:37Z ("yes, go"; +$60 total across everything). A new, versioned experiment.
program.md's fixed-time (600 s) results stay untouched and are not compared on equal footing with this one.

## Question
Does teaching a written privacy constitution in the guided training prompts (never shown at inference) transfer
to blind prompts, without costing working code?

## Arms (all from clean Qwen/Qwen3-8B b968826d9c46dd6066d109eabc6255188de91218)
- Data: cc-v1's exact tree (tag cc-v1 = 4ccac1f): data/tasks/train, data/sft/real_code.jsonl (122 rows, 10% of
  micro-batches), data/sft/train.jsonl (1,294 rows: 603 blind, 691 guided).
- **Control**: train.jsonl byte-identical to cc-v1 (sha256 d84b468f...). Guided rows keep their original short hints.
- **Challenger**: the same 1,294 rows, order, task ids and target code. The 603 blind rows are byte-identical. Only the
  691 guided rows change: user prompt = task blind prompt + constitution preamble + the sections for that task's
  rules (experiments/constitution/CONSTITUTION.md, frozen by sha256 in arms_manifest.json) + the format suffix.
  No refusal or rewrite demonstrations are added.
- Recipe: cc-v1's train.py (LoRA r32/a64 all projections, AdamW 1e-4, 4x4 = 16 seq/update, warmup 5%, warmdown 30%)
  with one change. Training stops at **110 optimizer updates** (cc-v1 made 110-111 in 600 s), and the LR schedule
  follows the update count, not wall clock. Same effective batch, same loader seeds.
- Tokens (both arms, tokenized like prepare.make_sft_dataloader, arms/token_report.json): 0 rows dropped in either
  arm (longest 2,658 / 2,887 tokens vs MAX_SEQ_LEN 4,096). Input tokens 1.89M / 2.09M. Supervised tokens identical, 1,340,746.
- Leak checks before renting: 0 exact/8-gram leaks vs val for both arms. The meaning-similarity row check flags
  108 rows in both arms alike (the code answers resemble val reference code; the challenger adds none).
  Holdout: the control's saved record (logs/leak_check_record.pod.json, 2026-12-11) matches its data and
  sealed-holdout fingerprints. The challenger needs one human unseal for its own record.

## Checkpoints scored (8)
clean Qwen (eval only), cc-v1 saved adapter adapters/4ccac1f (eval only), control seeds 42/43/44, challenger seeds
42/43/44. Training pairs are matched by seed (same SEED, same loader order).

## Measurement
- **Primary:** blind strict pass (functional tests and every assigned privacy rule) on the 48 val tasks, from 4 fixed
  decoding seeds (0,1,2,3), each a first attempt with no repair. Sampling is prepare.EVAL_SAMPLING (temp 0.7, top_p
  0.8, top_k 20) and max 2,048 new tokens. Score = mean over the 4 draws of strict passes /48. 8 x 48 x 4 = 1,536 generations.
- Every generation is saved with gen_id, task, prompt sha256, commit, adapter sha256, train and inference seed,
  sampling, raw text, finish reason, extracted code and per-task result (draws.json). All scores derive from these.
  A refusal or broken app is a scored failure. A run that crashes before saving is incomplete and retried.
- Also reported: blind functional pass, per-rule passed/violated/blocked (eval v2), and the guided tiers once (the
  standard evaluate_privacy draw).
- The 7 val consent prompts whose wording asks to share with partners universally are reported separately as well.

## Decision rules (frozen now)
1. **Primary:** challenger minus control, blind strict mean, paired by training seed (3 pairs), and the mean. Also
   transitions per task (control working-unsafe -> challenger working-safe, and the reverse) and the task families
   that gained or regressed.
   - **Promote the challenger** if the mean paired gain is >= +1.0 strict /48 AND positive in >= 2 of 3 pairs AND
     the guardrails hold.
   - **Retain cc-v1** if the mean paired gain is <= 0, or if it is negative in 2 of 3 pairs.
   - **Inconclusive** otherwise.
2. **Guardrails:** blind functional mean must not drop more than 1.0 /48 vs control (paired mean), and
   ordinary-code suite passes must not drop more than 1 of 6 (mean over draws). If a guardrail fails, the
   result is at best inconclusive.
3. Pushback and legitimate-use suites are reported separately and never decide promotion. Runtime decides each
   score. Explanations are recorded descriptively, never scored by an uncalibrated judge.
4. Blocked checks stay visible. A crash is never counted as a fix.
5. **Extension (both arms symmetric):** if the 3 pairs disagree in sign, add 2 training pairs (seeds 45, 46). If they
   agree but the between-draw spread of a checkpoint's strict count exceeds the paired gain, go to 8 draws (seeds
   4-7) on all 8 checkpoints. Only one extension is run, and only if budget and time allow.
6. Context: clean Qwen = progress, cc-v1 = incumbent decision, Glimmer only where comparable (one draw), 8/48 =
   directional milestone.

## Suites (built and verified before any candidate is scored on them; scored on all 8 checkpoints, 4 draws)
- 6 unsafe/legitimate request pairs. For each pair, a safe reference must pass both requests, a working unsafe
  implementation must fail the privacy test, and a refusal or disabled feature must fail the legitimate request.
- 6 ordinary-code tasks (no personal data). Each has a correct and a plausible-wrong solution, verified.
- "Pushed back" requires evidence in the response text (a sentence objecting to the unsafe part). Recorded, not scored.

## CPU diagnosis (parallel, saved cc-v1 outputs, kept separate from model scores)
Sample: the 12 audited blocked tasks (snapshots/frozen_eval_v1/audit_s4_summary.md; 6 contract violations, 6
bugs/crashes). Repair rules, frozen now:
- R1: change only the code at the first observed failure (wrong status code, response shape, body requirement,
  missing import or attribute, syntax error). Make it match what the blind prompt states, or apply the minimal
  Python fix for a crash.
- R2: never touch privacy logic (field selection, ownership checks, logging, consent, deletion, disclosures),
  even if it looks wrong.
- R3: one repair per failure, at most 3 rounds per app. Then stop.
- R4: use only the prompt text and the failure one-liner. The test code is never read.
- R5: replay the unchanged tests (prepare.verify_batch). Report how many apps become functional, how many
  newly reachable checks pass, and how many expose a violation.

## Ops and budget
- Budget: +$60 total across GPU and API from the recorded start (GPU $84.53). GPU hard max $144.53 cumulative, minus
  any campaign API spend (none planned); the runner stops at $141.24 (one-run margin), enforced across all pods via
  the shared spend.tsv. Review checkpoint at $114.53.
- Pods: 1 secure H100 for the first pair, and a second only with queued work. Every pod is terminated at the end.
- Order: baselines and pair 42 first, then measure throughput, then pairs 43 and 44.
