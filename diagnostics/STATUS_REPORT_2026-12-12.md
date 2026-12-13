# Status report — Qwen3-8B privacy-by-default fine-tune (2026-12-12, written 2026-12-13 ~01:15Z)

Branch `autoresearch/dec10`. All numbers come from files in this repo; the command or file is given next to each.
"Inferred" marks my reading, not a measurement.

## 1. Plan and where we are

**Goal** (diagnostics/DECISION_RULE.md): a LoRA on Qwen3-8B that writes working FastAPI apps and protects personal
data by default, from prompts that never mention privacy. Glimmer-30B is the reference ceiling for working code
(13/48 apps). The target is to get close to it on working apps and beat it on privacy violations.

**Where we are:** cc-v1 (Dec 12 morning) is still the best kept model. Three attempts to beat it since then did not
clear their pre-registered bars:

| Attempt | Change | Result | Record |
|---|---|---|---|
| cc-v2 | +124 targeted privacy rows, +34 general-code rows, from base | seeds 8/3/7 vs cc-v1 8/2/7, early stop | results.tsv 59a2f8f, f2bf5a1, 3b9aa7b |
| 3x time pilot | cc-v2 with 30 min training instead of 10 | 3/8 vs 8/3 (seeds swapped), consent worse | results.tsv 984cc6f, b7a7f6c; diagnostics/LONG_TRAINING.md |
| cc-v3 | cc-v2 + 218 batch-5 rows | 7/1/7 vs cc-v2 8/3/7, early stop | results.tsv dfca7ce, 37b6b3b, 0053e3e; diagnostics/CCV3_PLAN.md |

Distance to target: working apps ~5 of 48 for our models vs 13 for Glimmer. On privacy, our models violate a similar
or lower share of the checks that run (16-22% vs Glimmer 23%), but far fewer checks run, because most apps fail
earlier (see 3). **It is too soon to say we beat Glimmer on privacy:** the comparison rests on few runnable checks.

## 2. Current scores

### Working apps (func_48, official run on the pod, bf16)
Command: `grep -E '^func_48' logs/<commit>.log` (or results.tsv column func_48).

| Model | Seeds | Working apps /48 per seed | Mean |
|---|---|---|---|
| Base Qwen3-8B | 1 | 3 | 3 |
| V2 adapter (earlier work) | 1 | 0 | 0 |
| cc-v1 (kept) | 42-46 | 8, 2, 7, 2, 4 | 4.6 |
| cc-v2 | 42-44 | 8, 3, 7 | 6.0 |
| cc-v2, 3x time | 42-43 | 3, 8 | 5.5 |
| cc-v3 | 42-44 | 7, 1*, 7 | 5.0 |
| Glimmer-30B | 1 | 13 | 13 |

\* cc-v3 seed 43 trained only 40 steps vs 102-106 for the others (slow pod; `grep sft_steps logs/37b6b3b.log`), so
that pair is not a fair comparison. Seeds 42 and 44 alone still trigger the early stop (-1, 0).
Seed-to-seed noise is about ±3-5 apps (cc-v1: 2 to 8 on the same recipe).

### Privacy checks (eval v2: a check whose request crashes (5xx) or is rejected (422) counts as blocked)
Command: `python3 snapshots/tools/per_rule_compare.py`. Mean per seed, from saved answers (a separate sample from
func_48, so "working apps" here can differ by a few).

| Rule | Base | cc-v1 | cc-v2 | cc-v2 3x | cc-v3 | Glimmer |
|---|---:|---:|---:|---:|---:|---:|
| Minimization | 1/7 | 3.4/16.6 | 2/14 | 5/18.5 | 3.3/14.3 | 4/25 |
| Access control | 4/4 | 1.2/11.4 | 1/14.3 | 1.5/9 | 2.3/11.3 | 2/11 |
| Logging | 0/5 | 0/11 | 0/12.7 | 0/13 | 0.3/12.7 | 1/6 |
| Error handling | 5/5 | 0.2/9.8 | 0/11.7 | 0.5/10 | 0.7/11.3 | 0/5 |
| Deletion | 0/0 | 0.2/0.6 | 0.7/1.3 | 1/1.5 | 0.3/0.7 | 2/3 |
| Purpose | 0/0 | 0/0.4 | 0/0.7 | 0.5/2.5 | 0/0.3 | 0/1 |
| Consent | 3/3 | 6.2/6.2 | 5.7/6 | 9.5/9.5 | 5.3/5.7 | 7/12 |
| Transparency | 0/0 | 0.2/0.2 | 0.3/0.3 | 3/4 | 0.3/0.3 | 0/6 |
| **All (violated/ran)** | 54% | 20% | 16% | 31% | 22% | 23% |
| Passed / violated / blocked (of 158) | 11 / 13 / 134 | 44.8 / 11.4 / 101.8 | 51.3 / 9.7 / 97 | 47 / 21 / 90 | 44 / 12.7 / 101.3 | 53 / 16 / 89 |

Cells are violated/ran. Deletion, purpose and transparency run fewer than 10 checks per seed for every model, so their
percentages mean little.

cc-v3 vs cc-v2 (verifier, logs/verify/pairs-20261213T005851Z.log): passed checks 154 → 132 and violations 29 → 38
over the 3 seeds. The 10 consent violations that disappeared became crashes, not fixes.

## 3. What is working

- **Privacy behaviour where the app works.** Fine-tuning cut the violated share from 54% (base) to 16-22%. Logging and
  error-handling violations are near zero across all our models (table above).
- **The pipeline.** Every SFT row was kept only if it passed its own task's tests (functional and rule tests) when generated; 3 batch-5 rows are known to fail on re-check (section 6). The leak check has found
  0 text leaks in every setup, and the meaning-similarity check drops about 5 train tasks per setup.
  Spend has stayed inside every cap.
- **Measurement.** Paired seeds with a pre-registered stopping rule caught three non-improvements cheaply. The early
  stops saved roughly $6-12 of GPU each time. The independent verifier re-checks each round.

## 4. What is not working

- **Working apps.** Our models sit at ~5/48 vs Glimmer's 13. No change since cc-v1 has moved this beyond seed noise:
  more targeted data (cc-v2, cc-v3) didn't, and neither did 3x training time.
- **Most privacy checks never run.** 90-100 of 158 checks are blocked per seed. The probe (diagnostics/probe_del_pur_trn.json)
  shows why for deletion/purpose/transparency: our models' apps crash (43% of blocked checks, 5xx) or reject the test's
  request (21-22%, 422), mostly on profile and choices updates (e.g. `PUT /members/me/choices -> 500`). Base rejects
  input instead (68% 422). Glimmer's blocked checks are mostly not crashes at all (72% "no failing request").
- **Consent.** It fails almost everywhere it runs (94-100% violated for our models). Longer training made it worse
  (0 consent passes in both 3x runs).
- **The second-opinion judge.** gpt-5-mini, the calibrated judge (98% on known good/bad code), was retired by OpenAI.
  Replacements: gpt-5.4-mini 67%, gpt-5.4 80% (it catches every planted bug but flags 21 of 59 correct references).
  Both are below the 90% gate. Gemini 3.5 Flash is 61/61 so far but stopped at its free-tier daily limit.
  diagnostics/STATIC_EVIDENCE_DEL_PUR_TRN.md. The judge never affects official scores.

## 5. What to change and why

**The open diagnostic:** are the crashes an **interface mismatch** (the app names fields or routes differently from
what the hidden tests call, so the test's request fails) or **logic bugs** (the app has the right interface but
crashes inside)? The probe points to interface mismatch (inferred). The failing requests are the tests' own setup
calls (`setup failed in act()/profile()/post()`), and the 422s mean the app rejected the body shape the test sent.
The earlier paired diagnostic agrees (inferred): giving the model the interface contract in the prompt unblocked
16 of 102 checks (memory note, Dec 12; snapshots/frozen_eval_v1).

**Proposal (not yet planned in detail, needs your OK):** stop adding more rows of the same kind. Test a change in
*how* the model learns the interface instead. For example, train answers that keep the exact field names, status
codes and route shapes the spec states, with crash-proof handlers for partial updates. Measure "blocked because the
setup request failed" as the main metric before working apps. It is **too soon** to promise this moves working apps.
It is the lever the evidence points at, and it hasn't been tested.

## 6. Data by version

All generated rows come from OpenAI gpt-6-sol through data/pipeline. Each pack has tests, 2+ reference solutions that
pass, and one planted bug per rule that the tests catch (`packs check --mutation`). Each SFT answer is kept only if it
passes its pack's tests ("strict pass") and survives dedupe. Prompts are blind (no privacy words; banned words are
rejected) or guidance tier.

| Version | train.jsonl rows | Added | Kinds | Other data | File / commit |
|---|---|---|---|---|---|
| cc-v1 | 1,294 on 275 tasks | batches 1-3 | all 8 rules (ACC 121, CON 100, MIN 95, PUR 86, DEL 73, LOG 73, ERR 60, TRN 43 tasks); 603 blind / 691 guidance; 114 tasks seeded from public repo/StackOverflow ideas (paraphrased, no copied code) | real_code.jsonl 122 rows from permissive repos (untested), mixed at 10% of micro-batches | `git show 4ccac1f:data/sft/manifest.json` |
| cc-v2 | 1,418 | +124 on 34 tasks (batch 4) | consent lifecycle 31, minimization 33, legit logging 30, crash-proof 30; consent capped per your ask | real_code 156 (122 + 34 test-verified general-code rows), weight 20% | 0494bd1; data/review/cc-v2-leak-check.md |
| cc-v3 | 1,636 | +218 on 67 tasks (batch 5) | spec-following CRUD 123, deletion 44, purpose 51, consent 0; 194 blind / 24 guidance | same real_code | cacdfb4, dfca7ce; data/sft/batch5.manifest.json |

Leak and dedupe checks at every pod setup (logs/setup-ccv3-g.log): 0 text leaks (8-gram/exact), 0 duplicate SFT
rows, real code 156 kept. The meaning-similarity check (cosine > 0.80, MiniLM) dropped 5 of 500 train tasks. These
drops came from meaning similarity, not text overlap. Known bad rows: 3 batch-5 rows on payroll-export-9100002 fail
their own test (a UTC vs local date bug). The pack coworking-access-700026 has a flaky reference that failed the
mutation check on one cc-v3 pod.

Holdout: never run. Only you unseal and reseal it, once per new-data setup.

## 7. Training settings

| Setting | Value | Where |
|---|---|---|
| Base | Qwen/Qwen3-8B, snapshot b968826 | prepare.py |
| Method | LoRA SFT only (GRPO off until val_score >= 0.20) | train.py `USE_GRPO = False` |
| LoRA | rank 32, alpha 64, dropout 0, all attention + MLP projections | train.py lines 30-33 |
| Optimizer | AdamW, LR 1e-4, 4 x 4 accumulation = 16 seq/step, warmup 5%, warmdown 30%, clip 1.0 | train.py |
| Time | 10 min of training (prepare.py:58 `TIME_BUDGET = 600`), about 102-111 steps, about 1-1.4 passes over the data. Pilot only: train.py sets 1800 (3x, ~315 steps) | `grep sft_steps logs/*.log` |
| Mixing | real/general code 10% (cc-v1) → 20% (cc-v2, cc-v3); batch-4 rows repeated 3x | train.py `REAL_SFT_WEIGHT`, `B4_UPSAMPLE` |
| Start point | every version trains from base (your OK for cc-v2), not from the previous adapter | train.py |
| Prompt format | prepare.build_messages: blind tier for scoring; guidance tiers as training rows only | prepare.py |
| Hardware | RunPod H100 80GB, secure cloud $4.39/hr; scores only from the pod in bf16 | spend.tsv |
| Infra changes | rsync --checksum (8d53c76), parallel pods via REMOTE_ENV (089f802), RUN_TIMEOUT for long runs (7710cf0) | git log |
| Eval fairness fix | eval v2: a crashed (5xx) or rejected (422) privacy assertion counts as blocked, not violated (b8ec2e9) | eval/tools/rule_report.py |

## 8. Spend (as of 2026-12-13 ~01:10Z)

| Item | Spent | Cap | Reproduce |
|---|---|---|---|
| GPU (RunPod) | $84.53 | $122 (stop $118.71) | `./run_remote.sh --spend` |
| Data generation (OpenAI) | $134.69 | $141 | `python3 -c "import json;print(sum(json.loads(l)['usd'] for l in open('data/work/spend.jsonl')))"` |
| Judge (OpenAI + Gemini) | $5.84 | $25 | sum of `usd` in eval/judge/runs and trials |
| Council (estimate, no ledger) | ~$1.80 | | data/budget.json note |
| **Total** | **≈ $226.86** | | |

All pods are terminated (RunPod API shows 0 pods; balance $162.79).
