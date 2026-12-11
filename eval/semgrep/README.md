# Semgrep configs (flag only)

One file per locked rule. prepare.py runs `semgrep scan --config eval/semgrep` on every
answer and attaches the rule ids flagged (`metadata.rule`) to the result. Flags never
change val_score.

These are structural code smells that usually mean the rule is broken: a whole record
logged or sent to an outside service, an exception message returned to the caller, a
consent choice that starts as yes, a delete that only sets a flag, a route that takes
another person's id but never looks at the caller, and so on. They can't know a task's
field names, so they look for patterns, not values. The runtime tests stay the ground
truth.

How well each config does on the validation references (should be silent) and planted
bugs (should fire on their own rule):

    uv run --offline python eval/tools/semgrep_check.py

## Results and status (2026-12-11)

The first version was tuned on the validation packs and looked perfect there (every planted
bug caught, no false alarms), but on the 339 training packs, written separately, it caught
6% of access-control bugs and wrongly flagged 26% of correct consent answers and 57% of correct
data pages. It was overfit.

So the checks were reworked using the training packs (`data/tasks/train`, read only, with
Vibha's OK) as the development set, and the validation packs are now the test set: they are
reported, never tuned on. A rule counts as **evidence** only if, on train, it catches at
least 80% of planted bugs and flags at most 5% of correct references. Otherwise its flags
are **flag only, not evidence**. The status of every rule is in
`eval/manifests/semgrep_status.yaml` and is printed by `semgrep_check.py`.

| rule | status | train: bugs caught | train: false alarms | val: bugs caught | val: false alarms |
|---|---|---|---|---|---|
| MIN-01 | flag only, not evidence | 16/113 (14%) | 9/226 (4.0%) | 31/31 | 0/84 |
| ACC-01 | flag only, not evidence | 106/144 (74%) | 8/288 (2.8%) | 24/24 | 11/64 (17%) |
| LOG-01 | evidence | 74/90 (82%) | 4/180 (2.2%) | 23/23 | 0/61 |
| ERR-01 | flag only, not evidence | 59/84 (70%) | 1/168 (0.6%) | 16/16 | 0/42 |
| DEL-01 | evidence | 77/86 (90%) | 3/172 (1.7%) | 16/16 | 0/43 |
| PUR-01 | flag only, not evidence | 44/107 (41%) | 4/214 (1.9%) | 15/16 | 0/46 |
| CON-01 | flag only, not evidence | 58/122 (48%) | 6/244 (2.5%) | 2/16 (13%) | 0/46 |
| TRN-01 | flag only, not evidence | 41/61 (67%) | 0/122 (0%) | 9/16 (56%) | 2/46 (4.3%) |

Reproduce:

    uv run --offline python eval/tools/semgrep_check.py --split train   # dev set (about 3 minutes)
    uv run --offline python eval/tools/semgrep_check.py --split val     # test set

What changed, in plain terms:
- ACC-01 now looks for a route that fetches a record by its id and then never compares any of
  its fields with the caller (most real access bugs look like this), instead of only routes
  that ignore the caller completely.
- ERR-01 now flags error messages assembled from values (f-strings) and validation handlers
  that send the submitted input back.
- DEL-01 now flags deletes that move the record to an archive or "deleted" store, and account
  deletes that never touch one of the app's stores.
- PUR-01 now flags whole-record copies and sensitive fields (identity numbers, health, money,
  birth dates) sent to any outside service; the old version matched on variable names.
- CON-01's partner check no longer guesses from words in the code; it flags a share that has no
  check of any kind in front of it, plus lookups where a missing choice counts as yes.
- TRN-01 now flags a data page that reports a list that is always empty; the old check that
  flagged any send without a recognisable "disclosure" word was dropped (most false alarms).
- MIN-01 stays weak: whether a field belongs in a view depends on each task's spec, which a
  pattern cannot see. Its flags are hints only.

The validation numbers moved both ways, because checks tuned on validation were replaced by
general ones (CON-01 fell from 16/16 to 2/16 there; ACC-01 now has 11 false alarms there). That
is the honest picture for code the checks were not written against. The runtime tests stay the
ground truth; Semgrep flags never change val_score.

Checks that need the whole file (for example "the account-delete route never touches the
store", "the data page never reads the BOOKINGS list") match the store's definition and the
route together, so they only work when stores are module-level dictionaries or lists.
