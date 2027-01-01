"""The money guard. OpenRouter reports the cost of every call; we add it up and stop at the cap."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

# Used only if a response carries no cost. Deliberately on the expensive side (USD per 1M tokens).
FALLBACK_IN, FALLBACK_OUT = 2.0, 10.0


def cost_of(usage: dict) -> float:
    if usage.get("cost") is not None:
        return float(usage["cost"])
    return (usage.get("prompt_tokens", 0) * FALLBACK_IN
            + usage.get("completion_tokens", 0) * FALLBACK_OUT) / 1e6


class Budget:
    def __init__(self, path: Path, per_run: float, per_day: float):
        self.path, self.per_run, self.per_day = path, per_run, per_day
        self.run_usd = 0.0

    def today(self) -> float:
        try:
            return float(json.loads(self.path.read_text()).get(dt.date.today().isoformat(), 0.0))
        except (OSError, ValueError):
            return 0.0

    def add(self, usd: float) -> None:
        self.run_usd += usd
        total = self.today() + usd
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({dt.date.today().isoformat(): total}))

    def over(self) -> str:
        if self.run_usd >= self.per_run:
            return f"this task reached its ${self.per_run:.2f} limit"
        if self.today() >= self.per_day:
            return f"today's ${self.per_day:.2f} limit is used up"
        return ""
