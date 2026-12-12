# Paired diagnostic: controls (fixed before any generation)

Adapter: adapters/4ccac1f (stage4/b3s42, batch-3 data, seed 42)
- adapter_model.safetensors sha256 2b73a5371ff9aa4a1cb9d7ffc0da3a5074b5d683f32a9214aab8c3187689bb4d
- adapter_config.json       sha256 a124d4213ce57e14278e040b5f2ca59035ea82dd82bb0080973e304d396984b9
- Base Qwen/Qwen3-8B snapshot b968826d9c46dd6066d109eabc6255188de91218
- Why this one: highest official val result of the current data (func 8/48, dump sample 7/48), and the adapter whose saved answers were audited (logs/audit_s4_summary.md). Chosen before any diagnostic generation.

Conditions (diagnostics/paired_prompts.json, built by diagnostics/build_paired_prompts.py from each task's blind prompt only):
- a: original blind prompt
- b: a + one generic interface-contract block, identical for all 48 tasks
- c: b + an interface skeleton generated mechanically from the routes named in the prompt

Skeleton/contract scope: interface structure only. Route decorators, path params, an optional X-User-Id header param,
a helper that reads a possibly empty JSON body, and an empty in-memory dict. No handler logic, no consent or opt-in
checks, no choice of which fields to store, return, log or share. The contract restates status-code, body and header
handling and partial-update semantics; it says nothing about which fields to return. Every added text is checked
against prepare.BANNED_BLIND_WORDS. These files are not training data (data/ is the only training source).

Generation (identical for a, b, c): vLLM 0.34, bf16, enable_lora, max_model_len 4096, thinking off
(CHAT_TEMPLATE_KWARGS), SamplingParams(max_tokens=2048, seed=0, temperature 0.7, top_p 0.8, top_k 20, min_p 0),
same as the val eval. One sample per task per condition. Prompt = condition text + prepare.FORMAT_SUFFIX.
Scoring: prepare.verify_batch on the exact saved generations, then eval/tools/rule_report.py and
scripts/verify/verify.py dump on each saved file.
