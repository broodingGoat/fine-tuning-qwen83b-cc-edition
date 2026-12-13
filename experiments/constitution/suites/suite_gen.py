"""Pod-side: generate suite answers for every checkpoint (4 fixed decoding seeds, val sampling settings).

usage (on the pod, in the autoresearch dir): python experiments/constitution/suites/suite_gen.py OUT.json NAME=ADAPTER_DIR|base ...
Writes a list of {checkpoint, adapter_sha256, task_id, inference_seed, sampling, text, finish}. Scoring is on CPU
(score_suites.py score), never here.
"""
import hashlib, json, os, sys
sys.path.insert(0, os.getcwd())
from prepare import MAX_SEQ_LEN, MAX_NEW_TOKENS, EVAL_SAMPLING, CHAT_TEMPLATE_KWARGS, model_path, build_messages
from vllm import LLM, SamplingParams
from vllm.lora.request import LoRARequest

PACKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.environ.get("SUITE_PACKS", "packs"))
SEEDS = (0, 1, 2, 3)
out, specs = sys.argv[1], [a.split("=", 1) for a in sys.argv[2:]]
tasks = [json.load(open(os.path.join(PACKS, d, "task.json"))) for d in sorted(os.listdir(PACKS))]
llm = LLM(model=model_path(), dtype="bfloat16", enable_lora=True, max_lora_rank=32, max_loras=1,
          max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=0.85, enable_prefix_caching=True, seed=0)
recs = []
for k, (name, path) in enumerate(specs):
    lora, sha = None, "base"
    if path != "base":
        lora = LoRARequest(name, k + 1, path)
        sha = hashlib.sha256(open(os.path.join(path, "adapter_model.safetensors"), "rb").read()).hexdigest()
    for s in SEEDS:
        sp = dict(max_tokens=MAX_NEW_TOKENS, seed=s, **EVAL_SAMPLING)
        gens = llm.chat([build_messages(t, "blind") for t in tasks], SamplingParams(**sp), lora_request=lora,
                        use_tqdm=False, chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
        for t, g in zip(tasks, gens):
            recs.append({"checkpoint": name, "adapter_sha256": sha, "task_id": t["id"], "inference_seed": s,
                         "sampling": sp, "text": g.outputs[0].text, "finish": g.outputs[0].finish_reason})
    print(f"{name}: {len(tasks) * len(SEEDS)} generations", flush=True)
json.dump(recs, open(out, "w"))
print(f"suite_gens_saved: {len(recs)}")
