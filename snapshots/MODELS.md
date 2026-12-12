# Model versions

## cc-v1 (2026-12-12)
- Recipe: git tag `cc-v1` = commit 4ccac1f (batch-3 SFT data, 1294 rows, unchanged train.py, seed 42). Seeds 43/44: tags stage4/b3s43 (98f48e2), stage4/b3s44 (9791441).
- Base: Qwen/Qwen3-8B @ b968826d9c46dd6066d109eabc6255188de91218, thinking off.
- Weights: https://huggingface.co/SamvibhaOpen/qwen3-8b-privacy-autoresearch/tree/cc-v1/cc-v1 (HF tag `cc-v1`; seeds under cc-v1/seeds/).
  - seed 42 adapter_model.safetensors sha256 2b73a5371ff9aa4a1cb9d7ffc0da3a5074b5d683f32a9214aab8c3187689bb4d
  - seed 43 sha256 b37066fe3878ad31... (see snapshots/frozen_eval_v1/README.md for full hashes)
  - seed 44 sha256 64b4198cb5fca1a8...
- Scores: snapshots/frozen_eval_v1 (eval v1).

## cc-v2 (next)
Builds from cc-v1. Whether it starts from the cc-v1 weights or retrains the cc-v1 recipe with a change is stated in
diagnostics/DECISION_RULE.md before training.
