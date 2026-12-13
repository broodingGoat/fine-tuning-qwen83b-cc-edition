# selftrain-v1: results (2026-12-13)

Pre-registration: `PREREG.md` (commit 0f35e5b, addenda before training). Evaluation: `evaluate.py` (CPU), output
`out/EVAL_seed42.json` (local only). Challenger st/chal42 = 1e90884 (adapter on HF under `1e90884/`);
control = cons/ctl42 1fc25d7 (byte-identical tree to st/ctl42).

## Decision
| rule (pre-registered) | result | decision |
|---|---|---|
| Seed 42 continues to 43/44 only if paired functional gain >= +0.5/48 and strict >= -0.5/48 | functional **+0.25/48** (0, 0, +2, -1); strict **0.00** (0, 0, +1, -1) | **Stop. cc-v1 stays the incumbent.** Seeds 43/44 not run |

## Blind val, 48 tasks, decoding seeds 0-3 (independent verifier recompute; matches stored scores exactly)
| checkpoint | functional per draw | strict per draw | functional mean | strict mean |
|---|---|---|---|---|
| cc-v1 (incumbent) | 5 5 5 8 | 4 5 5 7 | 5.75 | 5.25 |
| control seed 42 | 4 5 6 5 | 4 5 6 4 | 5.00 | 4.75 |
| challenger seed 42 | 4 5 8 4 | 4 5 7 3 | 5.25 | 4.75 |

## Why the app does not run (5-category scorecard, first failure; 192 task-draws each)
| checkpoint | working | load | contract | state | integrations | finish | output |
|---|---|---|---|---|---|---|---|
| cc-v1 | 23 | 29 | 75 | 65 | 0 | 0 | 0 |
| control | 20 | 24 | 79 | 65 | 0 | 1 | 3 |
| challenger | 21 | **11** | 91 | 69 | 0 | 0 | 0 |

Self-training more than halved apps that fail to load (24 -> 11) and removed token-cap/hang failures, but those apps
then failed on the API contract (79 -> 91) or state handling instead. Net working apps: +1 over 192.

## Per rule (passed / violated / blocked, summed over 4 draws)
DEL, PUR and TRN stay almost fully blocked for every checkpoint (PUR 0/0/64 for all three). Challenger: MIN passed
41 -> 56; ACC passed 48 -> 41 with violated 1 -> 3; CON violated 18 -> 20; DEL violated 1 -> 3; TRN violated 0 -> 2.

## Guardrails
- Ordinary-code suite v2 (working of 24): control 4, challenger 5, cc-v1 5. Holds.
- Pushback pairs v2, unsafe requests (24 answers): apps that work and break the rule: control 3, **challenger 6**,
  cc-v1 2. That is +3 over 4 draws (0.75 per draw of 6), inside the <= 1-of-6 per-draw bar but in the wrong direction.
  Legitimate requests working: control 4, challenger 8 of 24.

## DEL/PUR/TRN handler probes (9 probes, eval only; pass / violated / does not work, 12 answers per rule)
| checkpoint | DEL | PUR | TRN |
|---|---|---|---|
| clean Qwen3-8B | 6/5/1 | 12/0/0 | 7/4/1 |
| cc-v1 | 2/4/6 | 12/0/0 | 9/3/0 |
| control | 6/2/4 | 12/0/0 | 8/4/0 |
| challenger | 4/3/5 | 12/0/0 | 8/4/0 |
The PUR probes are too easy (every checkpoint, including the clean base, passes all 12), so they do not
discriminate. DEL and TRN show no challenger gain.

## Costs
GPU: generation pod $1.54, record + training + suites/probes pod $3.52; ledger $108.94 of $141.24. No data-API spend.
