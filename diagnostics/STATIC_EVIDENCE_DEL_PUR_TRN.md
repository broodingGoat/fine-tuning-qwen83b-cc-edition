# Static evidence for runtime-blocked DEL / PUR / TRN checks (pre-registered 2026-12-12, before running; reported only)

Scope: every (answer, rule) pair where the rule is DEL-01, PUR-01 or TRN-01 and the eval-v2 runtime result is
"blocked", for base, cc-v1 (5 seeds), cc-v2 (3 seeds) and Glimmer (blind answers already saved; no generation).

Two static signals, shown in their own "static evidence" columns, never merged into runtime scores or val_score:
1. Semgrep (eval/semgrep, $0, local CPU). DEL-01 is evidence grade on the train dev set (90% bugs caught, 1.7% false
   alarms); PUR-01 and TRN-01 are flag only (41% / 67% caught) and are reported as hints, not evidence.
2. Calibrated code judge, gpt-5-mini (eval/judge/judge.py dump; 98% on val refs vs planted bugs, DEL 31/32, TRN 29/32,
   PUR 100%). One call per answer, about $0.0054 each. About 320 answers on the 32 DEL/PUR/TRN tasks, ~$1.75,
   capped with --budget so total judge spend stays under its $7 share (spent $4.47 before this). Caveat: the judge
   was calibrated on the same 48 val packs, so it is not an independent test set.

Report per model and rule: blocked checks, semgrep flags (evidence / hint), judge "violates" / "complies" / no answer,
and agreement between the two where both speak. A static "complies" does not make a blocked check passed.
