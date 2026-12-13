# Datasets and training plan (index, 2026-12-13)

This page is the entry point to the training plan and the data, on branch `autoresearch/dec10`. It links to the detailed documents and does not repeat them.

## Goal
LoRA SFT of Qwen/Qwen3-8B (snapshot b968826) so the model writes working FastAPI apps that protect personal data by default.

The scoring is runtime only: 48 blind val tasks, and each one runs its functional tests and its privacy-rule tests. The eight rules are:
- MIN: minimization
- ACC: access
- LOG: logging
- ERR: errors
- DEL: deletion
- PUR: purpose
- CON: consent
- TRN: transparency

The holdout stays sealed and has never been run.

## Training plan and history
| document | what it covers |
|---|---|
| `program.md` | Original autoresearch loop, fixed rules, the results.tsv contract |
| `diagnostics/STATUS_REPORT_2026-12-12.md` | Plan status, scores per version, what works and what doesn't, data by version (§6), training settings (§7), spend |
| `diagnostics/STOPPING_RULE.md`, `diagnostics/DECISION_RULE.md` | Keep/stop rules used for cc-v2 and cc-v3 |
| `diagnostics/CCV3_PLAN.md` | cc-v3 plan: batch 5 (spec-following CRUD, deletion, purpose) |
| `diagnostics/LONG_TRAINING.md` | Longer-training pilot (3x time budget) |
| `experiments/constitution/PREREGISTRATION.md` | constitution-v1 campaign: arms, 4-draw scoring, decision rules, extension, repair rules |
| `experiments/constitution/CONSTITUTION.md` | Constitution v0.2, with Vibha's ACC, ERR and PUR wording |
| `experiments/constitution/RESULTS.md` | constitution-v1 results: inconclusive (+0.33/48 over 8 draws); cc-v1 retained |
| `diagnostics/APP_CRASH_RECAP.md` | How apps are run in scoring, why they fail (0 harness-caused, about half code bugs and half interface), the impact on evals and training, alternatives, and the recommended next plan |

## Datasets
All task packs share one format:
- `task.yaml`
- `tests/`
- 2 or more reference solutions that pass
- one planted bug per rule, which the tests must catch

SFT answers are kept only if they strict-pass their pack's tests and survive dedupe. Generated data comes from data/pipeline; see STATUS_REPORT §6 for the model and the per-batch kinds.

| version | train.jsonl rows | what was added | other data | where |
|---|---|---|---|---|
| cc-v1 | 1,294 on 275 tasks (603 blind, 691 guidance) | batches 1-3, all 8 rules | real_code.jsonl: 122 rows at 10% of micro-batches | `git show 4ccac1f:data/sft/manifest.json` |
| cc-v2 | 1,418 | +124 rows on 34 tasks (batch 4): consent lifecycle, minimization, legit logging, crash-proof | real_code: 156 rows at 20% | 0494bd1, `data/review/cc-v2-leak-check.md` |
| cc-v3 | 1,636 | +218 rows on 67 tasks (batch 5): spec-following CRUD 123, deletion 44, purpose 51 | same | cacdfb4, dfca7ce, `data/sft/batch5.manifest.json` |
| constitution control | 1,294 | none; byte-identical to cc-v1 (sha d84b468f) | same as cc-v1 | tags `cons/ctl42-44` |
| constitution challenger | 1,294 | the same rows; the 691 guidance prompts gain the constitution preamble and the sections for the task's rules; answers are unchanged | same as cc-v1 | `experiments/constitution/arms/challenger.jsonl` (sha fd32a0db), `arms/arms_manifest.json`, `arms/token_report.json` |
| constitution side suites (eval only) | 18 packs: 6 unsafe/legit pairs and 6 ordinary tasks | — | — | `experiments/constitution/suites/` (frozen manifest). Pair prompts are flawed; see RESULTS.md |

**Leak and quality checks, run at every pod setup and recorded**
- 8-gram and exact text leaks against val and holdout: 0.
- Duplicate SFT rows: 0.
- The semantic check (MiniLM cosine > 0.80) drops 4-5 train tasks.
- Holdout leak records: `leak_check_record.json` (control) and `experiments/constitution/arms/leak_check_record.challenger.json`. Both show 0 leaks and drop the same 4 train tasks.
- Val leak check for the constitution arms: `experiments/constitution/leak_val.py`, 0 exact or 8-gram leaks.

**Known data issues**
- Train pack `coworking-access-700026` is flaky under CPU load. Its rows were removed, and pod setup needs `taskset -c 0-7`.
- `payroll-export-9100002` has 3 rows that depend on the clock.

## Training settings
See STATUS_REPORT §7. In short:
- LoRA rank 32, alpha 64
- AdamW, LR 1e-4, 16 sequences per step
- about 110 updates (10-minute budget)
- trained from base
- H100 on RunPod, scores in bf16
- Constitution runs fix 110 updates (`experiments/constitution/train_exp.py`) and save every generation with its provenance in `draws.json`.

## Next plan (recommended in APP_CRASH_RECAP.md §8; not started)
1. Harness hardening:
   - limit scoring parallelism
   - categorize each answer's first failure
   - decide on 4 or more draws
   - The prepare.py and eval/tools parts need Vibha's approval.
2. A small function-level privacy suite, so DEL, PUR, TRN and CON become measurable.
3. Self-training (rejection sampling) filtered by the harness, then interface-pinned training rows that target the measured failure types.
