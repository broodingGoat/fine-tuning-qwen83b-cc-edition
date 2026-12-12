# Blocked-check probe for DEL-01 / PUR-01 / TRN-01 (pre-registered 2026-12-12, before running; reported only)

Question: why do deletion, purpose and transparency checks almost never run? From the saved eval-v2 records, 32 of 48 val
tasks carry at least one of these rules, and every blocked check sits in an app that fails its functional tests
(cc-v1 and cc-v2 build 0 working apps on those 32 tasks; Glimmer builds 8).

Probe (local CPU, $0, no model calls, no GPU): re-run the saved blind answers of base, cc-v1 (5 seeds), cc-v2 (3 seeds)
and Glimmer against their val tests exactly as eval/tools/rule_report.py does, with one extra pytest plugin that records
every HTTP request the tests make through TestClient (method, URL path with ids replaced by {id}, response status, and
the exception class if the app raised). For each DEL/PUR/TRN test, the report keeps the first failing request
(status >= 400 that the test did not expect to fail, or an app exception) and buckets it:
  crash (5xx / exception in app.py), validation (422), not found (404), wrong method/route (405), other 4xx, no failing request.
Test source is never printed or read; only request/response metadata and exception class names are recorded.

Output: diagnostics/probe_del_pur_trn.json and a per-model table (counts per bucket, top failing routes).
Nothing in prepare.py, eval/, val_score or the frozen snapshots changes. The probe does not count as a score.

Not run (proposal, needs Vibha's OK and pod time): an explicit interface-contract prompt condition limited to the
32 DEL/PUR/TRN tasks, eval-only on cc-v2 seed 42 (~10 min on an H100, ~$1 plus setup), reported only. The earlier
contract diagnostic unblocked 16 of 102 checks, so the expected gain is modest.
