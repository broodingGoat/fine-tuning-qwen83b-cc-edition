"""Model calls for the data pipeline, via Vibha's local LLM council or directly (The AI Counsel, http://localhost:8001).

Each call is a one-model `chat_only` request to the council's POST /api/ask, so
the council's stored provider credentials are used and this pipeline never sees
a key. The council saves each call as a conversation in its own history.

Every call goes through budget.Budget: a worst-case check before the request and
a ledger charge after it, using the prices in data/budget.json (not the council's
own estimate). Muse (Ollama cloud subscription) is priced at $0.

Raw responses are kept in data/work/calls/ (gitignored) for auditing.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from .budget import Budget, DATA

COUNCIL_URL = os.environ.get("COUNCIL_URL", "http://localhost:8001")
MUSE = "ollama:muse-spark-open:cloud"
OPENAI = "openai:gpt-6-sol"
GEMMA = "ollama:gemma3:4b"   # local Ollama via the council; $0
QCODER = "ollama:qwen2.5-coder:7b"  # local Ollama, direct; $0 (batch 4 general-code solver)
CALL_DIR = DATA / "work" / "calls"

# Worst-case output tokens assumed by the pre-call budget check (the council sets no max_tokens).
WORST_OUT_TOKENS = 40_000


class ProviderError(RuntimeError):
    pass


def approx_tokens(text: str) -> int:
    return len(text) // 3 + 50  # deliberately high (real ratio is ~4 chars/token)


# Route per model. "council" = POST /api/ask on the council. "direct" = the provider's own API:
# OpenAI chat completions (OPENAI_API_KEY from the environment, never printed or logged; no
# temperature, since gpt-6-sol only accepts the default and the council's preflight sends 0.0),
# or the local Ollama daemon for Muse (needs `ollama signin`).
ROUTE = {OPENAI: os.environ.get("OPENAI_ROUTE", "direct"), MUSE: os.environ.get("MUSE_ROUTE", "direct"),
         GEMMA: os.environ.get("GEMMA_ROUTE", "council"), QCODER: "direct"}
MAX_OUT = 32_000


def _post(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ProviderError(f"HTTP {e.code} {e.read()[:300]!r}") from None
    except Exception as e:
        raise ProviderError(f"{type(e).__name__}: {e}") from None


def _direct(model: str, prompt: str, timeout: float) -> dict:
    msgs = [{"role": "user", "content": prompt}]
    if model.startswith("openai:"):
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ProviderError("OPENAI_API_KEY is not set in this environment")
        d = _post("https://api.openai.com/v1/chat/completions",
                  {"model": model.split(":", 1)[1], "messages": msgs, "max_completion_tokens": MAX_OUT},
                  {"Authorization": f"Bearer {key}"}, timeout)
        u = d.get("usage") or {}
        return {"response": d["choices"][0]["message"].get("content"), "error": None,
                "finish": d["choices"][0].get("finish_reason"),
                "usage": {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")}}
    if model.startswith("ollama:"):
        d = _post(os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/chat",
                  {"model": model.split(":", 1)[1], "messages": msgs, "stream": False}, {}, timeout)
        return {"response": (d.get("message") or {}).get("content"), "error": d.get("error"),
                "finish": d.get("done_reason"),
                "usage": {"input_tokens": d.get("prompt_eval_count"), "output_tokens": d.get("eval_count")}}
    raise ProviderError(f"no direct route for {model}")


def ask(model: str, prompt: str, stage: str, budget: Budget | None = None, timeout: float = 900) -> dict:
    """Returns {"text", "model", "in", "out", "usd", "council_cost", "finish"}; raises ProviderError."""
    budget = budget or Budget.load()
    budget.check(model, approx_tokens(prompt), MAX_OUT if ROUTE.get(model) == "direct" else WORST_OUT_TOKENS)
    t0 = time.time()
    if ROUTE.get(model) == "direct":
        try:
            data = _direct(model, prompt, timeout)
        except ProviderError as e:
            raise ProviderError(f"{model}: {e}") from None
        return _finish(model, prompt, stage, budget, data, t0)
    try:
        data = _post(f"{COUNCIL_URL}/api/ask",
                     {"content": prompt, "models": [model], "execution_mode": "chat_only"}, {}, timeout)
    except ProviderError as e:
        raise ProviderError(f"{model}: {e}") from None
    return _finish(model, prompt, stage, budget, data, t0)


def _finish(model, prompt, stage, budget, data, t0) -> dict:
    usage = data.get("usage") or {}
    in_tok = usage.get("input_tokens") or approx_tokens(prompt)
    out_tok = (usage.get("output_tokens") or approx_tokens(data.get("response") or "")) + (usage.get("reasoning_tokens") or 0)
    # Charge even on a model error: tokens may have been billed.
    usd = budget.charge(model, in_tok, out_tok, stage)
    CALL_DIR.mkdir(parents=True, exist_ok=True)
    cid = hashlib.sha256(f"{t0}{model}{prompt}".encode()).hexdigest()[:12]
    (CALL_DIR / f"{int(t0)}_{stage}_{cid}.json").write_text(json.dumps(
        {"model": model, "stage": stage, "secs": round(time.time() - t0, 1), "usage": usage,
         "usd_ledger": usd, "council_cost": (data.get("cost") or {}).get("total_cost"),
         "error": data.get("error"), "prompt": prompt, "response": data.get("response")}, indent=1))
    if data.get("error") or not data.get("response"):
        raise ProviderError(f"{model}: {str(data.get('error'))[:300] or 'empty response'}")
    return {"text": data["response"], "model": model, "in": in_tok, "out": out_tok, "usd": usd,
            "council_cost": (data.get("cost") or {}).get("total_cost"), "finish": data.get("finish", "stop")}
