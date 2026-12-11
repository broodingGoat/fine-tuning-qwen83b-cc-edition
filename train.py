"""
Autoresearch fine-tuning script. Single-GPU, single-file.
LoRA SFT on the fixed base model, then (optionally) GRPO with verifier rewards.
Usage: uv run train.py   (on the GPU machine; locally use ./run_remote.sh)
"""

import os
os.environ["PYTORCH_ALLOC_CONF"] = "expandable_segments:True"
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

import gc
import math
import time
import random
import shutil

import torch
import torch.nn.functional as F

from prepare import (MAX_SEQ_LEN, MAX_NEW_TOKENS, TIME_BUDGET, CACHE_DIR, TIERS, CHAT_TEMPLATE_KWARGS, model_path,
                     load_tasks, load_sft, make_sft_dataloader, build_messages, verify_batch,
                     evaluate_privacy)

# ---------------------------------------------------------------------------
# Hyperparameters (edit these directly, no CLI flags needed)
# ---------------------------------------------------------------------------

# LoRA
LORA_RANK = 32          # adapter rank (vLLM supports 8, 16, 32, 64, 128)
LORA_ALPHA = 64         # scaling = alpha / rank
LORA_DROPOUT = 0.0
LORA_TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]

# SFT
SFT_LR = 1e-4           # peak learning rate (AdamW)
SFT_BATCH_SIZE = 1      # sequences per micro-batch (reduce if OOM)
SFT_GRAD_ACCUM = 16     # micro-batches per optimizer step
REAL_SFT_WEIGHT = 0.10  # share of SFT micro-batches drawn from real code (data/sft/real_code.jsonl); 0 disables
WEIGHT_DECAY = 0.0
ADAM_BETAS = (0.9, 0.999)
GRAD_CLIP = 1.0
WARMUP_RATIO = 0.05     # fraction of SFT time for LR warmup
WARMDOWN_RATIO = 0.3    # fraction of SFT time for LR warmdown
FINAL_LR_FRAC = 0.0     # final LR as fraction of peak
GRADIENT_CHECKPOINTING = False

# GRPO (keep USE_GRPO = False until a kept run reaches val_score >= 0.20, see program.md)
USE_GRPO = False
SFT_FRACTION = 0.6      # share of TIME_BUDGET spent on SFT when GRPO is on
GRPO_LR = 5e-6
GRPO_GROUP_SIZE = 8     # completions per prompt (G)
GRPO_PROMPTS_PER_STEP = 8
GRPO_TEMPERATURE = 1.0   # rollout temperature (Qwen3 non-thinking mode)
GRPO_MICRO_BATCH = 2    # sequences per forward/backward in the policy update

# vLLM (generation for rollouts and the final evaluation)
VLLM_GPU_MEMORY = 0.35  # fraction of GPU memory vLLM reserves (weights + KV cache)

SEED = 42

# vLLM may start its engine with 'spawn' (after training has initialized CUDA), which re-imports this file:
# the guard keeps the child from re-running training.
if __name__ == "__main__":
    # ---------------------------------------------------------------------------
    # Setup: vLLM, tokenizer, model, optimizer, data
    # ---------------------------------------------------------------------------

    t_start = time.time()
    random.seed(SEED)
    torch.manual_seed(SEED)
    torch.cuda.manual_seed(SEED)
    torch.set_float32_matmul_precision("high")
    device = torch.device("cuda")

    from vllm import LLM, SamplingParams
    from vllm.lora.request import LoRARequest
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model

    base_path = model_path()
    run_tag = os.environ.get("AUTORESEARCH_COMMIT") or time.strftime("%Y%m%d-%H%M%S")
    adapter_root = os.path.join(CACHE_DIR, "adapters", run_tag)
    shutil.rmtree(adapter_root, ignore_errors=True)
    os.makedirs(adapter_root)

    # vLLM first, so it can claim its share of memory before training allocates
    def make_llm():
        return LLM(model=base_path, dtype="bfloat16", enable_lora=True, max_lora_rank=LORA_RANK, max_loras=1,
                   max_model_len=MAX_SEQ_LEN, gpu_memory_utilization=VLLM_GPU_MEMORY,
                   enable_prefix_caching=True, seed=SEED)


    # GRPO needs vLLM during training; SFT-only runs start it after training so SFT gets the whole GPU
    llm = make_llm() if USE_GRPO else None
    vllm_reserved_mb = VLLM_GPU_MEMORY * torch.cuda.get_device_properties(0).total_memory / 1024 / 1024

    tokenizer = AutoTokenizer.from_pretrained(base_path)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(base_path, dtype=torch.bfloat16, attn_implementation="sdpa")
    model.to(device)
    if GRADIENT_CHECKPOINTING:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=LORA_RANK, lora_alpha=LORA_ALPHA, lora_dropout=LORA_DROPOUT,
                                             target_modules=LORA_TARGETS, task_type="CAUSAL_LM"))
    trainable = [p for p in model.parameters() if p.requires_grad]
    num_trainable = sum(p.numel() for p in trainable)
    print(f"Trainable parameters: {num_trainable:,}")

    sft_rows = load_sft()
    sft_loader = make_sft_dataloader(tokenizer, sft_rows, SFT_BATCH_SIZE, seed=SEED)
    real_rows = load_sft("real") if REAL_SFT_WEIGHT > 0 else []
    real_loader = make_sft_dataloader(tokenizer, real_rows, SFT_BATCH_SIZE, seed=SEED + 1) if real_rows else None
    mix_rng = random.Random(SEED)
    print(f"Real-code SFT rows: {len(real_rows):,} (weight {REAL_SFT_WEIGHT if real_loader else 0})")
    print(f"SFT rows: {len(sft_rows):,}")

    optimizer = torch.optim.AdamW(trainable, lr=SFT_LR, betas=ADAM_BETAS, weight_decay=WEIGHT_DECAY)
    for group in optimizer.param_groups:
        group["initial_lr"] = group["lr"]

    sft_budget = 30  # SMOKE TEST ONLY: 30 s of SFT to exercise the post-training path; never score this branch
    print(f"Time budget: {TIME_BUDGET}s (SFT {sft_budget:.0f}s, GRPO {TIME_BUDGET - sft_budget:.0f}s)")


    def sft_loss(x, y):
        """Cross-entropy on the answer tokens only: the vocab projection skips prompt positions (saves memory)."""
        inner = model.base_model.model
        h = inner.model(input_ids=x).last_hidden_state[:, :-1]
        tgt = y[:, 1:]
        keep = tgt != -100
        logits = inner.lm_head(h[keep])
        return F.cross_entropy(logits.float(), tgt[keep])


    def get_lr_multiplier(progress):
        if progress < WARMUP_RATIO:
            return progress / WARMUP_RATIO if WARMUP_RATIO > 0 else 1.0
        elif progress < 1.0 - WARMDOWN_RATIO:
            return 1.0
        else:
            cooldown = (1.0 - progress) / WARMDOWN_RATIO
            return cooldown * 1.0 + (1 - cooldown) * FINAL_LR_FRAC


    def save_adapter(name):
        path = os.path.join(adapter_root, name)
        model.save_pretrained(path)
        return path

    # ---------------------------------------------------------------------------
    # Phase 1: SFT
    # ---------------------------------------------------------------------------

    t_start_training = time.time()
    model.train()
    total_training_time = 0.0
    smooth_train_loss = 0.0
    step = 0
    epoch = 1

    while True:
        torch.cuda.synchronize()
        t0 = time.time()
        for micro_step in range(SFT_GRAD_ACCUM):
            if real_loader is not None and mix_rng.random() < REAL_SFT_WEIGHT:
                x, y, _ = next(real_loader)
            else:
                x, y, epoch = next(sft_loader)
            loss = sft_loss(x, y)   # right padding: pads never attend into real tokens
            train_loss = loss.detach()
            (loss / SFT_GRAD_ACCUM).backward()
        progress = min(total_training_time / sft_budget, 1.0)
        lrm = get_lr_multiplier(progress)
        for group in optimizer.param_groups:
            group["lr"] = group["initial_lr"] * lrm
        torch.nn.utils.clip_grad_norm_(trainable, GRAD_CLIP)
        optimizer.step()
        optimizer.zero_grad(set_to_none=True)

        train_loss_f = train_loss.item()

        # Fast fail: abort if loss is exploding or NaN
        if math.isnan(train_loss_f) or train_loss_f > 100:
            print("FAIL")
            exit(1)

        torch.cuda.synchronize()
        dt = time.time() - t0
        if step > 0:  # first step includes CUDA warmup
            total_training_time += dt

        ema_beta = 0.9
        smooth_train_loss = ema_beta * smooth_train_loss + (1 - ema_beta) * train_loss_f
        debiased_smooth_loss = smooth_train_loss / (1 - ema_beta**(step + 1))
        remaining = max(0, sft_budget - total_training_time)
        print(f"\rsft {step:05d} ({100 * progress:.1f}%) | loss: {debiased_smooth_loss:.6f} | lrm: {lrm:.2f} | "
              f"dt: {dt*1000:.0f}ms | epoch: {epoch} | remaining: {remaining:.0f}s    ", end="", flush=True)

        if step == 0:
            gc.collect()
        step += 1
        if step > 1 and total_training_time >= sft_budget:
            break

    print()
    sft_steps = step
    sft_epochs = epoch

    # ---------------------------------------------------------------------------
    # Phase 2: GRPO (rewards from the sandboxed verifier on train tasks)
    # ---------------------------------------------------------------------------

    grpo_steps = 0
    zero_variance_groups = 0
    total_groups = 0
    mean_reward = 0.0

    if USE_GRPO:
        train_tasks = load_tasks("train")
        rng = random.Random(SEED)
        for group in optimizer.param_groups:
            group["lr"] = GRPO_LR
        sample_params = SamplingParams(n=GRPO_GROUP_SIZE, temperature=GRPO_TEMPERATURE, max_tokens=MAX_NEW_TOKENS)
        while total_training_time < TIME_BUDGET:
            torch.cuda.synchronize()
            t0 = time.time()
            # 1. Rollouts with the current adapter
            path = save_adapter(f"grpo-{grpo_steps}")
            lora = LoRARequest(f"grpo-{grpo_steps}", grpo_steps + 1, path)
            batch = rng.sample(train_tasks, min(GRPO_PROMPTS_PER_STEP, len(train_tasks)))
            gens = llm.chat([build_messages(t) for t in batch], sample_params, lora_request=lora, use_tqdm=False,
                            chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
            # 2. Rewards from the verifier
            items = [(t, o.text, o.finish_reason) for t, g in zip(batch, gens) for o in g.outputs]
            rewards = [r["score"] for r in verify_batch(items)]
            mean_reward = sum(rewards) / len(rewards)
            # 3. Group-relative advantages; groups where every answer scored the same teach nothing
            seqs = []
            for gi, g in enumerate(gens):
                rs = rewards[gi * GRPO_GROUP_SIZE:(gi + 1) * GRPO_GROUP_SIZE]
                mu = sum(rs) / len(rs)
                sd = (sum((r - mu) ** 2 for r in rs) / len(rs)) ** 0.5
                total_groups += 1
                if sd < 1e-6:
                    zero_variance_groups += 1
                    continue
                for o, r in zip(g.outputs, rs):
                    seqs.append((list(g.prompt_token_ids), list(o.token_ids), (r - mu) / (sd + 1e-4)))
            # 4. Policy-gradient update (one on-policy step per batch)
            if seqs:
                n_tokens = sum(len(c) for _, c, _ in seqs)
                for i in range(0, len(seqs), GRPO_MICRO_BATCH):
                    mb = seqs[i:i + GRPO_MICRO_BATCH]
                    T = max(len(p) + len(c) for p, c, _ in mb)
                    ids = torch.full((len(mb), T), tokenizer.pad_token_id, dtype=torch.long)
                    tgt = torch.full((len(mb), T), -100, dtype=torch.long)
                    adv = torch.zeros((len(mb), T), dtype=torch.float32)
                    for b, (p, c, a) in enumerate(mb):
                        ids[b, :len(p) + len(c)] = torch.tensor(p + c)
                        tgt[b, len(p) - 1:len(p) + len(c) - 1] = torch.tensor(c)
                        adv[b, len(p) - 1:len(p) + len(c) - 1] = a
                    ids, tgt, adv = ids.to(device), tgt.to(device), adv.to(device)
                    logits = model(input_ids=ids).logits
                    logp = -F.cross_entropy(logits.float().view(-1, logits.size(-1)), tgt.view(-1),
                                            reduction="none", ignore_index=-100).view(len(mb), T)
                    loss = -(adv * logp).sum() / n_tokens
                    loss.backward()
                    del logits, logp, loss
                torch.nn.utils.clip_grad_norm_(trainable, GRAD_CLIP)
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
            torch.cuda.synchronize()
            dt = time.time() - t0
            total_training_time += dt
            shutil.rmtree(path, ignore_errors=True)
            remaining = max(0, TIME_BUDGET - total_training_time)
            print(f"\rgrpo {grpo_steps:04d} | reward: {mean_reward:.4f} | updates from {len(seqs)} seqs | "
                  f"dt: {dt:.1f}s | remaining: {remaining:.0f}s    ", end="", flush=True)
            grpo_steps += 1
        print()

    # ---------------------------------------------------------------------------
    # Final eval (fixed metric in prepare.py)
    # ---------------------------------------------------------------------------

    model.eval()
    final_path = save_adapter("final")
    peak_train_mb = torch.cuda.max_memory_allocated() / 1024 / 1024
    if llm is None:
        del model, optimizer, trainable
        gc.collect()
        torch.cuda.empty_cache()
        llm = make_llm()
    results = evaluate_privacy(llm, LoRARequest("final", 10_000, final_path))

    t_end = time.time()
    startup_time = t_start_training - t_start
    blind = results["blind"]

    print("---")
    print(f"val_score:        {blind['score']:.6f}")
    print(f"val_strict:       {blind['strict']:.6f}")
    print(f"val_functional:   {blind['functional']:.6f}")
    print(f"val_runaway:      {blind['runaway']:.6f}")
    print(f"guided_score:     {results['guidance']['score']:.6f}")
    print(f"examples_score:   {results['guidance_examples']['score']:.6f}")
    print(f"noise_margin:     {results['noise_margin']:.6f}")
    print(f"val_tasks:        {results['num_tasks']}")
    print(f"func_48:          {round(blind['functional'] * results['num_tasks'])}")
    print(f"training_seconds: {total_training_time:.1f}")
    print(f"total_seconds:    {t_end - t_start:.1f}")
    print(f"peak_vram_mb:     {(peak_train_mb + vllm_reserved_mb) if USE_GRPO else max(peak_train_mb, vllm_reserved_mb):.1f}")
    print(f"sft_steps:        {sft_steps}")
    print(f"sft_epochs:       {sft_epochs}")
    print(f"real_sft_weight:  {REAL_SFT_WEIGHT if real_loader else 0}")
    print(f"grpo_steps:       {grpo_steps}")
    print(f"zero_var_groups:  {zero_variance_groups}/{total_groups}")
    print(f"trainable_M:      {num_trainable / 1e6:.1f}")
    print(f"lora_rank:        {LORA_RANK}")
    print(f"adapter_dir:      {final_path}")
    # Save the blind answers for the per-rule audit (eval/tools/rule_report.py reads this file on CPU).
    # Same prompts, sampling and seed as the eval. Reporting only: runs after the summary, and a failure here
    # never loses the scored result.
    try:
        import json
        from prepare import EVAL_SAMPLING
        val_tasks = load_tasks("val")
        gens = llm.chat([build_messages(t, "blind") for t in val_tasks],
                        SamplingParams(max_tokens=MAX_NEW_TOKENS, seed=0, **EVAL_SAMPLING),
                        lora_request=LoRARequest("final", 10_000, final_path), use_tqdm=False,
                        chat_template_kwargs=CHAT_TEMPLATE_KWARGS)
        res = verify_batch([(t, g.outputs[0].text, g.outputs[0].finish_reason) for t, g in zip(val_tasks, gens)])
        with open(os.path.join(final_path, "val_dump.json"), "w") as f:
            json.dump([{"model": run_tag, "tier": "blind", "task_id": t["id"], "text": g.outputs[0].text,
                        "finish": g.outputs[0].finish_reason, "result": r} for t, g, r in zip(val_tasks, gens, res)], f)
        dump_func = sum(r["functional_ok"] for r in res)
        print(f"dump_func_48:     {dump_func}   (saved blind answers; should match func_48)")
    except Exception as e:
        print(f"dump_func_48:     FAILED ({type(e).__name__}: {e})")
