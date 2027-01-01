"""Skill compiler: a run that was fully verified becomes a recipe that needs no model next time.

    command:  type "hello team" into notepad
    template: type "{0}" into notepad
    steps:    ... type {0} ... expect value_contains {0}

Quoted words are the parameters. Replayed steps still pass the safety gate and are still verified;
the first mismatch drops back to the model (self-healing), and the next good run overwrites the recipe.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .schema import Step

_QUOTED = re.compile(r'"([^"]+)"')


def parameterise(command: str) -> tuple[str, list[str]]:
    values: list[str] = []

    def slot(match: re.Match) -> str:
        values.append(match.group(1))
        return '"{%d}"' % (len(values) - 1)

    template = _QUOTED.sub(slot, " ".join(command.split()))
    return template.lower(), values


def _swap(text: str, old: list[str], new: list[str]) -> str:
    for before, after in zip(old, new):
        text = text.replace(before, after)
    return text


class SkillStore:
    def __init__(self, path: Path):
        self.path = path

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def find(self, command: str) -> list[Step]:
        template, values = parameterise(command)
        stored = self._load().get(template)
        if not stored:
            return []
        slots = ["{%d}" % i for i in range(len(values))]
        steps = []
        for raw in stored:
            raw = dict(raw, text=_swap(raw["text"], slots, values),
                       expect_value=_swap(raw["expect_value"], slots, values))
            steps.append(Step.model_validate(raw))
        return steps

    def save(self, command: str, steps: list[Step]) -> None:
        template, values = parameterise(command)
        slots = ["{%d}" % i for i in range(len(values))]
        recipe = []
        for step in steps:
            raw = step.model_dump()
            raw["text"] = _swap(raw["text"], values, slots)
            raw["expect_value"] = _swap(raw["expect_value"], values, slots)
            recipe.append(raw)
        data = self._load()
        data[template] = recipe
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    def forget(self, command: str) -> None:
        data = self._load()
        if data.pop(parameterise(command)[0], None) is not None:
            self.path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
