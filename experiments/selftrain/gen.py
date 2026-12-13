"""Pod-side: selftrain-v1 generation. For each task in TASKS.json, `draws` blind generations with the cc-v1 adapter
(decoding seeds 0..draws-1, val sampling). Filtering is done on CPU afterwards (filter.py), never here.
usage (pod, autoresearch dir): PILOT_TASK_ROOT=<packs> python gen.py TASKS.json OUT.json ADAPTER_DIR
"""
import hashlib, json, os, sys
sys.path.insert(0, os.getcwd())
from prepare import (MAX_SEQ_LEN, MAX_NEW_TOKENS, EVAL_SAMPLING, CHAT_TEMPLATE_KWARGS, model_path, build_messages,
                     read_task, SPLIT_DIRS)
from vllm import LLM, SamplingParams
from vllm.lora.request import LoRARequest
spec, out, adapter = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
sha = hashlib.sha256(open(os.path.join(adapter, "adapter_model.safetensors"), "rb").read()).hexdigest()
TASK_ROOT = os.environ.get("PILOT_TASK_ROOT", SPLIT_DIRS["train"])   # pods get the 24 packs copied here
tasks = {c["id"]: read_task(os.path.join(TASK_ROOT, c["id"])) for c in spec["tasks"]}
llm = LLM(model=model_path(), dtype="bfloat16", enable_lora=True, max_lora_rank=32, max_loras=1,
          max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.85, enable_prefix_caching=True, seed=0)
lora = LoRARequest("ccv1", 1, adapter)
recs = []
for s in range(max(c["draws"] for c in spec["tasks"])):
    batch = [c for c in spec["tasks"] if s < c["draws"]]
    sp = dict(max_tokens=MAX_NEW_TOKENS, seed=s, **EVAL_SAMPLING)
    gens = llm.chat([build_messages(tasks[c["id"]], "blind") for c in batch], SamplingParams(**sp), lora_request=lora,
                    use_tqdm=False, chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
    for c, g in zip(batch, gens):
        recs.append({"task_id": c["id"], "group": c["group"], "family": c["family"], "inference_seed": s,
                     "adapter_sha256": sha, "sampling": sp, "text": g.outputs[0].text, "finish": g.outputs[0].finish_reason})
    print(f"seed {s}: {len(batch)} generations", flush=True)
json.dump(recs, open(out, "w"))
print(f"selftrain_saved: {len(recs)}")
