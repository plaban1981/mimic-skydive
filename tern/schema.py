"""The data shapes the whole agent speaks: what is on screen, and what to do about it.

Two ideas carry the design:

* A **selector** (role + name + nth) identifies an element by what it IS. Element numbers like [7]
  change on every look, so we translate them into selectors the moment the model picks them.
* Every action carries an **expectation**: what must be true on screen afterwards. Code checks it,
  so "done" is a measurement and not the model's opinion.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


class Element(BaseModel):
    id: int
    role: str
    name: str = ""
    value: str = ""
    password: bool = False


class Selector(BaseModel):
    role: str
    name: str = ""
    nth: int = 0  # which one, when several share role and name


class Snapshot(BaseModel):
    window: str
    elements: list[Element] = Field(default_factory=list)

    def render(self) -> str:
        """The compact text the model sees instead of a screenshot."""
        lines = [f"Window: {self.window!r}"]
        for e in self.elements:
            value = f" value={e.value[:80]!r}" if e.value and not e.password else ""
            lines.append(f"[{e.id}] {e.role} {e.name[:70]!r}{value}")
        return "\n".join(lines)

    def selector_for(self, element_id: int) -> Selector | None:
        for index, e in enumerate(self.elements):
            if e.id == element_id:
                nth = sum(1 for x in self.elements[:index] if (x.role, x.name) == (e.role, e.name))
                return Selector(role=e.role, name=e.name, nth=nth)
        return None

    def find(self, selector: Selector) -> Element | None:
        same = [e for e in self.elements if (e.role, e.name) == (selector.role, selector.name)]
        if len(same) > selector.nth:
            return same[selector.nth]
        # Self-healing: the name changed a little ("Save" -> "Save (Ctrl+S)"). Accept a unique match only.
        near = [e for e in self.elements
                if e.role == selector.role and selector.name and e.name
                and (selector.name.lower() in e.name.lower() or e.name.lower() in selector.name.lower())]
        return near[0] if len(near) == 1 else None


ActionKind = Literal["open_app", "click", "double_click", "type", "keys", "wait",
                     "goto", "draft_email", "make_folder", "open_folder", "find_files", "volume",
                     "sort_folder", "undo_sort", "open_repo", "read_repo", "clone_repo", "write_report",
                     "run_script", "fix_script"]
ExpectKind = Literal["element_appears", "element_disappears", "value_contains", "window_contains", "none"]


class Action(BaseModel):
    """One thing to do. Flat on purpose: every model on OpenRouter can fill a flat schema."""
    kind: ActionKind
    element_id: int | None = Field(None, description="Number from the current screen, for click, double_click and type")
    text: str = Field("", description="Text to type, keys, app name, seconds, web address, email body, "
                                       "folder name, search words, or up/down/mute")
    expect: ExpectKind = Field("none", description="What proves this action worked")
    expect_value: str = Field("", description="The text that the expectation looks for")
    to: str = Field("", description="draft_email only: recipient address")
    subject: str = Field("", description="draft_email only: subject line")
    place: str = Field("", description="folders only: desktop, documents, downloads, pictures, music or videos")


class Plan(BaseModel):
    """What the model returns on each turn."""
    thought: str = Field("", description="One short sentence")
    actions: list[Action] = Field(default_factory=list, description="Up to 5 actions, in order")
    done: bool = Field(False, description="True when the task is complete after these actions")
    answer: str = Field("", description="What to tell the user, when done")


class Step(BaseModel):
    """An action after its element number has been turned into a durable selector."""
    kind: ActionKind
    selector: Selector | None = None
    text: str = ""
    expect: ExpectKind = "none"
    expect_value: str = ""
    to: str = ""
    subject: str = ""
    place: str = ""

    def describe(self) -> str:
        where = f" on {self.selector.role} {self.selector.name!r}" if self.selector else ""
        what = f" {self.text!r}" if self.text else ""
        extra = "".join(f" {label} {value!r}" for label, value in
                        (("to", self.to), ("subject", self.subject), ("in", self.place)) if value)
        return f"{self.kind}{what}{extra}{where}"


@dataclass
class Result:
    """What a tool measured about its own effect. Used instead of comparing screens."""
    proof: str  # verified | unproven | ask (a question for the user: nothing was done)
    note: str = ""  # told to the user
    detail: str = ""  # shown to the planner only, e.g. a README to summarise
    routine: bool = False  # only says "that was done": not repeated if the planner has already said it


class Judgement(BaseModel):
    decision: Literal["allow", "ask", "deny"]
    reason: str = ""


def done_words(step: dict) -> str:
    """One short sentence for a finished action that said nothing itself."""
    kind, text = step.get("kind", ""), str(step.get("text", "")).strip()
    names = {"vs code": "VS Code", "vscode": "VS Code", "code": "VS Code", "calc": "Calculator"}
    if kind == "open_app":
        return f"{names.get(text.lower(), text.title())} is open."
    if kind == "volume":
        return "I pressed mute." if text.lower() == "mute" else f"I turned the volume {text.lower()}."
    if kind == "keys":
        return f"I pressed {text}."
    return {"type": "I typed it.", "click": "I clicked it.", "double_click": "I opened it."}.get(kind, "Done.")
