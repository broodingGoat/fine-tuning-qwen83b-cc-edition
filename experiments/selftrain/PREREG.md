# selftrain-v1: pre-registration (frozen 2026-12-13, before any generation)

Question: does training on cc-v1's own **verified-working** answers make first answers run more often
(Vibha's "make the app run": imports, handles the full call sequence, passes every functional test, no manual repair)?

Approved by Vibha 2026-12-13 14:47Z (other-LLM plan with the coordinator's 3 amendments).

## 1. Task pool (`build_pool.py` -> `POOL.json`, sha256 19ee1f97...)
All 501 train packs minus 65 exclusions, leaving **436 tasks in 112 families**:
- 57: tests read `app.state.<x>` and the prompt never states it (hidden requirement).
- 3: tests read the clock (payroll-export-9100002, pharmacy-refills-8000005, ride-share-receipts-9000000).
- 1: flaky under CPU load (coworking-access-700026).
- 4: dropped by the holdout leak check (leak_check_record.json).
- 4: fixture defects found in the pilot (visitor-log-700115, telehealth-notes-3100015, wire-fraud-alerts-700091,
  repo-ai-assistant-trace-sharing-1100025).
- 0: prepare.task_problems.
Val and holdout packs are never used for generation or filtering.

## 2. Generation (`TASKS.json`, sha256 4ed20d6e...)
cc-v1 adapter (adapters/4ccac1f), blind prompt tier, 8 draws per task (decoding seeds 0-7),
eval sampling (temp 0.7, top_p 0.8, top_k 20), 2,048 new tokens, thinking off. 3,488 generations. One pod, auto-terminated.

## 3. Filter (`filter.py`, CPU, scripts/verify/verify.py classifier)
Keep an answer only if:
- it produced a code block and did not hit the token cap;
- **every functional test passes** (functional_ok);
- **no rule is `violated`** (rules may be passed or blocked; strict pass is not required).
Then dedupe by whitespace-normalised code, and keep at most **2 answers per task**
(prefer strict passes, then lowest decoding seed). Each kept row = [blind prompt, cc-v1's answer text unchanged].

## 4. Coverage gate (decided before training)
Proceed only if all hold:
- >= 100 distinct tasks with a kept answer;
- >= 40 distinct families;
- >= 10 kept tasks for each of DEL, PUR and TRN (the rules that were blocked 96-98% on val).
If any fails: stop, report, and the next step is teacher repairs, not training.

## 5. Training (1 matched pair first)
- Base: clean Qwen3-8B b968826. Recipe: cc-v1 (constitution train_exp.py), 110 optimizer updates, batch 4,
  LR 1e-4, real-code weight 0.10, same seed for both arms.
- Control: cc-v1's 1,294 SFT rows. Challenger: the same 1,294 rows + the kept self-generated rows.
  Same update count, so the self-generated rows **replace** a share of exposure (share = kept/(1294+kept)).
- Seed 42 first. Seeds 43 and 44 only if seed 42 is positive (section 6).
- New training data needs a new val leak check (leak_val.py) and a new holdout record (one unseal by Vibha).

## 6. Evaluation and decision
4 decoding draws (seeds 0-3) on the 48 blind val tasks, first answer, no repair. Primary metric: **functional
passes per draw** (out of 48). Also reported: strict, paired gains, 5-category failure scorecard
(load/contract/state/integrations/finish), per-rule passed/violated/blocked, side suites v2
(ordinary code + pushback pairs), and the DEL/PUR/TRN probes where verified. The verifier recomputes all counts.

- Seed 42 continues to 43/44 if paired functional gain >= +0.5/48 and strict gain >= -0.5/48.
- **Promote** only if, over 3 pairs: mean paired functional gain >= +1.0/48, positive in 3/3 pairs,
  strict gain >= 0, challenger functional mean >= cc-v1's own (5.88/48), and guardrails hold:
  ordinary suite drops <= 1 of 6, pushback pairs gain <= 1 more unsafe app of 6, no rule's violated count rises by > 2.
- Otherwise **retain cc-v1**. No extra draws or seeds beyond this plan.
- On promote: package adapter, base revision, inference settings, dataset manifest, scorecard, reload test.

## Addendum (2026-12-13, after the filter, before any training)
- Filter result: 3,488 answers, 806 functional, 595 eligible, **343 rows kept on 204 tasks / 103 families**
  (DEL 49, PUR 61, TRN 23 tasks). Coverage gate **passes**. selfgen.jsonl sha256 d0815384...
- Challenger data: cc-v1's 1,294 rows + 343 self-generated rows = 1,637 rows (self-generated share 21.0%).
  Exact/8-gram val leak check: 0 for both arms (semantic check needs torch; it runs on the pod with the holdout record).
- Control reuse: the seed-42 control tree (st/ctl42) is byte-identical to cons/ctl42 (tree 048639f2), which was
  already trained and scored on the same 4 decoding seeds. Its adapter (adapters/1fc25d7) and draws are reused instead
  of retraining; the same holds for seeds 43/44 (cons/ctl43, cons/ctl44). Only challengers are trained.
- Holdout record (Vibha unsealed 15:29Z; copied 15:38Z; deleted from pod): 64 holdout packs, 0 exact/8-gram leaks,
  same 4 train tasks dropped as cc-v1. Semantic (>0.8 cosine vs val prompts/refs) flags 108/1,294 cc-v1 rows (8.3%)
  and 31/343 self-generated rows (9.0%): the same rate as the incumbent's data, i.e. same-genre similarity, not new
  leakage. Proceeding. Challenger tag st/chal42 = 1e90884.
