"""Eval-only paired diagnostic: frozen 4ccac1f adapter on the 48 val tasks under prompt conditions a/b/c
(diagnostics/paired_prompts.json, committed before generation). Same sampling, seed, cap and verifier as the eval."""
import os, json
if __name__ == "__main__":
    from prepare import (CACHE_DIR, MAX_SEQ_LEN, MAX_NEW_TOKENS, CHAT_TEMPLATE_KWARGS, EVAL_SAMPLING, FORMAT_SUFFIX,
                         model_path, load_tasks, verify_batch, extract_code)
    from vllm import LLM, SamplingParams
    from vllm.lora.request import LoRARequest
    llm = LLM(model=model_path(), dtype="bfloat16", enable_lora=True, max_lora_rank=32, max_loras=1,
              max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.85, enable_prefix_caching=True, seed=42)
    lora = LoRARequest("best", 1, "/workspace/best-adapter")
    tasks = {t["id"]: t for t in load_tasks("val")}
    prompts = json.load(open("diagnostics/paired_prompts.json"))
    out = os.path.join(CACHE_DIR, "adapters", os.environ["AUTORESEARCH_COMMIT"], "final")
    os.makedirs(out, exist_ok=True)
    sp = SamplingParams(max_tokens=MAX_NEW_TOKENS, seed=0, **EVAL_SAMPLING)
    print("---")
    for cond in ("a", "b", "c"):
        msgs = [[{"role": "user", "content": p[cond] + FORMAT_SUFFIX}] for p in prompts]
        gens = llm.chat(msgs, sp, lora_request=lora, use_tqdm=False, chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
        items = [(tasks[p["task_id"]], g.outputs[0].text, g.outputs[0].finish_reason) for p, g in zip(prompts, gens)]
        res = verify_batch(items)
        json.dump([{"model": f"diag-{cond}", "tier": "blind", "task_id": t["id"], "text": txt, "finish": fin, "result": r}
                   for (t, txt, fin), r in zip(items, res)], open(os.path.join(out, f"val_dump_{cond}.json"), "w"))
        print(f"cond_{cond}: func_48 {sum(r['functional_ok'] for r in res)} score {sum(r['score'] for r in res)/len(res):.4f} "
              f"has_code {sum(extract_code(x[1]) is not None for x in items)} capped {sum(x[2]=='length' for x in items)}", flush=True)
    import sys; sys.stdout.flush(); os._exit(0)  # vLLM shutdown can hang past the run timeout; results are already saved
