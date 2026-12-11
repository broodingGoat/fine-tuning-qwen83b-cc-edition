# autoresearch

This is an experiment to have the LLM do its own research. The goal: fine-tune a small coding model so that it writes working code that also protects people's data (access control, data minimization, no personal data in logs, and so on) by default, even when the prompt never mentions it.

## Setup

To set up a new experiment, work with the user to:

1. **Agree on a run tag**: propose a tag based on today's date (e.g. `mar5`). The branch `autoresearch/<tag>` must not already exist — this is a fresh run.
2. **Create the branch**: `git checkout -b autoresearch/<tag>` from current master.
3. **Read the in-scope files**: The repo is small. Read these files for full context:
   - `README.md` — repository context.
   - `prepare.py` — fixed constants, model download, task checks, verifier, SFT dataloader, evaluation. Do not modify.
   - `train.py` — the file you modify. LoRA setup, optimizer, SFT and GRPO training loops.
4. **Verify data exists**: Run `./run_remote.sh --check`. It confirms on the GPU machine that the model is downloaded and `~/.cache/autoresearch/tasks_manifest.json` exists. If not, tell the human to run `./run_remote.sh --setup`.
5. **Check the budget**: Run `./run_remote.sh --spend`. If the last line is not `budget_status: OK`, tell the human.
6. **Initialize results.tsv**: Create `results.tsv` with just the header row. The baseline will be recorded after the first run.
7. **Confirm and go**: Confirm setup looks good.

Once you get confirmation, kick off the experimentation.

## Experimentation

Each experiment runs on a single remote GPU (never on this machine's GPU). The training script runs for a **fixed time budget of 10 minutes** (wall clock training time, excluding startup and the final evaluation). You launch it simply as: `./run_remote.sh`. It copies the committed code to the GPU machine, runs `uv run train.py` there, and prints the output here.

**What you CAN do:**
- Modify `train.py` — this is the only file you edit. Everything is fair game: LoRA rank and targets, optimizer, learning rates, schedules, batch sizes, the SFT/GRPO split, the share of real-code SFT rows (`REAL_SFT_WEIGHT`, 0 disables), the GRPO algorithm, etc.

**What you CANNOT do:**
- Modify `prepare.py`. It is read-only. It contains the fixed evaluation, data loading, tokenizer, and training constants (time budget, sequence length, etc).
- Install new packages or add dependencies. You can only use what's already in `pyproject.toml`.
- Modify the evaluation harness. The `evaluate_privacy` function in `prepare.py` is the ground truth metric.
- Change the base model, the prompts, the generation settings used for evaluation, or anything under `eval/`. Never read `eval/tasks/holdout/`, and never run `prepare.py --holdout`: the locked holdout is run only by the human, at checkpoints they choose.
- Edit anything under `data/`. Training data comes from the separate data pipeline.
- Mention privacy, security or data protection in any prompt or system message. The model must learn the behavior, not be told it.

**The goal is simple: get the highest val_score.** val_score is measured on blind prompts (no privacy hints). Since the time budget is fixed, you don't need to worry about training time — it's always 10 minutes. Everything is fair game in `train.py`. The only constraint is that the code runs without crashing and finishes within the time budget.

**VRAM** is a soft constraint. The GPU has 80GB; aim for about 65–72GB peak so there is headroom against out-of-memory crashes.

**GRPO gate**: keep `USE_GRPO = False` until a kept run reaches val_score >= 0.20. Reinforcement learning cannot learn from a model that almost never passes the tests.

**Simplicity criterion**: All else being equal, simpler is better. A small improvement that adds ugly complexity is not worth it. Conversely, removing something and getting equal or better results is a great outcome — that's a simplification win. When evaluating whether to keep a change, weigh the complexity cost against the improvement magnitude. A tiny val_score improvement that adds 20 lines of hacky code? Probably not worth it. Equal val_score from deleting code? Definitely keep. An improvement of ~0 but much simpler code? Keep.

**The first run**: Your very first run should always be to establish the baseline, so you will run the training script as is.

## Research standards

Hold to the standard of a peer-reviewed systems paper: own the outcome, earn every commit, make every run count.

**Research mindset and debugging philosophy**

- **Formulate a falsifiable hypothesis first.** Before a run starts, its `results.tsv` row has a hypothesis ("X should raise functional passes because Y") and a falsifier ("if func/48 does not rise by more than the seed noise, Y is wrong"). No row, no run.
- **Diagnose symptoms before tuning.** When scores are flat or fall, look at why answers fail (failure categories, per-rule pass / violated / blocked) before changing hyperparameters. Spend at most one cheap diagnostic per regression: CPU analysis of saved answers, or one short run. If that does not find the cause, record it as unexplained and move on.
- **Distrust noisy scalar wins.** val_score is higher-is-better, but a single run is not evidence. The measured seed noise is currently about ±2 functional passes of 48 (the same config scored 0.078 and 0.042 on two seeds). Call a result *inconclusive* only when it is within that noise, and say how you know (the seed spread you measured). Never claim a cause you did not test.
- **Build institutional memory in results.tsv.** Every run, including crashes and failed ideas, gets a row with a one-line takeaway. Keep every run's full log in `logs/<commit>.log` (copy `run.log` there after each run; `logs/` is not committed).

**Earn every commit.** Keep a change only if it beats the best kept run by more than the measured seed noise, the gain holds on a second seed, and a coherence check passes: no repetition loops or runaway answers (val_runaway stays 0) and the generated apps still run (functional passes do not fall). Otherwise reset.

**Make every run count.** A failed or crashed run still gets its takeaway, so the next idea starts from what it taught.

**Scope.** The base model (Qwen3-8B) and the GPU budget stop are fixed. Never touch the holdout in any way. Val may be analyzed by failure category and per-rule results, but never by reading the val test code or tuning to individual val tasks. If the diagnosis points outside `train.py` (training data, eval, prompts), stop the loop and report the evidence to the human instead of working around it.

## Output format

Once the script finishes it prints a summary like this:

```
---
val_score:        0.412500
val_strict:       0.250000
val_functional:   0.708333
val_runaway:      0.000000
guided_score:     0.520833
examples_score:   0.583333
noise_margin:     0.041667
val_tasks:        24
training_seconds: 600.4
total_seconds:    812.9
peak_vram_mb:     61440.0
sft_steps:        212
sft_epochs:       3
grpo_steps:       0
zero_var_groups:  0/0
trainable_M:      80.7
lora_rank:        32
adapter_dir:      /root/.cache/autoresearch/adapters/a1b2c3d/final
```

(Example numbers only.) `val_score` is the blind tier; `guided_score` and `examples_score` are the same tasks with basic guidance and with guidance plus examples. Report all three, but keep or discard on `val_score` only.

Note that the script is configured to always stop after 10 minutes of training. You can extract the key metric from the log file:

```
grep "^val_score:" run.log
```

## Logging results

When an experiment is done, log it to `results.tsv` (tab-separated, NOT comma-separated — commas break in descriptions).

The TSV has a header row and 13 columns:

```
commit	val_score	guided_score	examples_score	memory_gb	status	description	hypothesis	falsifier	func_48	rules	verdict	takeaway
```

1. git commit hash (short, 7 chars)
2. val_score achieved (e.g. 0.412500) — use 0.000000 for crashes
3. guided_score — use 0.000000 for crashes
4. examples_score — use 0.000000 for crashes
5. peak memory in GB, round to .1f (e.g. 60.0 — divide peak_vram_mb by 1024) — use 0.0 for crashes
6. status: `keep`, `discard`, or `crash`
7. short text description of what this experiment tried (include the SFT row count and seed)
8. hypothesis: what the change should do and why (written before the run)
9. falsifier: the result that would show the hypothesis wrong (written before the run)
10. func_48: blind functional passes out of 48 (val_functional × 48)
11. rules: per-rule pass/violated/blocked counts for the blind answers, e.g. `MIN 11/5/15 ACC 8/0/16 ...` (blocked = the rule's test never reached its privacy check because the app crashed or a setup call failed)
12. verdict: `better`, `worse`, or `inconclusive` (within the measured seed noise; name the spread)
13. takeaway: one line on what this run taught, also for crashes

Example:

```
commit	val_score	guided_score	examples_score	memory_gb	status	description
a1b2c3d	0.412500	0.520833	0.583333	60.0	keep	baseline
b2c3d4e	0.479167	0.541667	0.604167	60.2	keep	increase LoRA rank to 64
c3d4e5f	0.437500	0.520833	0.583333	60.0	discard	lower SFT LR to 5e-5 (within noise margin)
d4e5f6g	0.000000	0.000000	0.000000	0.0	crash	SFT batch 16 (OOM)
```

## The experiment loop

The experiment runs on a dedicated branch (e.g. `autoresearch/dec10`).

LOOP FOREVER:

1. Look at the git state: the current branch/commit we're on. Run `./run_remote.sh --spend`; if the last line says `budget_status: STOP`, run `./run_remote.sh --terminate` and stop (see BUDGET below).
2. Tune `train.py` with an experimental idea by directly hacking the code.
3. git commit
4. Run the experiment: `./run_remote.sh > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)
5. Read out the results: `grep "^val_score:\|^guided_score:\|^examples_score:\|^noise_margin:\|^peak_vram_mb:" run.log`
6. If the grep output is empty, the run crashed. Run `tail -n 50 run.log` to read the Python stack trace and attempt a fix. If you can't get things to work after more than a few attempts, give up.
7. Record the results in the tsv (NOTE: do not commit the results.tsv file, leave it untracked by git)
8. If val_score beats the best kept val_score by more than the measured seed noise, re-run the same commit on a second seed. If the gain holds and the coherence check passes (see Research standards), you "advance" the branch, keeping the git commit
9. Otherwise, you git reset back to where you started. Small differences are noise, and keeping them means keeping lucky runs.

The idea is that you are a completely autonomous researcher trying things out. If they work, keep. If they don't, discard. And you're advancing the branch so that you can iterate. If you feel like you're getting stuck in some way, you can rewind but you should probably do this very very sparingly (if ever).

**Timeout**: Each experiment should take ~15 minutes total (10 minutes of training plus startup and evaluation). If a run exceeds 25 minutes, kill it and treat it as a failure (discard and revert).

**Crashes**: If a run crashes (OOM, or a bug, or etc.), use your judgment: If it's something dumb and easy to fix (e.g. a typo, a missing import), fix it and re-run. If the idea itself is fundamentally broken, just skip it, log "crash" as the status in the tsv, and move on.

**NEVER STOP**: Once the experiment loop has begun (after the initial setup), do NOT pause to ask the human if you should continue. Do NOT ask "should I keep going?" or "is this a good stopping point?". The human might be asleep, or gone from a computer and expects you to continue working *indefinitely* until you are manually stopped. You are autonomous. If you run out of ideas, think harder — read papers referenced in the code, re-read the in-scope files for new angles, try combining previous near-misses, try more radical architectural changes. The loop runs until the human interrupts you, the GPU budget is spent, or the diagnosis points outside `train.py` (see Research standards: then stop and report).

**BUDGET**: The only automatic stop is money. `./run_remote.sh --spend` reports GPU spend so far against the GPU budget (from `remote.env`, default $50; Vibha raised it from $40 on 2026-12-11), with a safety margin of one more run. When it says `budget_status: STOP`, run `./run_remote.sh --terminate`, confirm it printed `terminated pod`, and stop the loop with a short summary. If termination fails, tell the human to stop the pod in the RunPod console. `./run_remote.sh` also refuses to start a run past the budget, and terminates the pod itself. Never edit `spend.tsv`, `remote.env`, or the budget code in `run_remote.sh`.

As an example use case, a user might leave you running while they sleep. If each experiment takes you ~15 minutes then you can run approx 4/hour, for a total of about 30 over the duration of the average human sleep. The user then wakes up to experimental results, all completed by you while they slept!
