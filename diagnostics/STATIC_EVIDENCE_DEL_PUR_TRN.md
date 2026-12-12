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

## Deviation (2026-12-12 ~20:35Z, recorded before any replacement-judge call)
gpt-5-mini cannot be called: the local council has an empty OpenAI key, and OpenAI itself now answers
404 "model gpt-5-mini has been deprecated". The calibrated judge is therefore unavailable. Replacement:
gpt-5.4-mini (official list $0.75 / $4.50 per 1M), same prompt and parser, called directly through
diagnostics/judge_direct.py (eval/ unchanged). Gate: it must score >= 90% (the verifier's --min-acc) on a
fixed 64-item calibration sample (judge.py --sample 64, seed 0), else the judge column is not reported.
Cost estimate ~$0.0125 per call: ~$0.80 calibration + ~$3.80 for 302 answers; total judge spend capped at
$9.90 (judge share raised to $10 by Vibha 2026-12-12). The caveat that calibration uses the val packs stands.

## Result of the gate (2026-12-12 ~20:40Z)
gpt-5.4-mini on the fixed 64-file calibration sample: 70/105 rule verdicts = 67% (DEL 1/8, TRN 5/13, PUR 10/16),
below the 90% gate. Per the rule above, no judge column is reported. Cost $0.24 (judge total $4.71 of $10).
The council key works again (gpt-5.4-mini answers through it), but OpenAI has retired gpt-5-mini on both paths.
