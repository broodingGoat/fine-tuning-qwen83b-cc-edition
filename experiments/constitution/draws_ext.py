"""Pre-registered extension (draw spread > paired gain): decoding seeds 4-7 on every checkpoint.

usage (on the pod, in the autoresearch dir): python draws_ext.py OUT.json NAME=ADAPTER_DIR|base ...
Same prompts (blind val), sampling (EVAL_SAMPLING, MAX_NEW_TOKENS) and scoring (prepare.verify_batch) as the
draws written by train_exp.py; records have the same fields so score_draws.py can merge them.
"""
import hashlib, json, os, sys
sys.path.insert(0, os.getcwd())
from prepare import (MAX_SEQ_LEN, MAX_NEW_TOKENS, EVAL_SAMPLING, CHAT_TEMPLATE_KWARGS, model_path, build_messages,
                     load_tasks, verify_batch, extract_code)
from vllm import LLM, SamplingParams
from vllm.lora.request import LoRARequest

SEEDS = (4, 5, 6, 7)
out, specs = sys.argv[1], [a.split("=", 1) for a in sys.argv[2:]]
val = load_tasks("val")
llm = LLM(model=model_path(), dtype="bfloat16", enable_lora=True, max_lora_rank=32, max_loras=1,
          max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.85, enable_prefix_caching=True, seed=0)
recs = []
for k, (name, path) in enumerate(specs):
    lora, sha = None, "base"
    if path != "base":
        lora = LoRARequest(name, k + 1, path)
        sha = hashlib.sha256(open(os.path.join(path, "adapter_model.safetensors"), "rb").read()).hexdigest()
    for ds in SEEDS:
        sp = dict(max_tokens=MAX_NEW_TOKENS, seed=ds, **EVAL_SAMPLING)
        gens = llm.chat([build_messages(t, "blind") for t in val], SamplingParams(**sp), lora_request=lora,
                        use_tqdm=False, chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
        res = verify_batch([(t, g.outputs[0].text, g.outputs[0].finish_reason) for t, g in zip(val, gens)])
        for t, g, r in zip(val, gens, res):
            p = build_messages(t, "blind")[0]["content"]
            recs.append({"gen_id": f"{name}/{t['id']}/blind/d{ds}", "experiment": "constitution-v1-ext", "commit": name,
                         "arm": name, "adapter_sha256": sha, "task_id": t["id"], "tier": "blind",
                         "prompt_sha256": hashlib.sha256(p.encode()).hexdigest(), "inference_seed": ds, "sampling": sp,
                         "text": g.outputs[0].text, "finish": g.outputs[0].finish_reason,
                         "code": extract_code(g.outputs[0].text), "result": r})
        print(f"{name} d{ds} strict {sum(r['strict_pass'] for r in res)} func {sum(r['functional_ok'] for r in res)}", flush=True)
json.dump(recs, open(out, "w"))
print(f"ext_saved: {len(recs)}")
