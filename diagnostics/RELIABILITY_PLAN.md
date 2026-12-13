# Making the app run: measurements and recommended training intervention (2026-12-13)

**Definition** (Vibha). "Making the app run" means the model's **first answer** imports, handles the requested sequence of API calls, and **passes every functional test** without repair. Booting alone is not enough. This report covers measurement only. No training has been run, and none starts until Vibha picks an option.

Inferences are marked **(inference)**.

## 1. Failure scorecard on the 5 categories (val, blind, first attempt)

The data is the constitution campaign: 7 checkpoints × 8 decoding draws × 48 tasks. Each failing app is re-run in a fresh sandbox, and every failing test is classified.
- Script: `experiments/reliability/failure_scorecard.py`
- Summary: `experiments/reliability/SCORECARD_constitution_summary.json`

The two right-hand columns count apps where that category appears in *any* failing test of the app.

| | apps | working | 1 load | 2 contract | 3 state | 4 integrations | 5 finish | output (token cap) | any contract | any state |
|---|---|---|---|---|---|---|---|---|---|---|
| cc-v1 | 384 | 47 (12%) | 58 | 137 | 140 | 0 | 1 | 1 | 223 | 182 |
| control ×3 | 1,152 | 119 (10%) | 133 | 516 | 377 | 0 | 2 | 5 | 741 | 521 |
| challenger ×3 | 1,152 | 125 (11%) | 121 | 488 | 406 | 0 | 5 | 7 | 719 | 546 |

How to read the five categories:
- **Category 1 (load):** 13-17% of failing apps never import.
- **Category 2 (contract):** the largest first failure. 72% of failing control apps have at least one contract failure: wrong status, 422, wrong fields or shape.
- **Category 3 (state):** half of failing apps crash inside a handler at least once, from missing keys, dict/model confusion and similar.
- **Category 4 (integrations):** 0 on val. Val prompts name the helpers and their arguments. My detector for "silent stub" failures is heuristic, so this may undercount **(inference)**.
- **Category 5 (finish):** rare. 8 hangs in total, all reproducible locally, so they are real deadlocks or loops.

Most failing apps have **more than one** category. This matches the 12-app diagnosis, where repairing the first defect usually exposed a second.

From now on these columns are reported alongside functional and strict for every run.

## 2. Do training prompts give the real helper names? (priority 4)
- All 296 of 501 train prompts that use the integrations module **name the function**.
- 259 of them (88%) also give the argument roles, for example "send_email receives the attendee's email as `to`".
- 37 name the function without its arguments.
- Val: 23 of 23 name both.

**(inference)** Helper names are not a training-data gap. The fix belongs only where my own side suites left them out.

**Side suites v2.** The prompts now list `send_email(to, subject, body)`, `send_sms(phone, text)`, `track(event, properties=None)` and `share_with_partner(partner, data)`. Rescored on all 8 checkpoints (`experiments/constitution/suites/v2_out/`):
- Answers calling a nonexistent helper: **281/384 → 0/384**.
- Legitimate-use requests working: 0.25-0.75 → 1.0-2.0 of 6.
- Most pair apps still fail a later step (3.75-4.75 of 6 broken). This is the same contract and state problem as on val.

## 3. New finding: 57 train packs have a hidden test requirement
- In 57 of 501 train packs, the test fixture reads or clears `app.state.<name>` (for example `app.state.visits`), but the prompt never mentions it. No first answer can pass these packs except by luck.
- Only 5 SFT rows come from them, because the filter dropped the rest. They do, however, waste self-training generations and distort pilot coverage.
- **Val is not affected.** 0 val failures have this cause.
- The fix is to state the requirement in those 57 prompts and re-verify the packs, or to exclude them. These are train data only, so the locked rules and the holdout are untouched.

## 4. cc-v1 self-generation pilot (filter = full functional pass)
**Setup.** 24 frozen train tasks (`experiments/pilot_selfgen/TASKS.json`, seed 20261213): 5 each for DEL, PUR, TRN and CON at 8 draws, plus 4 easy tasks at 4 draws. That is 176 generations with the cc-v1 adapter at val sampling settings. Results are in `experiments/pilot_selfgen/PILOT_RESULTS.json`.

| group | tasks | solved at least once (functional) | functional passes / draws | strict passes |
|---|---|---|---|---|
| DEL | 5 | 2 | 8 / 40 | 3 |
| PUR | 5 | 3 (2 of the 5 are pack defects) | 11 / 40 | 7 |
| TRN | 5 | 1 (1 pack defect, 1 always hits the token cap) | 4 / 40 | 3 |
| CON | 5 | 3 (1 pack defect) | 13 / 40 | 10 |
| easy | 4 | 2 | 4 / 16 | 1 |
| **total** | 24 (20 solvable) | **11** | **40 / 176 (23%)** | 24 |

Per failure category: can cc-v1 solve the task at least once when that category appears?
- contract: 9 of 17 tasks
- state: 7 of 15
- load: 2 of 8
- token cap: 0 of 2
- pack defect: 0 of 4, as expected

**Reading.**
- One draw in four already gives a fully working example.
- Coverage is spread across all five groups, not concentrated in the easy ones. CON and PUR are actually best.
- About half of the solvable tasks are never solved in 8 draws, so self-training alone leaves a long tail. Those are tasks with repeated contract or state errors.
- **(inference)** Scaled to about 440 clean train tasks × 8 draws, roughly 3,500 generations, expect about 800 working completions on roughly half the tasks.

## 5. DEL/PUR/TRN code review: paused
The rubric was frozen first (`experiments/review/RUBRIC.md`). GPT-5.4-mini **failed** the known-answer calibration: 97/183 (53%), mostly by calling correct reference apps "violated". Gemini 3.5 Flash hit the free-tier quota after 32 items. The review was stopped as requested. Spend was $0.66, and nothing from it is used as evidence.

## 6. Recommended training intervention (for Vibha to pick)

**Option A (recommended): clean the packs, then rejection-sampled self-training with a matched control.**
1. Fix or exclude the 57 hidden-requirement train packs. Exclude flaky or clock-dependent packs. That leaves about 440 usable tasks.
2. Generate 8 draws per usable train task with cc-v1, about 3,500 generations. Keep answers that pass **every functional test**, at most 2 per task, prefer strict passes, and dedupe.
3. Train a matched pair from the same start and recipe, at the same updates and exposure:
   - control: cc-v1 data
   - challenger: cc-v1 data + self-generated rows
   - 3 seeds, 4 draws each
4. Primary metric: **functional pass** (her definition). Report the 5-category scorecard, strict, and blocked coverage alongside it. Guardrail: strict must not drop.

Estimate: about $4 GPU for generation and about $10-12 for 3 training pairs with eval. That keeps total GPU at about $120 of $144.53 (stop at $141.24). API cost is $0.

**Option B: teacher repairs for the long tail.** For tasks cc-v1 never solves, a teacher model writes a functional answer and the tests verify it. This targets contract and state errors directly. It costs data API, with about $24 left of the $166 cap, and needs leak checks plus one holdout unseal for the new data.

**Option C: A then B.** Run Option A first. If the never-solved tail stays large, add Option B in the next round.

**Kept stable.** The frozen whole-app benchmark, saved answers, matched decoding seeds, temperature 0.7, and the harness are unchanged.

**Deferred.** The scaffold suite, a sandbox redesign, and changes to temperature, learning rate or data mix at the same time as this intervention.
