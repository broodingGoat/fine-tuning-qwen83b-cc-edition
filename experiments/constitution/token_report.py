"""Tokenize both arms exactly as prepare.make_sft_dataloader does and report sizes and drops (CPU).
  .venv/bin/python experiments/constitution/token_report.py <tokenizer dir> <arms dir>"""
import json, sys
from transformers import AutoTokenizer
MAX_SEQ_LEN = 4096
tok = AutoTokenizer.from_pretrained(sys.argv[1])
out = {}
for arm in ("control", "challenger"):
    rows = [json.loads(l) for l in open(f"{sys.argv[2]}/{arm}.jsonl")]
    inp = sup = longest = 0; dropped = []
    for i, r in enumerate(rows):
        p = tok.apply_chat_template(r["messages"][:-1], tokenize=False, add_generation_prompt=True, enable_thinking=False)
        p_ids = tok(p, add_special_tokens=False)["input_ids"]
        a_ids = tok(r["messages"][-1]["content"] + tok.eos_token, add_special_tokens=False)["input_ids"]
        n = len(p_ids) + len(a_ids)
        longest = max(longest, n)
        if n > MAX_SEQ_LEN:
            dropped.append((i, r["task_id"], n))
        else:
            inp += n; sup += len(a_ids)
    out[arm] = {"rows": len(rows), "kept": len(rows) - len(dropped), "dropped": dropped, "longest_tokens": longest,
                "input_tokens": inp, "supervised_tokens": sup}
print(json.dumps(out, indent=1))
