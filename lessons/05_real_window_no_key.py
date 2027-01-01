"""Run the whole agent on a REAL window with a scripted model: no API key needed.

It only ever touches the practice window that it opens itself.
"""
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tern.config import ROOT, Settings
from tern.desktop import UiaDesktop
from tern.fake import ScriptedBrain
from tern.graph import Agent
from tern.schema import Action, Plan, Snapshot


class OnlyPractice(UiaDesktop):
    """If another window has focus, report nothing and do nothing."""

    def snapshot(self) -> Snapshot:
        screen = super().snapshot()
        return screen if screen.window == "Tern Practice" else Snapshot(window=screen.window)


class FindByName(ScriptedBrain):
    """A scripted 'model' that picks element numbers from the real screen text it is given."""

    def plan(self, request, history, screen, smart):
        self.plan_calls += 1
        number = {}
        for line in screen.splitlines()[1:]:
            head, rest = line.split("] ", 1)
            number[rest.split(" value=")[0]] = int(head[1:])
        try:
            box, save = number["Edit 'Note'"], number["Button 'Save note'"]
        except KeyError:
            return Plan(thought="practice window not in front", done=True, answer="Window not found."), 0.0
        text = "hello from tern"
        return Plan(thought="Type the note, then save it.", done=True, answer="Note typed and saved.", actions=[
            Action(kind="type", element_id=box, text=text, expect="value_contains", expect_value=text),
            Action(kind="click", element_id=save, expect="element_appears",
                   expect_value=f"Saved {len(text)} characters"),
        ]), 0.0


if __name__ == "__main__":
    window = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                               str(Path(__file__).with_name("practice_window.ps1"))])
    try:
        time.sleep(3)
        desktop = OnlyPractice()
        print(desktop.snapshot().render())
        settings = replace(Settings(), data_dir=ROOT / "data" / "practice")
        (settings.data_dir / "skills.json").unlink(missing_ok=True)
        brain = FindByName([])
        result = Agent(desktop, brain, settings).run("write a note and save it")
        print(f"outcome={result['outcome']} model_calls={brain.plan_calls} answer={result['answer']}")
    finally:
        window.terminate()
