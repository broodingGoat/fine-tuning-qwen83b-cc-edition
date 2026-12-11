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
