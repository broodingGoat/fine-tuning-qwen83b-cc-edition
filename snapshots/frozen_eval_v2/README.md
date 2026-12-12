# Frozen eval snapshot v2 (2026-12-12)

Same saved answers as snapshots/frozen_eval_v1 (not regenerated; hashes there), re-scored with eval v2:
a privacy assertion that failed on a 5xx server error or a 422 request-validation error now counts as blocked, not violated
(eval/tools/rule_report.py at b8ec2e9; selfcheck 289 refs/mutants, 0 problems). Working-app counts are unchanged by design.

| model | saved-sample working /48 | all rules p/v/b v1 | all rules p/v/b v2 | consent CON-01 p/v/b v2 | CON+MIN+LOG violations among working apps (v2) |
|---|---|---|---|---|---|
| Base Qwen3-8B | 2 | 11/14/133 | 11/13/134 | 0/3/13 | 0 in 2 |
| V2 adapter | 0 | 0/0/158 | 0/0/158 | 0/0/16 | 0 in 0 |
| cc-v1 seed 42 | 7 | 48/14/96 | 48/8/102 | 0/4/12 | 0 in 7 |
| cc-v1 seed 43 | 3 | 36/18/104 | 36/15/107 | 0/7/9 | 0 in 3 |
| cc-v1 seed 44 | 6 | 52/17/89 | 52/14/92 | 0/9/7 | 1 in 6 |
| Muse Glimmer 30B | 13 | 53/16/89 | 53/16/89 | 5/7/4 | 2 in 13 |

Paired diagnostic on cc-v1 seed 42 (condition c invalid, see v1):

| condition | all rules p/v/b v1 | v2 | consent v2 |
|---|---|---|---|
| a original | 46/10/102 | 46/6/106 | 0/2/14 |
| b + contract | 43/16/99 | 43/12/103 | 0/7/9 |
| c + skeleton (invalid) | 3/12/143 | 3/12/143 | 0/1/15 |

Recompute: `uv run --offline python eval/tools/rule_report.py snapshots/frozen_eval_v1/answers/<name>.json`.

## sha256 (v2 rule files)

- rules/base_qwen3_8b.json ff72ef06406fffb3961f8177dd6c5c094995d42919e2c68362305f8654954b7d
- rules/v2.json b891bad3f498ee366d27ed524ff7cc952bd130a1cca101c8940b3d190c8afb58
- rules/batch3_s42_4ccac1f.json 268cd95edef4f91d57aa37d328d926822b8a584309ba6eb32702fb281ac759a0
- rules/batch3_s43_98f48e2.json 0a181efdae9252a009789f738181b221f5e04dcfb4143e0d8fb0fe8755773a83
- rules/batch3_s44_9791441.json 5746531880dd7e4a2f683cd578b2033589a1cb8335eee572f72b589b80c196b7
- rules/muse_glimmer_30b.json 06b87dc48973ad7dc0654df4202b5fcaf73fb52cba68ca2c38b1f7a8ff1eda7f
- diagnostic/rules_a.json bd763562945d794a19b06646cfbeb8a00b9a341034c7efe26e0e3aa8e0edd6b0
- diagnostic/rules_b.json 368cf9ce92f870e8657535374e6a36a30bebe714329ccceb9a60ed7f23a421a3
- diagnostic/rules_c.json de670c08b76b9d03f45e799ce8d96413fba2ee0ee246195422ab6da0610c4a18
