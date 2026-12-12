"""Run eval/judge/judge.py with gpt-5-mini called directly through the OpenAI API instead of via the local
LLM council (whose OpenAI key was empty on 2026-12-12). eval/ is not modified: this imports judge.py, adds a
judge named "gpt-5-mini-direct" (same model id, same prices, same prompt and parser) and routes it to
https://api.openai.com/v1/chat/completions with OPENAI_API_KEY from the environment (never printed).
Its answers are cached in eval/judge/runs/gpt-5-mini-direct/, so spent() still counts them against the cap.

Usage (same arguments as judge.py):
  uv run --offline python diagnostics/judge_direct.py report --judges gpt-5-mini,gpt-5-mini-direct --sample 24
  uv run --offline python diagnostics/judge_direct.py dump <dump.json> --judges gpt-5-mini-direct --budget 9.9
"""
import importlib.util, json, os, sys, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("judge", os.path.join(ROOT, "eval", "judge", "judge.py"))
J = importlib.util.module_from_spec(spec)
spec.loader.exec_module(J)

J.JUDGES["gpt-5-mini-direct"] = ("direct", "gpt-5-mini", 0.25, 2.00)   # retired by OpenAI (404 model_not_found, 2026-12-12)
J.JUDGES["gpt-5.4-mini-direct"] = ("direct", "gpt-5.4-mini", 0.75, 4.50)   # replacement; official list price, Dec 2026
J.JUDGES["gpt-5.4-direct"] = ("direct", "gpt-5.4", 2.50, 15.00)   # aggregator list price, Dec 2026
_orig_call = J.call


def call(judge, prompt):
    how, model, _, _ = J.JUDGES[judge]
    if how != "direct":
        return _orig_call(judge, prompt)
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", body,
                                 {"Content-Type": "application/json",
                                  "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})
    try:
        j = json.load(urllib.request.urlopen(req, timeout=900))
    except urllib.error.HTTPError as e:
        return "", 0, 0, f"HTTP {e.code}: {e.read()[:300]!r}"
    except Exception as e:  # network errors are returned, not cached
        return "", 0, 0, repr(e)[:300]
    u = j.get("usage") or {}
    return j["choices"][0]["message"].get("content") or "", u.get("prompt_tokens", 0), u.get("completion_tokens", 0), None


J.call = call
if __name__ == "__main__":
    J.main()
