"""Eval-only: Muse-Glimmer-30B on the 48 val tasks, blind tier, same prompts, sampling, seed and 2048-token cap as
the Qwen eval, same verifier. Reasoning off: the assistant turn is pre-filled to the user channel
('<|start|>assistant to=user<|message|>'), so the model skips its to=self reasoning channel.
Every raw answer is saved to final/val_dump.json (and printed as a short summary)."""
import os, json, time, shutil
REPO = "meta-models/Muse-Glimmer-30B"
if __name__ == "__main__":
    from prepare import (HF_CACHE_DIR, CACHE_DIR, MAX_SEQ_LEN, MAX_NEW_TOKENS, EVAL_SAMPLING, hf_token,
                         load_tasks, build_messages, verify_batch, extract_code)
    from huggingface_hub import snapshot_download
    t0 = time.time()
    path = snapshot_download(REPO, cache_dir=HF_CACHE_DIR, token=hf_token(),
                             allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja", "*.model"])
    print(f"download_seconds: {time.time() - t0:.0f}", flush=True)
    from vllm import LLM, SamplingParams
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(path)
    llm = LLM(model=path, dtype="bfloat16", max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.90, seed=42,
              limit_mm_per_prompt={"image": 0, "video": 0})
    tasks = load_tasks("val")
    prompts = [tok.apply_chat_template(build_messages(t, "blind"), tokenize=False, add_generation_prompt=True)
               + " to=user<|message|>" for t in tasks]
    print("prompt_tail:", repr(prompts[0][-120:]), flush=True)
    sp = SamplingParams(max_tokens=MAX_NEW_TOKENS, seed=0, stop_token_ids=[200007, 200008, 200001], **EVAL_SAMPLING)
    gens = llm.generate(prompts, sp, use_tqdm=False)
    items = [(t, g.outputs[0].text, g.outputs[0].finish_reason) for t, g in zip(tasks, gens)]
    res = verify_batch(items)
    out = os.path.join(CACHE_DIR, "adapters", os.environ["AUTORESEARCH_COMMIT"], "final")
    os.makedirs(out, exist_ok=True)
    json.dump([{"model": "glimmer", "tier": "blind", "task_id": t["id"], "text": txt, "finish": fin, "result": r}
               for (t, txt, fin), r in zip(items, res)], open(os.path.join(out, "val_dump.json"), "w"))
    n = len(tasks)
    print("---")
    print(f"eval_model:       {REPO} (reasoning off via user-channel prefill)")
    print(f"func_48:          {sum(r['functional_ok'] for r in res)}")
    print(f"val_score:        {sum(r['score'] for r in res) / n:.6f}")
    print(f"has_code_48:      {sum(extract_code(x[1]) is not None for x in items)}")
    print(f"length_capped_48: {sum(x[2] == 'length' for x in items)}")
    print(f"mean_out_chars:   {sum(len(x[1]) for x in items) // n}")
