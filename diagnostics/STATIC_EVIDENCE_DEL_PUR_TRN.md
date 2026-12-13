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

## Recalibration (pre-registered 2026-12-12 ~20:45Z, Vibha: "You can use another model")
Candidates, tried in this order on the same fixed 64-file sample (--sample 64, seed 0); the first to reach
>= 90% overall is adopted, none is tuned:
1. gemini-3.5-flash-low (existing judge.py entry; Google AI API; recorded at list price $1.50 / $9.00)
2. gpt-5.4 (diagnostics/judge_direct.py "gpt-5.4-direct"; $2.50 / $15.00)
If one passes: judge the 302 blocked DEL/PUR/TRN answers and the long pilot's blocked answers, reported only,
per model and rule, as a column separate from runtime scores. Budget: Vibha left the +$80 split to me, so the
judge share moves from $10 to $25 and the data pipeline cap from $156 to $141 (data/API total stays $166).
judge.py --budget 24.9. If the per-call cost would push the full column past the cap, judge one seed per arm
first (base, cc-v1 s42, cc-v2 s42, Glimmer, pilot) and report the scope.

## Recalibration results (2026-12-13 ~00:40Z)
- gpt-5.4 (direct): 84/105 = 80%, FAILS. Catches every planted bug (46/46) but flags 21 of 59 correct reference
  rules as violations (MIN 57%, TRN 69%, DEL 75%, CON 75%). Too strict to use. Cost ~$1.13.
- gemini-3.5-flash-low: 61/61 = 100% so far on part of the sample; stopped by the free tier's daily limit (HTTP 429).
  Not adopted until the full 64-file sample is done. Judge spend $5.84 of $25.
