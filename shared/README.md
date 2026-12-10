# shared/ — the only eval output the training-data pipeline may read

Written by eval/tools/export_shared.py. Do not edit by hand.

- rules/<ID>.yaml — the locked privacy rules (definitions only)
- domain_exclusions.yaml — domains that must never appear in training data
- INTERFACE.md — app conventions (FastAPI app.py, X-User-Id, logger "app", integrations module)
- integrations.py — the recording outside-services stub that task packs ship in tests/
- SHA256SUMS — check with: cd shared && sha256sum -c SHA256SUMS
