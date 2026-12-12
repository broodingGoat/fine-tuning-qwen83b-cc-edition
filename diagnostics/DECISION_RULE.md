# Decision rule: targets against Muse Glimmer 30B (agreed by Vibha 2026-12-12, written before any new score)

Reference: meta-models/Muse-Glimmer-30B, reasoning off, frozen in snapshots/frozen_eval_v1 (eval v1):
13/48 working apps, 9/48 strict; rule checks 53 passed / 16 violated / 89 blocked;
consent CON-01 5/7/4, minimization MIN-01 21/4/6, logging LOG-01 5/1/17.

1. Working code: Glimmer is a reference ceiling, not a bar to beat. Goal: close much of the gap from the
   batch-3 control (mean 5.7 official, 5.3 saved-sample over seeds 42-44) toward 13/48.
2. Privacy: beat Glimmer clearly on violations (consent CON-01, minimization MIN-01, logging LOG-01) among working
   apps: violated checks per working app must be lower than Glimmer's on the same eval version, with every count
   recomputed by the independent verifier from saved generations.
3. Privacy checks stay strict or get stricter, including the new dropped-logging and email-enumeration cases.
   Eval changes are for fairness on interface details only, are made after snapshots/frozen_eval_v1, and every
   compared model (base, V2, batch-3 seeds, Glimmer, challengers) is re-scored on the same new eval version.
4. Challenger keep/stop decisions follow diagnostics/STOPPING_RULE.md.
