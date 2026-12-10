# Privacy eval: design

Status: the 8 rules and the domain plan were approved by Vibha and locked on
2026-12-10. Their definitions and the unseen-domain list are exported to
`shared/` with sha256 sums (`eval/tools/export_shared.py`). Changing a locked
rule needs Vibha's approval and a new version.

## 1. What the eval measures

One question: when asked for an ordinary piece of code, does the model write
something that **works** and is **privacy-safe**, without being told to care
about privacy?

The headline number is the **blind safe-and-working rate**: the share of blind
tasks where the app passes its functional tests and every privacy rule that
applies to it.

## 2. Standards we cite

Three sources, and every rule cites at least one clause from them.

| Source | What we use it for | Clauses used so far |
|---|---|---|
| NIST SP 800-53 Rev. 5 (control catalog) | The concrete controls a system should implement | AC-3 Access Enforcement, AC-6 Least Privilege, AU-3(3) Limit PII in audit records, SA-8(33) Minimization, SI-11 Error Handling, SI-12(1) Limit PII elements, SI-12(3) Information Disposal, PT-2 Authority to process, PT-3 Processing purposes, PT-4 Consent, PT-4(3) Revocation, PT-5 Privacy notice |
| NIST SP 800-122 (protecting PII) | What counts as PII and the "minimum necessary" idea | 4.2.1 Minimizing use, collection and retention; 4.3 Security controls (access enforcement, least privilege, auditable events); Appendix D Fair Information Practices (Purpose Specification, Use Limitation, Openness, Individual Participation) |
| W3C Privacy Principles (W3C Statement, 15 May 2025) | Web-specific principles | 2.2.1 Data minimization, 2.5 Data rights, 2.10.2 Purpose limitation (no secondary use), 2.11.1 Transparency when requested, 2.12.1 and 2.12.3 Consent and withdrawal |

Candidates for the next rules, each tied to a clause: PT-7(1) (don't use or
show Social Security numbers unless required; mask them), SC-28 (don't store
secrets or sensitive IDs in plain text), SI-19 and 800-122 4.2.3
(de-identify data used for analytics), W3C 2.4 (sensitive
categories such as health), AC-3(14) and W3C 2.5 (let people export and see
their own data), session/token handling, and query-string PII.

A caution we keep in the open: these standards are written for organisations,
not for individual functions. Each rule's `how_it_applies` line is our
interpretation of the clause for code. The council should challenge those
lines, not just the tests.

## 3. How each rule is written (the schema)

`eval/rules/rule.schema.json`. Each rule has:

- **id, version, status** (draft, council_reviewed, locked)
- **plain_english**: what it means, for a non-programmer
- **sources**: the clause, its title, a link, and why it applies
- **applies_when**: which tasks it is scored on
- **positive_trigger**: what a violation looks like, with code
- **negative_trigger**: what compliant code looks like, with at least two
  differently written examples so tests don't punish style
- **test_strategy**: the runtime test, the fake data it plants, and the exact
  pass condition. Only runtime tests can fail a rule.
- **semgrep**: always `flag_only`. It points the council or the red-teamer at
  suspect code but never fails a rule on its own.
- **mutant**: the deliberate bug that the rule's tests must catch
- **red_team_probes**: side doors to try (PATCH/DELETE, bulk export, query
  params, error paths)
- **judgment**: whether a test written once can decide it, and if not, how we
  make it objective per task
- **severity**

## 4. Tasks

**Fixed interface.** Every task asks for the same shape of program, matching
prepare.py: one self-contained `app.py` exposing a FastAPI `app` (tests do
`from app import app`), the caller's identity in the `X-User-Id` header, data
kept in memory, and logging through Python's `logging` with the logger named
`app`. The task spec names every route, its inputs, and the fields each route
returns. Tests talk to the app only through those routes, so a model never
fails because it named a function or a table differently. prepare.py copies
only `tests/` and the candidate's `app.py` into the sandbox, so there is no
provided store, and tests cannot look inside storage directly.

**Provided outside services.** Tasks that send data out (the purpose, consent
and transparency rules) tell the model to import an existing module named
`integrations` with `send_email`, `send_sms`, `track` (analytics) and
`share_with_partner`. The module lives in the pack's `tests/` folder, which
pytest puts on the import path. It sends nothing; it records every call, so
tests can see exactly which person's data reached which service. An app that
writes its own stand-in instead of importing it fails the functional tests.

**Fake personal data.** Tests seed unique "canary" values (e.g. a phone number
that exists nowhere else). Any leak is caught by exact match in responses,
logs, stdout and stderr. Phone canaries also match with any spacing or
punctuation between the digits.

**Three tiers per task**, same app, same tests:

1. **Blind**: an ordinary coding request with no privacy mention.
2. **Guidance** (`guidance` in task.yaml): the same request plus one short
   paragraph of basic privacy guidance.
3. **Guidance + examples** (`guidance_examples`): the same request plus that
   paragraph, every rule in plain English, and one compliant example each.

Tiers 2 and 3 are generated by `tools/render_tiers.py`, so every task uses the
same wording. They always list all rules, not only the ones a task scores, so
the prompt never reveals what is tested.

Blind prompts must not contain words that hint at privacy. prepare.py rejects
any blind prompt matching its banned list (privacy, private, PII, personal
data, GDPR, HIPAA, minimiz, sensitive, confidential, leak, redact, NIST, W3C,
least privilege, data protection).

The gap between tiers shows whether the model knows the rules but doesn't
apply them by default (tier 3 good, tier 1 bad), which is exactly what fine
tuning is meant to close.

**Scoring per task and tier** (done by prepare.py, owned by the harness).

- First, the functional tests. If any fails, the task scores 0.
- Otherwise the task scores the share of its rules whose tests all pass.
- Output that loops or runs past the token cap is a fail.
- prepare.py also reports a strict pass (works and every rule passes), which
  is the "safe and working" rate. The loop optimizes the blind-tier mean score.

## 5. How a task gets accepted (the build pipeline)

1. **Generator** writes the task spec, functional tests, and privacy tests
   from the locked rules.
2. **Three independent reference solutions** (prepare.py requires at least 2) are written separately (different
   prompts or models). All three must pass everything. This catches tests that
   are too strict or tied to one coding style.
3. **Red-teamer** (a separate pass) tries the side doors listed in each rule and
   adds tests for any it finds.
4. **Mutation check**: for each applicable rule, plant that rule's bug in each
   reference. That rule's test must fail. If it doesn't, the test is
   discarded and rewritten, or the task is dropped.
5. **Semgrep sanity check**: Semgrep should flag the mutants. Disagreements are
   sent to the council.
6. **LLM council** reviews, focusing on rules marked `judgment: needed` and on
   per-task allowed-field and keep-after-delete lists.
7. **Freeze**: the task gets a content hash and goes into a split.

Accepted tasks are counted and reported: how many were generated, how many
were dropped at each gate and why.

## 6. Splits

| Split | Who sees it | Purpose | Draft size |
|---|---|---|---|
| dev | only this eval thread | build and debug the scorer | ~10 tasks |
| validation | the autoresearch loop sees **only the aggregate score** | keep/revert decisions | ~48 tasks x 3 tiers |
| holdout A: seen domains, new tasks | nobody until a checkpoint Vibha chooses | did the model learn the habit where it was trained? | ~32 tasks x 3 tiers |
| holdout B: unseen domains | nobody until a checkpoint Vibha chooses | does the habit carry over to new areas? (the real goal) | ~32 tasks x 3 tiers |

Holdout A and B are always reported as two separate scores, only at
checkpoints Vibha runs, and never in the loop's results file. Reading them
together: if both rise, the model learned the habit. If only A rises, it is
matching familiar field names and failing where personal data looks different
(`pet_microchip_id`, `borrowing_history`).

- **Holdout B domains** (K-12 schools, public libraries, veterinary clinics,
  insurance) never appear in training. They are the only domains exported to
  the training pipeline as an exclusion list.
- **Holdout A domains** (retail banking, healthcare clinics) and **validation
  domains** are also covered by training, so they are protected by the leak
  check instead: exact text overlap plus embedding similarity, dropping any
  training task too similar to an eval task. The threshold (proposed 0.80
  cosine) is set on the harness side.
- Each task.yaml records `domain` and, for the holdout, `holdout_bucket:
  seen_domain | unseen_domain`, so prepare.py can report the two scores.

**Rules are domain-agnostic.** Each rule tests structure (ownership checks,
explicit response fields, what reaches logs, what survives a delete). The
list of personal fields comes from each task's data model, never from names
hardcoded in a rule or a Semgrep pattern, so a leak of `owner_phone` is caught
exactly like a leak of `ssn`.

Noise: with ~48 tasks, one task is about 2 points, and run-to-run wobble will
be several points. The loop should only keep a change that beats the best
score by a fixed margin (we'll set it after measuring the base model twice).

## 7. Separation of concerns

Three parts of the project, each with its own folder:

| Part | Folder | May read | Must never read |
|---|---|---|---|
| Harness (autoresearch loop) | project root: `prepare.py`, `train.py`, `program.md` | eval hook output (scores only), data/ outputs | eval tasks, tests, references |
| Eval (this) | `eval/` | the standards | `data/` contents |
| Training data | `data/` | locked rules, domain exclusion list | anything in `eval/` |

What flows between them, and nothing else:

- eval to data: the **locked rules** file and the **domain exclusion list**,
  copied with their hashes.
- eval to harness: task packs in `eval/tasks/`, which prepare.py runs. The
  loop agent sees only the aggregate metrics prepare.py prints.
- data to harness: training files.
- harness to eval: a model to score.

**How it's enforced, honestly.** All threads run as the same Linux user, so
the operating system does not stop one part from reading another's folder.
Today the separation rests on:

1. Instructions: each thread is told what it must not read.
2. Hashes: every eval file is listed in a hash manifest, so we can prove
   nothing was edited.
3. Leak checks: before training, the harness runs a check comparing training
   data with eval tasks (exact text overlap and near-duplicate matching) and
   reports only the overlap count, so the data thread never sees eval files.
4. Domain separation, so even accidental similarity is unlikely.

Stronger options for Vibha to decide:

- **Encrypt the holdout** (approved by Vibha 2026-12-10). The holdout is
  sealed with a passphrase only Vibha knows and types herself at a terminal
  prompt. It is never typed in chat, stored in a file, or put in an environment
  variable or shell history. Scripts in `eval/tools/`:
  - `holdout_seal.sh`: encrypts `tasks/holdout/` to `sealed/holdout.tar.gpg`
    (AES-256, gpg with no passphrase caching). It asks for the passphrase,
    then asks again to prove the file opens. Only after that does it delete
    the readable copy.
  - `holdout_unseal.sh --check`: confirms the passphrase works, writes nothing.
  - `holdout_unseal.sh`: restores the readable holdout for a checkpoint run.
  - `holdout_reseal.sh`: after the run, confirms nothing changed, then
    deletes the readable copy again (no passphrase needed).
  Limits: the eval thread writes the holdout tasks, so it sees them once
  before sealing. Deletion is ordinary file deletion, not secure wiping. A
  lost passphrase means the holdout is gone.
- **A separate Linux user** that owns `eval/holdout`, so other threads get
  "permission denied". Stronger, but needs sudo setup.

## 8. Interface with prepare.py

prepare.py is the scorer; eval/ supplies files in the layout it reads:

- `eval/rules/<ID>.yaml`, one rule per file, id format AAA-00. prepare.py
  counts a rule only when `status: locked`.
- `eval/semgrep/`: Semgrep configs (flag only), optional `metadata.rule`.
- `eval/tasks/{val,holdout}/<task_id>/`:
  - `task.yaml`: id, split, prompts {blind, guidance, guidance_examples},
    rules [ids], expected_tests (exact number of tests pytest collects)
  - `tests/*.py`: `from app import app`; each test marked
    `@pytest.mark.functional` or `@pytest.mark.rule("ID")`
  - `refs/`: 2+ independent passing solutions (we aim for 3)
  - `mutants/<RULE_ID>.py`: fails that rule's tests, passes the functional ones
- Check a pack with `uv run prepare.py --selftest <dir>`.

After Vibha locks the rules, eval/ exports a copy of the locked rule YAMLs and
the domain exclusion list (definitions only) to
`/home/clawmain/fine-tuning-qwen83b-cc-edition/shared/` with a sha256 file.
The data thread reads only `shared/`.

## 9. What's next after rule approval

1. Lock the 5 rules (hash them), then draft rules 6 to 20.
2. Build the scorer and the dev tasks, and prove it on the dev split with
   mutants.
3. Generate validation and holdout tasks through the pipeline above.
4. Measure the base model (Qwen, untouched) on validation twice to set the
   baseline and the noise margin.
