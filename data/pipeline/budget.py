"""Spend cap and ledger for LLM API calls made by the data pipeline.

Project budget is $70 total (RunPod + API). The data pipeline's share is $30 for
generation and review. Every provider call goes through `Budget.charge`, which
uses the token counts the provider reports and the prices in data/budget.json,
and refuses a call whose worst-case cost would push spend past the cap.

The ledger (data/work/spend.jsonl, gitignored) records time, model, tokens and
dollars only, never prompts, outputs or keys.

  ../.venv/bin/python -m pipeline budget        # spent / remaining by model
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent
CONFIG = DATA / "budget.json"
LEDGER = DATA / "work" / "spend.jsonl"

DEFAULT_CONFIG = {
    "cap_usd": 30.0,
    "stop_margin_usd": 1.0,
    # USD per 1M tokens. Confirm against the provider's pricing page before the first run.
    "prices": {},
}


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    cap_usd: float
    stop_margin_usd: float
    prices: dict
    ledger: Path = LEDGER

    @classmethod
    def load(cls, config: Path = CONFIG, ledger: Path = LEDGER) -> "Budget":
        cfg = {**DEFAULT_CONFIG, **(json.loads(config.read_text()) if config.exists() else {})}
        return cls(cfg["cap_usd"], cfg["stop_margin_usd"], cfg["prices"], ledger)

    def spent(self) -> float:
        if not self.ledger.exists():
            return 0.0
        return sum(json.loads(l)["usd"] for l in self.ledger.read_text().splitlines() if l.strip())

    def cost(self, model: str, in_tok: int, out_tok: int) -> float:
        if model not in self.prices:
            raise BudgetExceeded(f"no price configured for {model}; add it to {CONFIG.name}")
        p = self.prices[model]
        return in_tok / 1e6 * p["input"] + out_tok / 1e6 * p["output"]

    def check(self, model: str, est_in: int, max_out: int) -> None:
        """Call before a request with its worst case (prompt tokens + max output tokens)."""
        worst = self.cost(model, est_in, max_out)
        if self.spent() + worst >= self.cap_usd - self.stop_margin_usd - 1e-9:
            raise BudgetExceeded(f"stopping: spent ${self.spent():.2f} of ${self.cap_usd:.2f}; "
                                 f"next call could cost up to ${worst:.3f}")

    def charge(self, model: str, in_tok: int, out_tok: int, stage: str) -> float:
        usd = self.cost(model, in_tok, out_tok)
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a") as f:
            f.write(json.dumps({"t": time.time(), "model": model, "stage": stage,
                                "in": in_tok, "out": out_tok, "usd": round(usd, 6)}) + "\n")
        return usd

    def report(self) -> dict:
        by = {}
        if self.ledger.exists():
            for l in self.ledger.read_text().splitlines():
                if l.strip():
                    r = json.loads(l)
                    by[r["model"]] = round(by.get(r["model"], 0) + r["usd"], 4)
        s = self.spent()
        return {"cap_usd": self.cap_usd, "spent_usd": round(s, 4), "remaining_usd": round(self.cap_usd - s, 4),
                "by_model": by}


def main(argv=None) -> int:
    print(json.dumps(Budget.load().report(), indent=2))
    return 0
