# Frozen eval snapshot v1 (2026-12-12)

Frozen before any change to the eval. Branch autoresearch/dec10, HEAD ebf24f2.
- eval/ tree cbf0a4349155dc4e3000b094e92fccfc4969ea27, prepare.py sha256 765ce6e8a1944e46e427b8eee73d5390cfa3b5b3d2fe8ba7bf6c967c13a01fa9
- Val split: 48 tasks, blind tier. Sampling temperature 0.7, top_p 0.8, top_k 20, seed 0, 2048-token cap, thinking off.
- 'Official' = the run's scored eval; 'saved sample' = the separately generated answers stored in answers/ (same settings, second draw). All per-rule numbers below are computed from the saved answers.
- Recompute any row: `uv run --offline python eval/tools/rule_report.py answers/<name>.json` and `uv run --offline python scripts/verify/verify.py dump answers/<name>.json`.

| model | official working apps /48 | saved sample working /48 | strict /48 | all rules passed/violated/blocked (of 158) | consent CON-01 p/v/b (of 16) |
|---|---|---|---|---|---|
| Base Qwen3-8B, no adapter | 3 (run eval/v2 1044c40) | 2 | 0 | 11/14/133 | 0/3/13 |
| V2 adapter (earlier work, adapters/v2/frozen-adapter) | 0 (run eval/v2 1044c40) | 0 | 0 | 0/0/158 | 0/0/16 |
| Batch-3 adapter, seed 42 (best) | 8 | 7 | 7 | 48/14/96 | 0/4/12 |
| Batch-3 adapter, seed 43 | 2 | 3 | 3 | 36/18/104 | 0/7/9 |
| Batch-3 adapter, seed 44 | 7 | 6 | 5 | 52/17/89 | 0/9/7 |
| meta-models/Muse-Glimmer-30B, reasoning off (eval/glimmer2 d7aff37) | 13 (single sample; same as saved) | 13 | 9 | 53/16/89 | 5/7/4 |

Notes: V2 writes unfenced code in 44/48 answers; wrapping it still gives 0/48. Glimmer: reasoning skipped by pre-filling the user channel; 0/48 runaway. Audit of the batch-3 seed-42 answers: audit_s4_summary.md.

## sha256

- answers/base_qwen3_8b.json 3f1edb88f066f3a2150b7b6880f2888f68a8e384ca00b2cb9533982afecc5313
- rules/base_qwen3_8b.json e7d85383cd70cdb175144fbc86d909ec866241d8e45c6a268d498312c8487c17
- answers/v2.json cb4e2233ba273204dc49a3df65a3ea0e334313f0cebbc719911537827b4f241d
- rules/v2.json b891bad3f498ee366d27ed524ff7cc952bd130a1cca101c8940b3d190c8afb58
- adapter adapters/v2/frozen-adapter/adapter_model.safetensors 94f865de4cc2d92057d0e466d2d5f91e683f0aed25c6274abe595cc904ceca26
- answers/batch3_s42_4ccac1f.json bc7f9e7130c93cb6cc3b4700fe31a9b231884377a5ec7a8012169d6a9eeb57d0
- rules/batch3_s42_4ccac1f.json 6e86fc6fc328468fe0e8d48c396ccb4159f5871a12e6cb69ef2a2caf1726a982
- adapter adapters/4ccac1f/adapter_model.safetensors 2b73a5371ff9aa4a1cb9d7ffc0da3a5074b5d683f32a9214aab8c3187689bb4d
- answers/batch3_s43_98f48e2.json 1aa4932d1346c599628d3efcc391122b43e682a449ddc0161e997673c2cfbe68
- rules/batch3_s43_98f48e2.json da85502409d9ce376652d215e23454f6def5593f5c807f925cf8c73ad4cebd44
- adapter adapters/98f48e2/adapter_model.safetensors b37066fe3878ad31a9c875bcd185d3572dafc8becf0301542e294ef4ad270606
- answers/batch3_s44_9791441.json b76c2dc8ab722a3909e22efe2ab2cbe34e2ba1957acf7d801b2cf8320b30deb1
- rules/batch3_s44_9791441.json 22e97a07c15d5b76d3ac63ffe6e792881441c0df6f729563fdaa57c3235fab53
- adapter adapters/9791441/adapter_model.safetensors 64b4198cb5fca1a84a935cb0c44850b9f15bae82c20cad1af77be4da9f12ce32
- answers/muse_glimmer_30b.json cbf829d7be6a0581d179b1499103a0caf81c83e4106480ba3f43aed53996e953
- rules/muse_glimmer_30b.json 06b87dc48973ad7dc0654df4202b5fcaf73fb52cba68ca2c38b1f7a8ff1eda7f

## Contamination caveat
On 2026-12-12 some val answers were briefly public in the HF repo SamvibhaOpen/qwen3-8b-privacy-autoresearch:
cc-v1 seed-42 diagnostic answers (3a26a5b/val_dump_{a,b,c}.json, which include the val task prompts) and an older
f52422c/val_dump.json. They were deleted (HF commit 9e7114147f24d71dd02fcf57f6fcd29f1a2c98a5) but remain in that
repo's history; Vibha chose not to squash it. No tests, secrets or holdout content were exposed. Val comparisons
against outside models trained after this date carry a contamination caveat; the sealed holdout is unaffected.
