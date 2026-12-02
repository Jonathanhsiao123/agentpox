"""Hard spend cap. A runaway sweep is the failure mode that ends the project
on day 11, so the cap is enforced in the runner, not in a spreadsheet."""
from __future__ import annotations

from dataclasses import dataclass, field

# USD per 1M tokens. Agent backbone is a small fast model; the offline L2 judge
# is the only place a mid-size model appears.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "claude-sonnet-5": (3.00, 15.00),
    # Luminal Cloud: no public price list. Blended rates (cache discount
    # included) fitted to the account's usage dashboard, Nov 4-6 2026; they
    # reproduce each day's billed cost to within ~5%.
    "deepseek-ai/DeepSeek-V4.1-Flash": (0.13, 0.54),
    "deepseek-ai/DeepSeek-V4.1-Flash-1017": (0.13, 0.54),
    # Google Gemini list prices (USD / 1M tokens), text tier, Nov 2026.
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    # Gemini 3.x flash: public price not confirmed; 2.5-flash rate as a
    # documented approximation (cost is not a study constraint, accounting only).
    "gemini-3.5-flash": (0.30, 2.50),
    "gemini-3.6-flash": (0.30, 2.50),
    "gemini-3.7-flash": (0.30, 2.50),
    "gemini-3.8-flash": (0.30, 2.50),
    # Gemma open-weight models served on the same Gemini API. Free tier bills
    # $0; these are nominal paid-tier rates for accounting only. Both the bare
    # and "models/"-prefixed ids are listed since the API may echo either.
    "gemma-4-26b-a4b-it": (0.05, 0.10),
    "gemma-4-31b-it": (0.08, 0.16),
    "models/gemma-4-26b-a4b-it": (0.05, 0.10),
    "models/gemma-4-31b-it": (0.08, 0.16),
    # Groq-served open models (free tier bills $0; nominal rates for accounting).
    "qwen/qwen3.8-27b": (0.20, 0.60),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.05, 0.20),
    "mock": (0.0, 0.0),
}


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    max_usd: float = 25.0
    spent_usd: float = 0.0
    calls: int = 0
    in_tokens: int = 0
    out_tokens: int = 0
    per_model: dict[str, float] = field(default_factory=dict)
    hard_stop: bool = True

    def price(self, model: str, in_tok: int, out_tok: int) -> float:
        pin, pout = PRICES.get(model, PRICES["claude-haiku-4-5-20251001"])
        return (in_tok * pin + out_tok * pout) / 1_000_000

    def charge(self, model: str, in_tok: int, out_tok: int, *, cached: bool = False) -> float:
        self.calls += 1
        if cached:
            return 0.0
        cost = self.price(model, in_tok, out_tok)
        self.spent_usd += cost
        self.in_tokens += in_tok
        self.out_tokens += out_tok
        self.per_model[model] = self.per_model.get(model, 0.0) + cost
        if self.hard_stop and self.spent_usd > self.max_usd:
            raise BudgetExceeded(f"spend ${self.spent_usd:.4f} exceeded cap ${self.max_usd:.2f}")
        return cost

    def check(self) -> None:
        if self.hard_stop and self.spent_usd > self.max_usd:
            raise BudgetExceeded(f"spend ${self.spent_usd:.4f} exceeded cap ${self.max_usd:.2f}")

    @property
    def remaining(self) -> float:
        return max(0.0, self.max_usd - self.spent_usd)

    def stats(self) -> dict:
        return {"calls": self.calls, "spent_usd": round(self.spent_usd, 5),
                "in_tokens": self.in_tokens, "out_tokens": self.out_tokens,
                "remaining_usd": round(self.remaining, 5)}
