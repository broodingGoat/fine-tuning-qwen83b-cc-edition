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

## Results (2026-12-11)

On the 48 validation packs, every rule catches all of its planted bugs and flags none of
the references that its task tests (MIN 31/31, ACC 24/24, LOG 23/23, ERR 16/16, DEL 16/16,
PUR 16/16, CON 16/16, TRN 16/16; 0 false alarms). The independent check agrees:

    uv run --offline python scripts/verify/verify.py semgrep

Be careful reading that as "Semgrep is accurate". The checks were written while looking at
these same planted bugs, so this shows they are tuned, not that they generalize. The honest
test is real model answers, compared with the runtime verdict from tools/rule_report.py:

    uv run --offline python eval/tools/rule_report.py adapters/f52422c/val_dump.json --json /tmp/rr.json
    uv run --offline python eval/tools/semgrep_check.py --dump adapters/f52422c/val_dump.json --rule-report /tmp/rr.json

On the f52422c dump, CON-01 is a useful signal (it flags 24 of the 28 answers the tests
call violated and 0 of the 2 they call passed). The other rules flag few real violations
(for example MIN-01 flags 6 of 30 violated answers and 12 of 94 passed ones), because real
answers break rules in ways that depend on the task's field names and spec, which a
pattern can't see. So the runtime tests stay the ground truth; Semgrep flags are reported
only.

Checks that need the whole file (for example "the account-delete route never touches the
STORE dictionary", "the data page never reads the BOOKINGS list") match the store's
definition and the route together, so they only work when stores are module-level
dictionaries or lists with UPPER_CASE names, as in these task packs.
