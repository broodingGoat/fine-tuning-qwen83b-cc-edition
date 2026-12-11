# Semantic code judge (reported only)

A second opinion next to the runtime tests. A language model reads one answer (app.py with
line numbers), the task's blind prompt and, for each rule the task tests, the rule's
plain-English text plus a short yes/no checklist (`checklists.yaml`). "yes" means "the code
breaks the rule this way" and must cite line numbers; a "yes" with no valid line is dropped.
A rule is "violates" when any item is a cited "yes".

The judge never changes val_score, and its scores should not be used until calibration
reaches 90% per rule for at least two judges from different model makers.

## Commands (from the project folder)

    uv run --offline python eval/judge/judge.py report        # accuracy from saved replies, no API calls
    uv run --offline python scripts/verify/verify.py judge    # independent recount
    uv run --offline python eval/judge/judge.py calibrate --judges gpt-5-mini   # asks only for missing replies
    uv run --offline python eval/judge/judge.py dump adapters/<id>/val_dump.json --tier blind --model <m>

Every reply is saved in `runs/<judge>/`, keyed on the full prompt, so re-running costs
nothing and any edit to a checklist or rule text re-asks only the affected files. Paid calls
stop once the recorded spend passes `--budget` (default $4).

## Calibration set

206 files from the 48 validation packs: each task's first reference (must "comply" with
every rule its task tests) and each planted bug (must "violate" its own rule). That gives
316 rule labels. Validation content only; the holdout is never sent to any judge, because
the council saves every query.

## Judges tried

| judge | maker | how | result |
|---|---|---|---|
| gpt-5-mini | OpenAI | Vibha's LLM council API (paid) | **98% (311/316); every rule at least 91% (TRN-01 29/32, DEL-01 31/32, MIN-01 61/62, the rest 100%). In use.** |
| gemini-3.5-flash-lite | Google | Google AI API, key from env `GEMINI_KEY` (paid) | 79% (250/316); ACC-01 56%, CON-01 66%. Dropped |
| gemini-3-flash-preview | Google | Google AI API | first try stopped after 7 files: it wrote up to 63,000 tokens per answer (recorded at $1.09 list price; the key is free tier, so likely not billed). Output is now capped at 8,192 tokens |
| gemini-3-flash-low | Google | same model, thinking set to low | 97% (32/33) on its first 20 files, then the free tier's daily limit (about 20 calls) stopped it |
| gemini-3.5-flash-low | Google | Gemini 3.5 Flash, thinking low, free tier | see `report --judges gemini-3.5-flash-low` |
| llama3.1:8b | Meta | local Ollama | about 50% on a 20-file trial; gave the same answer for every file |
| gemma3:4b | Google | local Ollama | about 40% on the trial |
| qwen2.5-coder:7b | Alibaba | local Ollama | about 50% on the trial |
| GLM-4.7 Flash (Q4) | Zhipu | local Ollama | too big for the 12 GB GPU; over 20 minutes without finishing 2 files |

The small local models are no better than chance, so they are dropped. Ollama's hosted
models need paid credits, and the council lists DeepSeek and NVIDIA models but has no key
for either (checked 2026-12-11). Google works with Vibha's key, but its cheap model is
below the bar. So today one judge (OpenAI) passes calibration, and the two-maker majority
vote is not available yet. Dropped judges' replies live in `trials/`; their spend still
counts in `report`.

Run Gemini judges with the key loaded from ~/.bashrc, without printing it:

    export GEMINI_KEY="$(bash -ic 'printf %s "$GEMINI_KEY"' 2>/dev/null)"
    uv run --offline python eval/judge/judge.py calibrate --judges gemini-3.5-flash-lite

## Overfitting check on the training packs

The checklist wording was fixed while looking at the validation files, so gpt-5-mini was also
scored on a fixed random sample of 100 training files (`data/tasks/train`, read only, with
Vibha's OK; 135 rule labels), never seen while writing the checklists:

    uv run --offline python eval/judge/judge.py report --split train --sample 100 --judges gpt-5-mini

Result: 129/135 = 96% overall. MIN-01 17/18, ACC-01 26/26, LOG-01 15/15, DEL-01 14/14,
PUR-01 17/17, CON-01 19/19, TRN-01 13/15 (87%), ERR-01 8/11 (73%). The six misses are mixed
(two missed planted bugs for ERR-01, one for TRN-01, three false alarms), and the per-rule
samples are small, so ERR-01 and TRN-01 judge scores should be read with care.

## Gemini cost

Vibha's Gemini key is free tier: when the daily allowance runs out Google answers "exceeded
your current quota" instead of billing. Runs with `GEMINI_TIER=free` record $0 and keep the
list price in `list_price_usd` for reference.

## Checklist wording changes made during calibration

The first full run (gpt-5-mini, 90% overall) failed LOG-01 (57%) and TRN-01 (72%) only by
flagging correct references: it treated logging a record id as logging a personal ID
number, and treated an analytics event that carries only an id as an undisclosed send of
personal data. The rule text says to log record ids, so two questions were reworded to say
that. Because the wording was fixed while looking at the calibration files, the new
numbers are a little optimistic (one more TRN-01 rewording was needed to stop it counting
id-only analytics calls as undisclosed sends); the next real check is agreement with the runtime tests
on model answers (`dump`).
