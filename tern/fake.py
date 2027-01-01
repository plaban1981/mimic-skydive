"""A pretend desktop and a pretend model, so you can run the whole agent with no key and no risk."""
from __future__ import annotations

from .schema import Action, Element, Judgement, Plan, Snapshot, Step


class FakeDesktop:
    """A tiny world: a Start screen, a Notepad window and a Mail window."""

    def __init__(self, window: str = "Desktop"):
        self.window, self.text, self.sent, self.performed = window, "", False, []

    def snapshot(self) -> Snapshot:
        elements = []
        if "Notepad" in self.window:
            elements = [Element(id=1, role="Document", name="Text editor", value=self.text)]
        elif "Mail" in self.window:
            status = "Message sent" if self.sent else "Draft"
            elements = [Element(id=1, role="Edit", name="Body", value=self.text),
                        Element(id=2, role="Button", name="Send"),
                        Element(id=3, role="Text", name=status)]
        return Snapshot(window=self.window, elements=elements)

    def focus(self, title: str) -> None:
        self.window = title

    def perform(self, step: Step, element: Element | None) -> None:
        self.performed.append(step.describe())
        if step.kind == "open_app" and step.text == "notepad":
            self.window = "Untitled - Notepad"
        elif step.kind == "type":
            self.text += step.text
        elif step.kind == "click" and element and element.name == "Send":
            self.sent = True


class ScriptedBrain:
    """Returns prepared plans in order and counts how often it was consulted."""

    def __init__(self, plans: list[Plan], judgement: str = "allow"):
        self.plans, self.judgement = list(plans), judgement
        self.plan_calls, self.judge_calls, self.screens, self.smart_flags = 0, 0, [], []

    def plan(self, request, history, screen, smart):
        self.plan_calls += 1
        self.screens.append(screen)
        self.smart_flags.append(smart)
        if not self.plans:
            return Plan(done=True, answer="Nothing left to do."), 0.0
        return self.plans.pop(0), 0.001

    def judge(self, prompt):
        self.judge_calls += 1
        return Judgement(decision=self.judgement, reason="scripted"), 0.0001


def notepad_plans(text: str) -> list[Plan]:
    return [
        Plan(thought="Open Notepad first.",
             actions=[Action(kind="open_app", text="notepad", expect="window_contains", expect_value="Notepad")]),
        Plan(thought="Type the note.", done=True, answer="I wrote your note in Notepad.",
             actions=[Action(kind="type", element_id=1, text=text, expect="value_contains", expect_value=text)]),
    ]
