"""Lesson 3 (needs a key): the whole idea in a few lines, on a pretend desktop so nothing can break."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tern.brain import Brain
from tern.config import Settings
from tern.fake import FakeDesktop
from tern.schema import Step

request = 'open notepad and write "hello"'
brain, desktop, history = Brain(Settings.load()), FakeDesktop(), []

for turn in range(5):                                      # 1. never loop forever
    screen = desktop.snapshot()                            # 2. look
    plan, usd = brain.plan(request, history, screen.render(), smart=False)  # 3. decide
    if plan is None:
        break
    for action in plan.actions[:1]:                        # 4. act (one at a time here)
        selector = screen.selector_for(action.element_id) if action.element_id else None
        step = Step(kind=action.kind, selector=selector, text=action.text)
        desktop.perform(step, screen.find(selector) if selector else None)
        history.append(step.describe())                    # 5. remember
        print(f"turn {turn}: {step.describe()}  (${usd:.6f})")
    if plan.done and len(plan.actions) <= 1:
        print(plan.answer)
        break

print("Notepad now contains:", repr(desktop.text))
