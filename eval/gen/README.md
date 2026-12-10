# eval/gen — task generator

Hand-writing ~110 task packs one by one is slow and error-prone, so most packs
are generated. A **task shape** (archetype) is written once: a prompt template,
generic tests that read the task's field list from `tests/spec.json`, two
reference solutions in different styles, and one planted bug per rule. A
**scenario** (one small YAML file) fills in the domain: what the app is for,
the route names, the fields, which fields each route returns.

    python3 eval/gen/build.py eval/gen/scenarios/val            # writes eval/tasks/val/<id>/
    python3 eval/gen/build.py eval/tasks/holdout/_specs          # writes eval/tasks/holdout/<id>/

Holdout scenarios live inside `eval/tasks/holdout/_specs/`, so they are
sealed with the holdout and never committed. The generator code itself is
committed; it holds no holdout domains or field names.

Every generated pack must pass `uv run prepare.py --selftest` like a hand-written
one: both references pass, every planted bug fails its own rule.

Limits: packs built from one shape share their test logic and reference code,
so the two references are independent per shape, not per task. The six
hand-written packs and the variety of scenarios offset this partly.

`council_refs/<id>.py` holds a third reference for a validation scenario,
written by the LLM council's OpenAI model from the guidance + examples
prompt and kept only where it passed every test. build.py copies it into the
pack as `refs/ref_council.py`, so the selftest keeps checking it.

If a shape's tests or prompt change, the holdout packs built from it are out
of date until the holdout is unsealed, rebuilt and resealed (Vibha's
passphrase: `holdout_unseal.sh`, `build.py eval/tasks/holdout/_specs --split
holdout`, then `holdout_seal.sh --replace`, which encrypts the new version. `holdout_reseal.sh` only removes an UNCHANGED readable copy after a checkpoint run; it refuses a rebuilt one).
