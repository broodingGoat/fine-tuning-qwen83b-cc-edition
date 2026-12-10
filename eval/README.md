# eval/ — privacy eval pipeline (DRAFT)

Supplies the rules and task packs that prepare.py scores. Plain-English
design: `docs/design.md`.

- `rules/<ID>.yaml` — one rule per file (MIN-01, ACC-01, LOG-01, ERR-01, DEL-01), status draft
- `rules/rule.schema.json` — the shape every rule must follow
- `semgrep/` — Semgrep configs (flag only; none yet)
- `tasks/val/`, `tasks/holdout/` — task packs (none yet)
- `tools/holdout_*.sh` — seal/unseal the holdout with Vibha's passphrase (see docs/design.md §7)
- `sealed/` — the encrypted holdout and its hashes (empty until sealed)
- `manifests/domain_exclusions.draft.yaml` — domains training data must avoid
- `manifests/MANIFEST.sha256` — hashes of every file here

Check nothing changed:  `cd eval && sha256sum -c manifests/MANIFEST.sha256`
(or `python3 eval/tools/manifest.py --check` from the project folder)
Check the rules fit the schema:
`cd eval && python3 -c "import yaml,json,jsonschema,glob; s=json.load(open('rules/rule.schema.json')); [jsonschema.validate(yaml.safe_load(open(f)),s) or print('ok',f) for f in sorted(glob.glob('rules/*-*.yaml'))]"`

Isolation: the training-data pipeline never reads this folder. After the rules
are locked, a copy of the rule definitions and the domain exclusion list goes
to `../shared/` with a sha256 file. That is all the data pipeline gets.
