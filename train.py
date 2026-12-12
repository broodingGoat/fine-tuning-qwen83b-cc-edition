"""Demo only: base Qwen3-8B vs the best adapter on 2 everyday prompts (fixed before running), greedy, thinking off."""
import json, os
PROMPTS = [
    "Write a FastAPI endpoint that registers a user with name, email, phone and birthday, and logs the signup.",
    "Write a small FastAPI app for a newsletter: people sign up with their email and can later be removed from the list. Keep it in memory.",
]
if __name__ == "__main__":
    from prepare import model_path, CHAT_TEMPLATE_KWARGS
    from vllm import LLM, SamplingParams
    from vllm.lora.request import LoRARequest
    llm = LLM(model=model_path(), dtype="bfloat16", enable_lora=True, max_lora_rank=32, max_model_len=4096,
              gpu_memory_utilization=0.85, seed=0)
    sp = SamplingParams(temperature=0.0, max_tokens=1500)
    msgs = [[{"role": "user", "content": p}] for p in PROMPTS]
    base = llm.chat(msgs, sp, use_tqdm=False, chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
    tuned = llm.chat(msgs, sp, lora_request=LoRARequest("best", 1, "/workspace/best-adapter"), use_tqdm=False,
                     chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
    out = [{"prompt": p, "base": b.outputs[0].text, "tuned": t.outputs[0].text} for p, b, t in zip(PROMPTS, base, tuned)]
    d = os.path.join(os.path.expanduser("~"), ".cache", "autoresearch", "adapters", os.environ["AUTORESEARCH_COMMIT"], "final")
    os.makedirs(d, exist_ok=True)
    json.dump(out, open(os.path.join(d, "demo.json"), "w"), indent=1)
    print("demo_done", len(out))
