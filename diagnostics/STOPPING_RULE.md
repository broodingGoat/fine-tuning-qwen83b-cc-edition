# Stopping rule for the next challenger run (written 2026-12-12, before any diagnostic or challenger score)

Comparison: challenger vs batch-3 control (4ccac1f data and train.py), paired by seed, same commit except the change.
Seeds: 5 per arm (42-46) if the top-up allows; otherwise 3 (42-44) and the result is labelled a pilot, not a keep.
Control seeds 42-44 already exist (4ccac1f, 98f48e2, 9791441); 45-46 are trained fresh.

Keep only if all hold:
1. Functional: mean paired gain >= +2/48 and the gain is positive in at least 4 of 5 pairs (3 of 3 for a pilot).
2. Consent: CON-01 violated checks, summed over seeds, do not rise; CON-01 passed checks do not fall.
3. Logging: LOG-01 violated checks, summed over seeds, do not rise.
4. Regression review: a check that was violated under the control and becomes blocked under the challenger counts as
   unresolved, not fixed. Newly blocked checks (passed or violated -> blocked) are listed and count against rule 2/3
   for their rule.
5. Strict passes and per-rule passed/violated/blocked are reported for every seed; the independent verifier
   recomputes them from the saved generations before any claim.

Stop the series early if, after 3 seeds, the paired gain is <= 0 in 2 or more pairs.
