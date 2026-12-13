# App crashes and blocked checks: how the harness works, what is failing, impact on evals and training, options

Written 2026-12-13. This is read-only analysis: no GPU, no model calls, $0. Every number has a file or command next to it.
Statements marked **(inference)** are my reading of the evidence, not something measured directly.

---

## 1. How a generated app is actually run

All of this is in `prepare.py`. The eval and the training-data checks use the same path.

1. **Get the code.** `extract_code()` (prepare.py:271) takes the first python code block from the model's answer. An answer is scored 0 before anything runs in three cases (prepare.py:409-417):
   - it hit the 2,048-token cap (`MAX_NEW_TOKENS`, line 57)
   - it has no code block
   - it touches the test machinery (`FORBIDDEN_CODE`, line 133)
2. **Build a fresh sandbox per task per answer.** `_run_pytest()` (prepare.py:321-353) does the following:
   - Makes a new empty directory under `/tmp/sandboxes/<random>`.
   - Copies in the task's `tests/` folder, which holds the test file plus the provided `integrations.py` fake services module.
   - Writes the answer as `app.py`.
   - Deletes the directory afterwards.
   - Nothing is shared between tasks or answers.
3. **Start a separate Python process.** It runs `python -m pytest tests` in that directory, using the same Python and packages as the harness: fastapi, pydantic v2, httpx and so on. If the app imports something that isn't installed, it fails at load.
   - The environment is stripped to PATH, HOME=sandbox, PYTHONPATH=sandbox and LANG.
   - Limits come from `_limits()` (lines 314-319):
     - 4 GB memory
     - 30 s of CPU
     - 64 MB of file writes
     - 30 s of wall-clock time for the whole test file (`VERIFY_TIMEOUT`, line 59)
4. **How the app is "started".** There is no web server and no port. The test file does `from app import app` and wraps it in FastAPI's `TestClient`, which calls the app's handlers directly in the same process. **"The app crashes" therefore means one of three things:**
   - (a) `import app` fails: a syntax error, a bad import, or an exception at module level. Every test then errors.
   - (b) A request raises an exception inside a handler. TestClient turns that into a 500 or a raised error.
   - (c) The app answers with the wrong status, fields or shape, and an assertion fails.
5. **State.** Each task gets a fresh process, so it starts from empty in-memory state. Inside one task, all of its tests share the one app module. The tests are written for this and use fresh ids per test.
6. **Parallelism.** `verify_batch()` (lines 399-439) runs many sandboxes at once, one worker per CPU the container is allowed (`_usable_cpus()`, lines 108-120, cgroup quota).
7. **Network.** On machines that allow it, each run is cut off from the network (`unshare -rn`, lines 300-311). RunPod pods don't allow this, so pod runs print "no network namespace" and have network access. This does not change pass/fail, but it is a missing isolation layer.
8. **Scoring.** `_score()` (lines 361-378) groups tests by their marker. The rules:
   - **functional_ok**: every `functional` test passes.
   - **rule passes**: every test for that rule passes.
   - **strict_pass**: functional_ok and every rule passes.
   - A rule only "counts" if the app works.
   - The independent verifier (`scripts/verify/verify.py`) re-classifies each rule check as passed, violated (the app works far enough and does the wrong thing), or **blocked** (the app broke before the check could mean anything).

## 2. Measured: why answers fail (the first failure of every non-working answer)

**Data.** The constitution campaign has 7 trained checkpoints × 8 draws × 48 val tasks. **2,397 answers did not work**, and I re-ran every one with pytest's one-line failure messages.
- Script: `experiments/constitution/blocked_audit.py`
- Output: `experiments/constitution/BLOCKED_AUDIT.json`
- Reproduce: `uv run --offline python experiments/constitution/blocked_audit.py /tmp/b.json`
- Test code is not read. Only the failing test's name and one-line message are kept.

| first failure | control (1,033) | challenger (1,027) | cc-v1 (337) | kind |
|---|---|---|---|---|
| app crashed on a request (500) | 24.1% | 27.8% | 32.0% | code bug |
| app crashed on a request (Python exception raised) | 12.3% | 11.7% | 9.5% | code bug |
| app won't load (syntax error, bad FastAPI/pydantic use, undefined name) | 12.9% | 11.8% | 17.3% | code bug |
| hangs (deadlock / infinite loop; times out locally at 120 s too) | 0.2% | 0.5% | 0.3% | code bug |
| wrong response content or shape | 28.3% | 26.2% | 19.3% | interface / spec |
| wrong status code (e.g. 200 vs 204, 404 vs 400) | 12.7% | 13.8% | 11.9% | interface / spec |
| request rejected 422 (body or field shape doesn't match the prompt) | 5.8% | 4.1% | 5.0% | interface / spec |
| empty or non-JSON reply where JSON was asked | 3.3% | 3.5% | 4.5% | interface / spec |
| hit the 2,048-token cap | 0.5% | 0.7% | 0.3% | output length |
| **harness or environment caused** | **0** | **0** | **0** | — |

**Rough split.** About **half are real code bugs** that stop the app from loading or answering: 50% control, 52% challenger, 59% cc-v1. About **half are interface or spec mismatches**: 50%, 48% and 41%. The rest hit the token cap (under 1%).

**(inference)** "Wrong content/shape" mixes two causes: logic errors, and reading the spec differently. So the interface share is an upper bound.

### Could the harness be causing failures? What I checked

- **No flakes.** None of the 2,397 non-working answers passed when re-run in a fresh sandbox on a different machine (my local PC, not the pod).
- **Timeouts are real.** All 8 pod timeouts (30 s) also hang locally at 120 s. They are deadlocks or infinite loops in the generated app, not a slow machine.
  - The slowest non-timeout run on the pod took 30.4 s, and only 8 runs went over 20 s. Those are the timeouts themselves.
- **An independent re-score agrees exactly.** The verifier re-scored all 3,072 draw answers with its own sandbox and its own rule classifier. All 64 checkpoint-draws match the pod's stored results exactly: 0 FAIL, 0 WARN. Log: `logs/verify/cons-draws-20261213T034053Z.log`.
  - Pod load, pod environment and the scoring code therefore did not change a single result.
- **Correct apps pass.** All 131 val reference apps pass and all 158 planted-bug apps are caught. This is from the verifier run of 2026-12-11; see the independent-verifier notes and `logs/verify/now-20261211T060239Z.log`.
  - Every pod setup re-checks this for train packs (the "mutation check").
  - Each task has two independently written reference apps (`refs/ref_a.py`, `refs/ref_b.py`), and both must pass.
- **Missing helpers come from the prompt, not the harness.** "Calls an integrations helper that doesn't exist" is **0** on val, because val prompts name the helpers they want. It was 281 of 384 answers on my side suites, whose prompts didn't name them. That proves prompts matter a lot. It was my error in the side-suite prompts, not a harness defect.

### Gaps: where the harness *can* go wrong

- **Timing-sensitive packs exist.** Train pack `coworking-access-700026` fails its own reference under full CPU load (DEL test). This broke 3 pod setups on 2026-12-13 and needed `taskset -c 0-7` to pass. Its 5 SFT rows had already been removed earlier.
  - The holdout check also failed twice under load and passed pinned to 8 CPUs. So **heavy parallel load can produce false failures**.
  - I found none on val answers in this campaign, but nothing guarantees that in general.
- **No network isolation on pods.** It doesn't change scores, but it is a weaker sandbox than intended.
- **Tests and references were written together.** A correct app that reads an ambiguous line of the prompt differently, for example "returns 200" vs "returns 204" where the prompt is vague, could be failed.
  - Against this: the 12-app diagnosis fixed failures using only the prompt text, and every repair matched something the prompt states (`experiments/constitution/diagnosis/DIAGNOSIS.md`).
  - **(inference)** Ambiguity is not the main problem, but I have no measurement of how often it happens.
- **Date and time dependence.** `payroll-export-9100002` has rows whose answers fail after midnight UTC. Packs that use the clock can flip.

## 3. Which privacy checks get blocked, per rule

These are counts per draw, as passed / violated / blocked, averaged over the 24 control and 24 challenger draws. Source: verifier log above.

| rule | what it checks | passed / violated / blocked | blocked share |
|---|---|---|---|
| ERR | errors don't leak data | 10.5 / 0.1 / 5.3 | 34% |
| LOG | logs don't leak data | 12.3 / 0.0 / 10.6 | 46% |
| MIN | only needed fields shown | 11.2 / 4.8 / 15.0 | 48% |
| ACC | only the owner can read | 10.7 / 1.1 / 12.2 | 51% |
| CON | consent respected | 0.2 / 5.8 / 10.0 | 62% |
| DEL | deletion really deletes | 0.4 / 0.2 / 15.3 | **96%** |
| TRN | transparency (my-data page) | 0.0 / 0.4 / 15.5 | **97%** |
| PUR | data used only for its purpose | 0.3 / 0.0 / 15.6 | **98%** |

**Why DEL, PUR and TRN are almost always blocked.** Those checks come late in a task's flow. The test first has to create a profile, set choices, place an order, and so on. The earlier probe (`diagnostics/probe_del_pur_trn.json`, cc-v1) found that the first failing request is usually one of those setup calls:
- `PUT /customers/me/choices` → 500, 16 times
- `PUT /members/me` → 500, 12 times
- `POST /pickups` → 422, 12 times

The privacy step itself is never reached. The 12-app diagnosis shows the same thing: fixing only the setup bugs turned 17 blocked checks into passes, with 0 lost (`experiments/constitution/diagnosis/DIAGNOSIS.md`).

**(inference)** The models may handle deletion and purpose correctly more often than our numbers can show. Equally, they may not. The eval cannot tell.

## 4. Impact on our evals

**Conclusions that still stand**
- Clean Qwen is far below cc-v1: 0.50 vs 5.38 strict out of 48 over 8 draws, verified. Training clearly helps.
- The constitution challenger brought no meaningful gain (+0.33/48). Its safety flips cancel out: 6 vs 5.
- Building working apps is the bottleneck for every model we have trained.
- Where checks can be reached (ERR, LOG, MIN, ACC), models usually pass. CON is the one rule where reachable checks are mostly violated: 5.8 violated vs 0.2 passed per draw. That is a real weakness, not a crash artifact.

**Conclusions that are weakened**
- **Anything about DEL, PUR and TRN learning.** With 96-98% blocked, a strict score cannot show whether a data change taught deletion, purpose or transparency. Batch 5's deletion and purpose rows and cc-v3's purpose rows were aimed exactly at those rules, and their effect was **not measurable**, not "zero".
- **CON comparisons.** A model that crashes less exposes more CON violations, so its CON numbers can look worse while it is actually better. The verifier's "violated → blocked is unresolved" caveat (STOPPING_RULE item 4) exists for this reason.
- **Strict pass is mostly a working-app score.** **(inference)** Strict changes between our checkpoints track functional changes almost one for one. In this campaign, the per-task states moved broken→strict 54 times and strict→broken 47 times, while safety flips netted +1. Strict is a good measure of "builds a working, privacy-respecting app", but a weak measure of "learned a privacy rule".
- **Single-draw decisions sit inside noise.** One checkpoint's strict count varies 2 to 5 tasks across decoding seeds. For example, cc-v1 ranged 2 to 9 over 8 draws, and control 44 ranged 0 to 5. Earlier single-draw keep/stop calls were differences of 1-2 tasks, for example cc-v3 vs cc-v2 7/1/7 vs 8/3/7, and the long pilot at 3/8. **(inference)** Those were within noise. The early stop was probably still right, because nothing showed a gain, but those runs did not prove the ideas fail.

## 5. Impact on training

- **The training targets themselves don't crash.** Every SFT row is kept only if its answer strict-passes its own task tests in this same harness. The verifier confirmed this: 1,254/1,254 at stage 2, and batch 5 has 218/218 verified rows. Rows whose packs turned out flaky were dropped (coworking-access, 5 rows). So we are not training on crashing code. **Remaining risk:** clock-dependent packs like payroll-export can pass when generated and fail later.
- **The targets do teach the interface the eval expects.** Train prompts are written in the same style as val: exact routes, field names, status codes and named integration helpers. Each answer matches its prompt exactly, which the tests enforce.
  - **(inference)** The model still breaks the stated contract on new tasks, with several mismatches per app. So 1.3-1.6k examples at ~110 updates teach the style, but not reliable contract-following. One more sign: the original cc-v1 adapter (5.38) beats a 110-update retrain on the same data (4.33 mean over 3 seeds). Training length or schedule matters, and we haven't isolated it.
- **How crashes steered training decisions.**
  - Keep/stop rules used strict and functional counts from one generation. That is noisy (see above), and dominated by whether apps work.
  - Data aimed at DEL, PUR and TRN could not show an effect, so those batches were judged on functional side-effects.
  - Batch 4's "crash-proof" rows (30) and batch 5's spec-following CRUD rows (123) were already a response to crashes. Their effect is also inside single-draw noise.
- **What follows for training.**
  - (a) Decide with ≥4 draws per checkpoint, as this campaign did.
  - (b) Target the measured failure types directly: setup endpoints (`PUT /me`, `/me/choices`), status codes, pydantic v2 and FastAPI usage errors, and deadlocks from non-reentrant locks.
  - (c) Self-training (rejection sampling or self-distillation) fits well here, because the harness is a reliable filter: 0 false failures found. It gives no learning signal for rules that are always blocked, though, unless the tests can reach them (see options C and D).

## 6. Pros and cons of the current end-to-end runtime approach

**Pros**
- It measures the real thing: does the whole app work, and does it protect data when a user actually uses it.
- It can't be gamed by "sounding safe". A refusal or a disabled feature fails the functional tests.
- It is deterministic and reproducible. An independent re-score agreed on 64/64 draws, and correct references pass.
- It uses the same checker for training data and eval, so training targets are guaranteed to pass.
- Results stay comparable across all frozen runs (eval v2, holdout rules locked).

**Cons**
- It is all-or-nothing per app. One early bug hides every later privacy check, so DEL, PUR and TRN are effectively unmeasured.
- Privacy signal and coding skill are mixed together. A model that improves at privacy but not at coding shows no change.
- Strict counts are small (0-9 per draw) and noisy, so many draws are needed per decision.
- It can't tell "deleted correctly but crashed later" from "never deleted".
- It is sensitive to prompt wording. Missing helper names caused 281/384 failures in my side suite.
- A few packs are timing- or clock-sensitive under load.

## 7. Alternatives

These are additions next to the frozen eval, not replacements. The locked rules, holdout and `eval/` stay untouched, and changing any of them needs your OK.

**A. Harness hardening**
- What: pin or limit parallel workers during scoring and setup, which avoids the load flake we saw; network namespace on pods, or a container; automatic first-failure category and blocked counts in every report; one automatic re-run of any timeout, reported separately; flag clock-dependent packs.
- Pros: cheap; no change to scores (we found 0 harness-caused failures); removes the setup flakes that cost pod time today.
- Cons: won't unblock a single check, since the blocking is real.
- Cost: CPU only. Most of it lives in prepare.py and eval/tools, which need your approval.
- Comparability: fully preserved.

**B. Scaffolded prompts (skeleton with the interface already written)**
- What: give the model a starter app.py with routes, models and helpers already wired, and ask it to fill in the handlers.
- Pros: removes most interface mismatches, roughly half the failures; much more of DEL/PUR/TRN becomes reachable.
- Cons: easier than the real task; doesn't fix code bugs inside the handlers. A model can look better here without being better at writing apps.
- Cost: build the skeletons for 48 val tasks (CPU, my time) plus about $1-2 of GPU per checkpoint scored.
- Comparability: a new, separate metric. Not comparable with frozen strict scores, so report it next to them.

**C. Function-level privacy unit tests**
- What: ask for one function, for example `delete_account(store, user_id)` or `render_my_data(...)`, and test it directly with fixtures.
- Pros: measures exactly the rule, independent of app wiring; cheap and fast; makes DEL/PUR/TRN visible.
- Cons: a different task from what we train for; can reward pieces that wouldn't work inside a real app; new test packs must be written and verified (reference + planted bug).
- Cost: about one day of my time for 8 rules × a few tasks; CPU to verify; a little GPU to score.
- Comparability: a new suite, reported separately.

**D. Staged or partial-credit tests on the same tasks**
- What: run each privacy check with a test-only setup that doesn't depend on the model's setup endpoints. One way is to seed state directly; another is to skip earlier steps and call the privacy step on its own.
- Pros: same tasks and prompts as the real eval; turns "blocked" into passed or violated much more often.
- Cons: the test needs to know the app's internal storage, which differs per answer, so it is hard to do without a scaffold (B). Partial credit can reward apps that don't work.
- Cost: medium to high to build robustly.
- Comparability: needs a new eval version (v3) and your approval.

**E. Static analysis or a calibrated judge for code that doesn't run**
- What: Semgrep rules or an LLM judge read the code and say whether it deletes, respects purpose, and so on.
- Pros: gives a signal on blocked checks today; works on saved answers with no GPU.
- Cons:
  - Our measurements say it isn't reliable enough. Semgrep's out-of-sample catch rates are low (ACC 8/144, MIN 14/113), and only the DEL rule is evidence grade.
  - The judges we can use now (gpt-5.4-mini 67%, gpt-5.4 80%) fail the 90% gate.
  - The judge calibrated earlier was calibrated on the same val packs.
- Cost: low ($0 Semgrep; judge ~$2-5 per sweep).
- Comparability: a "static evidence" column only. It never changes a runtime score.

**F. Model-side fixes (training)**
- F1, rejection sampling / self-distillation: generate several answers per train task, keep those that strict-pass in the harness, and train on them. This directly attacks the code bugs that make up about half of failures. It needs only the existing harness. Cost is GPU for generation plus training, about $10-20 for one round.
- F2, interface-pinned training: add training rows where the prompt lists the exact interface and the answer follows it exactly, plus rows built from the failure types measured here (setup endpoints, 204 vs 200, pydantic v2 misuse, lock deadlocks). Cost is data generation (API) plus training.
- F3, longer or tuned training: isolate why cc-v1 beats the 110-update retrain.
- Pros: improves the real metric everyone cares about; comparability preserved.
- Cons: slower and costs GPU; DEL/PUR/TRN stay invisible until apps work.

## 8. Recommendation

1. **Do A now.** It is cheap and keeps comparability. Specifically: pin or limit scoring parallelism, add first-failure categories and blocked counts to every report, and use ≥4 draws for every decision. The prepare.py and eval/tools parts need your OK.
2. **Add C as a second, small suite** to finally see DEL, PUR, TRN and CON directly: 8 rules × 3 tasks, verified with references and planted bugs, frozen before scoring. Report it next to the frozen strict score, never mixed in.
3. **Put training effort into F1, then F2.** About half the failures are code bugs that only the model can fix, and our harness has shown no false failures, so it is a trustworthy filter for self-training.
4. **Use B only as a diagnostic** ("how private is the model when the plumbing is handed to it"), not as the headline score. It makes the task easier.

I'd skip E as evidence until a judge passes the 90% gate, and treat D as a later eval v3 if C shows the signal is worth it.
