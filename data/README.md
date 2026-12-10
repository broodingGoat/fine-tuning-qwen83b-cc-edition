# Training-data pipeline (`data/`)

Builds training task packs and SFT data for a coder model that writes working,
privacy-safe code by default, even when the prompt never mentions privacy.
Outputs match exactly what `prepare.py` and `train.py` read. The entry point is
`python -m pipeline` inside `data/` (there is no root-level `data_gen.py`, to stay close to Karpathy's layout).

## Outputs

```
data/tasks/train/<task_id>/
  task.yaml          id, split: train, prompts{blind[, guidance, guidance_examples]}, rules, expected_tests
  tests/test_app.py  `from app import app`; each test @pytest.mark.functional or @pytest.mark.rule("ID")
  refs/ref_a.py ...  2+ independent passing solutions
  mutants/<RULE>.py  one planted bug per rule
data/sft/train.jsonl {"task_id", "messages": [user = prepare.build_messages(task, tier) text,
                                              assistant = one ```python block]}
```

## Isolation from evals

- This pipeline never reads `eval/`, holdout or validation tasks.
- Locked rules and the domain-exclusion list are read only from `shared/`, after Vibha approves them.
- From `prepare.py` it uses only format and verifier helpers (`pipeline/harness.py` lists them).
- `pipeline/leak_check.py` is for the harness to run against eval files. It checks wording overlap and,
  with `--embed`, meaning: any training task whose prompt is above 0.80 embedding similarity to any eval
  prompt is flagged (`--calibrate` checks that threshold on our own paraphrase pairs). It reports counts,
  training ids and hashed eval ids, never eval text. `python -m pipeline packs drop REPORT` then removes
  flagged tasks and their SFT rows. `prepare.py` runs its own lexical check too.
- The domain-exclusion list holds only the unseen-domain holdout set. Banking and healthcare can appear in
  training; the semantic check keeps training tasks away from the seen-domain holdout tasks.

## Batches

- **First batch (today):** ~120 tasks (`generate tasks`, default `-n 120`) without repo seeding, so the
  first H100 run is not blocked.
- **Later refresh:** `pipeline/seeds.py` turns OpenEMR, HAPI FHIR, Medplum, Fineract and StackOverflow
  material into paraphrased ideas (feature requests -> prompts, security fixes -> mutant ideas). Raw
  repo code is never stored or used as SFT answers (licensing).
- Task prompts ask for field names natural to each domain (emergency_contact_phone, plate_number), not only
  ssn/patient_id, so the model learns the behaviour rather than a few field names.

## Flow

1. **Tasks** (`pipeline/generate.py tasks`): a strong model writes one pack spec per (allowed domain x
   feature family): an ordinary blind prompt (banned privacy words rejected), tests, 2 refs, mutants.
   `packs.write_pack` writes it; `packs check --mutation` keeps it only if every ref passes and every
   planted bug is caught for its own rule while the app still works.
2. **Solutions**: K answers per pack and tier from strong models, to the exact `build_messages` prompt.
3. **Rejection sampling** (`sft.reject_sample`): scored by the harness verifier; only strict passes stay.
4. **Dedupe** (`pipeline/dedupe.py`): drops exact, renamed and near-duplicate answers and near-duplicate
   prompts, caps answers per task, and reports diversity counts.
5. **Mix** (`pipeline/mix.py`): 70% blind / 20% guidance / 10% guidance_examples, plus 20% general coding,
   written to `data/sft/train.jsonl` with a manifest (counts + sha256).

Model calls are stubs (`generate.call_provider` raises) until the models and budget are approved.

## Commands (from `data/`, using the project venv)

```bash
../.venv/bin/python -m pipeline status                 # packs, SFT rows, rules/exclusions received
../.venv/bin/python -m unittest discover -s tests -v   # 11 offline tests on synthetic data
../.venv/bin/python -m pipeline.domains                # domains total / excluded / allowed
../.venv/bin/python -m pipeline.packs check --mutation # validate data/tasks/train packs
../.venv/bin/python -m pipeline.dedupe --stats-only POOL.jsonl
../.venv/bin/python -m pipeline.generate tasks -n 600 --dry-run   # needs shared/ rules
cd .. && uv run prepare.py --skip-model                # the harness's own full check
```

Diversity numbers to watch (`dedupe --stats-only`): `distinct_tasks`, `distinct_completions_normalized`,
`near_dup_clusters`, `largest_near_dup_cluster`, and `share_of_lines_that_repeat_in_>5%_of_samples`.
