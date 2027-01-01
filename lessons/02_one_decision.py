"""Lesson 2 (needs a key): one model call turns a request plus a screen into a typed Plan."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tern.brain import Brain
from tern.config import Settings

SCREEN = """Window: 'Tern Practice'
[1] Edit 'Note'
[2] Button 'Save note'
[3] Text 'Not saved'"""

brain = Brain(Settings.load())
plan, usd = brain.plan('write "buy milk" and save it', [], SCREEN, smart=False)
print(plan.model_dump_json(indent=2) if plan else "The model did not follow the schema.")
print(f"cost: ${usd:.6f}")
