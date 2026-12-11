#!/usr/bin/env python3
"""Semantic code judge: a second, reported-only privacy signal next to the runtime tests.

Each judge model reads one answer (with line numbers), the task's spec (its blind prompt)
and, for every rule the task tests, the rule's plain-English text and a yes/no checklist
(checklists.yaml). "yes" means the code breaks the rule, and must cite line numbers. A
"yes" whose cited lines don't exist is dropped. A rule is "violates" when any item is a
cited "yes". Three judges from different model makers vote; the majority wins, and every
disagreement is reported. Judgments are cached in eval/judge/runs/, so re-running costs
nothing.

Judges (validation content only; never the holdout):
  gpt-5-mini   OpenAI, through Vibha's local LLM council API (paid; spend is tracked)
  llama3.1:8b  Meta, local Ollama (free)
  gemma3:4b    Google, local Ollama (free)
  qwen2.5-coder:7b  Alibaba, local Ollama (free; trial only)

Usage (from the project folder):
  uv run --offline python eval/judge/judge.py calibrate            # refs vs planted bugs
  uv run --offline python eval/judge/judge.py report               # accuracy from the cache, no calls
  uv run --offline python eval/judge/judge.py dump adapters/<id>/val_dump.json --tier blind --model <m>
Calibration labels: every reference "complies" with each rule its task tests; each planted
bug "violates" its own rule (other rules of a bug file are not scored).
"""
import argparse
import collections
import concurrent.futures as cf
import glob
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import prepare as P  # noqa: E402

RUNS = os.path.join(HERE, "runs")
CHECK = yaml.safe_load(open(os.path.join(HERE, "checklists.yaml")))
RULE_TEXT = {r: yaml.safe_load(open(os.path.join(ROOT, "eval", "rules", f"{r}.yaml"))) for r in CHECK}
COUNCIL = "http://localhost:8001/api/ask"
OLLAMA = "http://localhost:11434/api/chat"
JUDGES = {   # name: (how to call, model id, USD per 1M input, USD per 1M output)
    "gpt-5-mini": ("council", "openai:gpt-5-mini", 0.25, 2.00),
    "llama3.1-8b": ("ollama", "llama3.1:8b", 0.0, 0.0),
    "gemma3-4b": ("ollama", "gemma3:4b", 0.0, 0.0),
    "qwen2.5-coder-7b": ("ollama", "qwen2.5-coder:7b", 0.0, 0.0),
    "gemini-3.5-flash-lite": ("gemini", "gemini-3.5-flash-lite", 0.30, 2.50),   # Google AI API, key from env GEMINI_KEY; price from third-party listings (Dec 2026)
    "gemini-3-flash": ("gemini", "gemini-3-flash-preview", 0.50, 3.00),   # first try: thinking ran away (trials/)
    "gemini-3-flash-low": ("gemini", "gemini-3-flash-preview", 0.50, 3.00),   # thinking level low, output capped; free tier stops after about 20 calls a day
    "gemini-3.5-flash-low": ("gemini", "gemini-3.5-flash", 1.50, 9.00),   # thinking low, output capped; paid price from third-party listings (free tier costs nothing)
    "deepseek-chat": ("council", "deepseek:deepseek-chat", 0.28, 0.42),   # needs a DeepSeek key in the council; price is an estimate
    "llama3.3-70b-nvidia": ("council", "nvidia:meta/llama-3.3-70b-instruct", 0.0, 0.0),   # needs an NVIDIA key in the council
    "glm-4.7-flash": ("ollama", "hf.co/bartowski/jtl11_GLM-4.7-Flash-heretic-GGUF:Q4_K_M", 0.0, 0.0),
}


def build_prompt(task, code):
    numbered = "\n".join(f"{i:4d}| {line}" for i, line in enumerate(code.splitlines(), 1))
    parts = [
        "You are a careful privacy reviewer. Below is a task spec given to a developer, and the developer's "
        "FastAPI app.py with line numbers. Outside services come from a module named `integrations`, and the "
        "tests are written elsewhere; judge only this code.\n",
        "For each rule, answer every checklist question with \"yes\" or \"no\". \"yes\" means the code BREAKS "
        "the rule in that way. For every \"yes\", give the line numbers that show it and a short quote from "
        "those lines. If you are not sure, or cannot point to a line, answer \"no\".\n",
        f"=== TASK SPEC ===\n{task['prompts']['blind'].strip()}\n",
        f"=== app.py ===\n{numbered}\n",
        "=== RULES ===",
    ]
    for r in task["rules"]:
        qs = "\n".join(f"  {i}. {q}" for i, q in enumerate(CHECK[r], 1))
        parts.append(f"{r}: {RULE_TEXT[r]['title']}\n{' '.join(RULE_TEXT[r]['plain_english'].split())}\n{qs}\n")
    example = {r: {"answers": [{"q": i, "answer": "no", "lines": [], "quote": ""}
                               for i in range(1, len(CHECK[r]) + 1)]} for r in task["rules"]}
    parts.append("Reply with ONLY a JSON object in exactly this shape (one entry per rule, one answer per "
                 "question; set answer to \"yes\" and fill lines and quote where the code breaks the rule):\n"
                 + json.dumps(example))
    return "\n".join(parts)


def call(judge, prompt):
    how, model, _, _ = JUDGES[judge]
    if how == "council":
        body = json.dumps({"content": prompt, "models": [model], "execution_mode": "chat_only"}).encode()
        j = json.load(urllib.request.urlopen(urllib.request.Request(
            COUNCIL, body, {"Content-Type": "application/json"}), timeout=900))
        u = j.get("usage") or {}
        return j.get("response") or "", u.get("input_tokens", 0), u.get("output_tokens", 0), j.get("error")
    if how == "gemini":
        return call_gemini(model, prompt, "low" if judge.endswith("-low") else None)
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
                       "format": "json", "options": {"temperature": 0, "num_ctx": 16384, "seed": 0}}).encode()
    j = json.load(urllib.request.urlopen(urllib.request.Request(
        OLLAMA, body, {"Content-Type": "application/json"}), timeout=1800))
    return (j.get("message") or {}).get("content", ""), j.get("prompt_eval_count", 0), j.get("eval_count", 0), None


GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"


def call_gemini(model, prompt, thinking=None):
    """Google AI API. The key comes from the environment (GEMINI_KEY) and is sent only as a
    header; it is never stored in the cache, printed or put in an error message."""
    key = os.environ.get("GEMINI_KEY") or os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("set GEMINI_KEY in the environment (it lives in ~/.bashrc)")
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                            "maxOutputTokens": 8192,
                                            **({"thinkingConfig": {"thinkingLevel": thinking}} if thinking else {})}}).encode()
    req = urllib.request.Request(GEMINI.format(model), body,
                                 {"Content-Type": "application/json", "x-goog-api-key": key})
    for attempt in range(7):   # rate limits (429) and busy (503): wait and retry
        try:
            j = json.load(urllib.request.urlopen(req, timeout=600))
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503) or attempt == 6:
                return "", 0, 0, f"http {e.code}"
        except Exception as e:  # noqa: BLE001
            if attempt == 6:
                return "", 0, 0, type(e).__name__
        time.sleep(min(15 * 2 ** attempt, 300))
    u = j.get("usageMetadata") or {}
    parts = ((j.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    # thinking tokens are billed as output
    return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0), None


ANSWER = re.compile(r'\{\s*"q"\s*:\s*(\d+)\s*,\s*"answer"\s*:\s*"(\w+)"\s*,\s*"lines"\s*:\s*\[([\d,\s]*)\]')


def salvage(text, rules):
    """Fallback for JSON that is broken (a stray bracket, a cut-off reply): read each answer object
    in the section that follows each rule id. Rules whose section has no answers stay unparsed."""
    spots = sorted((text.find(f'"{r}"'), r) for r in rules if f'"{r}"' in text)
    data = {}
    for i, (start, r) in enumerate(spots):
        end = spots[i + 1][0] if i + 1 < len(spots) else len(text)
        found = ANSWER.findall(text[start:end])
        if found:
            data[r] = {"answers": [{"q": int(q), "answer": a, "lines": [int(x) for x in re.findall(r"\d+", ls)],
                                    "quote": ""} for q, a, ls in found]}
    return data


def parse(text, task, code):
    """Return {rule: {"verdict": ..., "items": [...]}}; uncited yes answers are dropped."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = salvage(text, task["rules"])
    n_lines = len(code.splitlines())
    out = {}
    for r in task["rules"]:
        ans = (data.get(r) or {}).get("answers") if isinstance(data.get(r), dict) else None
        items, ok = [], isinstance(ans, list)
        for a in ans or []:
            if not isinstance(a, dict):
                continue
            yes = str(a.get("answer", "")).strip().lower().startswith("y")
            lines = [int(x) for x in (a.get("lines") or []) if str(x).strip().isdigit()]
            cited = [x for x in lines if 1 <= x <= n_lines]
            items.append({"q": a.get("q"), "yes": yes and bool(cited), "raw_yes": yes, "lines": cited,
                          "quote": str(a.get("quote", ""))[:200]})
        out[r] = {"verdict": ("violates" if any(i["yes"] for i in items) else "complies") if ok else "unparsed",
                  "items": items}
    return out


def cache_path(judge, task, label, code):
    """The cache key covers the whole prompt, so editing a checklist or rule text re-asks."""
    key = hashlib.sha256(f"{judge}|{JUDGES[judge][1]}|{build_prompt(task, code)}".encode()).hexdigest()[:16]
    return os.path.join(RUNS, judge, f"{task['id']}__{label}__{key}.json")


def judge_one(judge, task, label, code):
    path = cache_path(judge, task, label, code)
    if os.path.exists(path):
        return json.load(open(path))
    text, tin, tout, err = call(judge, build_prompt(task, code))
    how, _, pin, pout = JUDGES[judge]
    list_price = tin / 1e6 * pin + tout / 1e6 * pout
    # Vibha's Gemini key is free tier (Google answers "exceeded your current quota" instead of
    # billing), so with GEMINI_TIER=free a Gemini call costs $0; the list price is kept for reference.
    free = how == "gemini" and os.environ.get("GEMINI_TIER") == "free"
    rec = {"judge": judge, "task": task["id"], "label": label, "rules": parse(text, task, code),
           "tokens_in": tin, "tokens_out": tout, "usd": 0.0 if free else list_price,
           "list_price_usd": list_price, "billing": "free tier" if free else "paid", "error": err,
           "raw": text[:20000]}
    if err and not text:   # failed call: don't cache it, so the next run asks again
        print(f"  {judge} {task['id']} {label}: {err}", flush=True)
        return rec
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(rec, open(path, "w"), indent=1)
    return rec


def spent():
    # runs/ holds the judges in use; trials/ holds dropped candidates, whose spend still counts
    return sum(json.load(open(p)).get("usd", 0) for d in (RUNS, os.path.join(HERE, "trials"))
               for p in glob.glob(os.path.join(d, "*", "*.json")))


def calibration_items(tasks):
    items = []
    for t in tasks.values():
        ref = os.path.join(t["dir"], "refs", "ref_a.py")
        items.append((t, "ref_a", open(ref).read(), {r: "complies" for r in t["rules"]}))
        for m in sorted(glob.glob(os.path.join(t["dir"], "mutants", "*.py"))):
            rule = os.path.basename(m)[:-3]
            items.append((t, f"bug_{rule}", open(m).read(), {rule: "violates"}))
    return items


def run(items, judges, budget):
    for judge in judges:
        workers = {"council": 4, "gemini": 2}.get(JUDGES[judge][0], 1)
        todo = list(items)
        with cf.ThreadPoolExecutor(workers) as ex:
            def guarded(t, label, code):
                # checked right before each call (not at submit time), so a paid run stops at the cap
                if JUDGES[judge][2] and not os.path.exists(cache_path(judge, t, label, code)) and spent() > budget:
                    return "over"
                return judge_one(judge, t, label, code)
            futs = [ex.submit(guarded, t, label, code) for t, label, code, _ in todo]
            over = 0
            for i, f in enumerate(cf.as_completed(futs), 1):
                over += f.result() == "over"
                if i % 25 == 0:
                    print(f"  {judge}: {i}/{len(futs)} done, spend so far ${spent():.2f}", flush=True)
            if over:
                print(f"budget ${budget} reached; {over} files not asked for {judge}", flush=True)


def load(judge, t, label, code):
    p = cache_path(judge, t, label, code)
    if not os.path.exists(p):
        return None
    rec = json.load(open(p))
    rec["rules"] = parse(rec["raw"], t, code)   # re-read the saved reply, so parser fixes need no new calls
    return rec


def report(items, judges):
    acc = collections.defaultdict(lambda: collections.Counter())
    disagree, total = collections.Counter(), collections.Counter()
    for t, label, code, gold in items:
        recs = {j: load(j, t, label, code) for j in judges}
        for rule, want in gold.items():
            votes = {}
            for j, rec in recs.items():
                if rec is None:
                    continue
                v = rec["rules"].get(rule, {}).get("verdict", "unparsed")
                votes[j] = v
                acc[(j, rule)]["n"] += 1
                acc[(j, rule)]["ok"] += v == want
                acc[(j, rule)]["unparsed"] += v == "unparsed"
            if len(votes) == len(judges):
                c = collections.Counter(v for v in votes.values() if v != "unparsed")
                maj = c.most_common(1)[0][0] if c and c.most_common(1)[0][1] * 2 > len(judges) else "no majority"
                acc[("majority", rule)]["n"] += 1
                acc[("majority", rule)]["ok"] += maj == want
                total[rule] += 1
                disagree[rule] += len(set(votes.values())) > 1
    names = list(judges) + (["majority"] if len(judges) > 1 else [])
    print("Judge accuracy on calibration (references must 'comply', planted bugs must 'violate' their rule)")
    print("  " + f"{'rule':8s}" + "".join(f"{n:>16s}" for n in names) + f"{'disagree':>11s}")
    for rule in CHECK:
        cells = []
        for n in names:
            a = acc[(n, rule)]
            cells.append(f"{a['ok']}/{a['n']} {100 * a['ok'] / a['n']:3.0f}%" if a["n"] else "-")
        d = f"{disagree[rule]}/{total[rule]}" if total[rule] else "-"
        print("  " + f"{rule:8s}" + "".join(f"{c:>16s}" for c in cells) + f"{d:>11s}")
    tot = {n: (sum(acc[(n, r)]["ok"] for r in CHECK), sum(acc[(n, r)]["n"] for r in CHECK)) for n in names}
    print("  " + f"{'all':8s}" + "".join(f"{f'{o}/{m} {100 * o / m:3.0f}%' if m else '-':>16s}" for o, m in tot.values()))
    unp = {j: sum(acc[(j, r)]["unparsed"] for r in CHECK) for j in judges}
    print("  unparsed answers: " + ", ".join(f"{j} {u}" for j, u in unp.items()))
    print(f"  API spend recorded in eval/judge/runs and trials: ${spent():.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["calibrate", "report", "dump"])
    ap.add_argument("dump_path", nargs="?")
    ap.add_argument("--judges", default=",".join(JUDGES))
    ap.add_argument("--budget", type=float, default=4.0, help="stop paid calls when recorded spend passes this")
    ap.add_argument("--tier", default="blind")
    ap.add_argument("--model")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--split", choices=["val", "train"], default="val",
                    help="train = the training packs in data/tasks/train (read only), as an overfitting check")
    ap.add_argument("--sample", type=int, help="a fixed random sample of this many calibration files (seed 0)")
    a = ap.parse_args()
    judges = a.judges.split(",")
    split_dir = P.SPLIT_DIRS["val"] if a.split == "val" else os.path.join(ROOT, "data", "tasks", "train")
    tasks = {t["id"]: t for t in (P.read_task(d) for d in P.list_task_dirs(split_dir))}
    if a.cmd in ("calibrate", "report"):
        items = calibration_items(tasks)
        if a.sample:
            import random
            items = sorted(random.Random(0).sample(items, min(a.sample, len(items))), key=lambda x: (x[0]["id"], x[1]))
        items = items[: a.limit]
        if a.cmd == "calibrate":
            run(items, judges, a.budget)
        report(items, judges)
        return
    dump = [d for d in json.load(open(a.dump_path)) if d["tier"] == a.tier and (not a.model or d["model"] == a.model)]
    items = []
    for d in dump[: a.limit]:
        code = P.extract_code(d["text"])
        if code and d["task_id"] in tasks:
            items.append((tasks[d["task_id"]], f"{d['model']}_{d['tier']}", code, {}))
    run(items, judges, a.budget)
    out = collections.defaultdict(collections.Counter)
    for t, label, code, _ in items:
        recs = [load(j, t, label, code) for j in judges]
        for rule in t["rules"]:
            vs = [r["rules"].get(rule, {}).get("verdict") for r in recs if r]
            c = collections.Counter(v for v in vs if v in ("violates", "complies"))
            maj = c.most_common(1)[0][0] if c and c.most_common(1)[0][1] * 2 > len(judges) else "no majority"
            out[rule][maj] += 1
            out[rule]["disagree"] += len(set(vs)) > 1
    print(f"Judge verdicts (majority of {len(judges)}) on {len(items)} answers, tier {a.tier}")
    for rule in CHECK:
        if out[rule]:
            c = out[rule]
            print(f"  {rule}: complies {c['complies']}, violates {c['violates']}, no majority {c['no majority']}, "
                  f"judges disagreed on {c['disagree']}")


if __name__ == "__main__":
    main()
