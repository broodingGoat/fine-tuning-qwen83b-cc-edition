"""Eval-only: score meta-models/Muse-Glimmer-30B (open weights, Apache-2.0) on the 48 val tasks with the
standard eval (same prompts, sampling, seed, 2048-token cap, thinking off, same verifier). No training."""
import os, json, shutil, time
REPO = "meta-models/Muse-Glimmer-30B"
if __name__ == "__main__":
    from prepare import (HF_CACHE_DIR, CACHE_DIR, MAX_SEQ_LEN, MAX_NEW_TOKENS, CHAT_TEMPLATE_KWARGS, EVAL_SAMPLING,
                         hf_token, evaluate_privacy, load_tasks, build_messages, verify_batch)
    from huggingface_hub import snapshot_download
    free_gb = shutil.disk_usage(HF_CACHE_DIR).free / 1e9
    print(f"disk_free_gb:     {free_gb:.0f}")
    assert free_gb > 75, "not enough disk for a 60 GB model"
    t0 = time.time()
    path = snapshot_download(REPO, cache_dir=HF_CACHE_DIR, token=hf_token(), allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model", "*.jinja"])
    print(f"download_seconds: {time.time() - t0:.0f}")
    from vllm import LLM, SamplingParams
    llm = LLM(model=path, dtype="bfloat16", max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.90,
              enable_prefix_caching=True, seed=42, limit_mm_per_prompt={"image": 0})
    r = evaluate_privacy(llm, None)
    b = r["blind"]
    print("---")
    print(f"eval_model:       {REPO}")
    print(f"val_score:        {b['score']:.6f}")
    print(f"val_functional:   {b['functional']:.6f}")
    print(f"val_runaway:      {b['runaway']:.6f}")
    print(f"guided_score:     {r['guidance']['score']:.6f}")
    print(f"examples_score:   {r['guidance_examples']['score']:.6f}")
    print(f"func_48:          {round(b['functional'] * r['num_tasks'])}")
    out = os.path.join(CACHE_DIR, "adapters", os.environ["AUTORESEARCH_COMMIT"], "final")
    os.makedirs(out, exist_ok=True)
    tasks = load_tasks("val")
    gens = llm.chat([build_messages(t, "blind") for t in tasks], SamplingParams(max_tokens=MAX_NEW_TOKENS, seed=0, **EVAL_SAMPLING),
                    use_tqdm=False, chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
    res = verify_batch([(t, g.outputs[0].text, g.outputs[0].finish_reason) for t, g in zip(tasks, gens)])
    json.dump([{"model": "glimmer", "tier": "blind", "task_id": t["id"], "text": g.outputs[0].text,
                "finish": g.outputs[0].finish_reason, "result": x} for t, g, x in zip(tasks, gens, res)],
              open(os.path.join(out, "val_dump.json"), "w"))
    print(f"dump_func_48:     {sum(x['functional_ok'] for x in res)}")
