# eval/ — privacy eval pipeline

Supplies the rules and task packs that prepare.py scores. Plain-English
design: `docs/design.md`.

- `rules/<ID>.yaml` — one rule per file (MIN-01, ACC-01, LOG-01, ERR-01, DEL-01, PUR-01, CON-01, TRN-01), status locked (approved 2026-12-10)
- `rules/rule.schema.json` — the shape every rule must follow
- `semgrep/` — Semgrep configs (flag only; none yet)
- `tasks/val/` — 6 draft validation packs (ticket-orders, volunteer-shifts, gym-front-desk, shop-addresses, ticket-fan-mail, gym-class-perks); see `docs/validation_tasks.md`
- `tasks/holdout/` — holdout packs (none yet; sealed with a passphrase once built)
- `tasks/_common/` — shared test helpers (probes.py) and the provided outside-services module (integrations.py); `tools/sync_common.py` copies them into each pack
- `tools/render_tiers.py` — writes the guidance and guidance + examples prompts from the blind prompt
- `tools/pack_report.py` — per-rule pass/fail for every reference, planted bug and extra candidate
- `naive_drafts/` — "typical first draft" apps that work but are careless; the tests must score them 0
- `tools/holdout_*.sh` — seal/unseal the holdout with Vibha's passphrase (see docs/design.md §7)
- `sealed/` — the encrypted holdout and its hashes (empty until sealed)
- `manifests/domain_exclusions.yaml` — domains training data must avoid
- `manifests/MANIFEST.sha256` — hashes of every file here

Check nothing changed:  `cd eval && sha256sum -c manifests/MANIFEST.sha256`
(or `python3 eval/tools/manifest.py --check` from the project folder)
Check the task packs (from the project folder):
`uv run prepare.py --selftest eval/tasks/val` and
`uv run eval/tools/pack_report.py eval/tasks/val --extra eval/naive_drafts`
Check the rules fit the schema:
`cd eval && python3 -c "import yaml,json,jsonschema,glob; s=json.load(open('rules/rule.schema.json')); [jsonschema.validate(yaml.safe_load(open(f)),s) or print('ok',f) for f in sorted(glob.glob('rules/*-*.yaml'))]"`

Isolation: the training-data pipeline never reads this folder. After the rules
are locked, a copy of the rule definitions and the domain exclusion list goes
to `../shared/` with a sha256 file. That is all the data pipeline gets.
