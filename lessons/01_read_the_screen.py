"""Lesson 1 (no key): what does an app look like to an agent? Text, not pixels."""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tern.desktop import UiaDesktop

window = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                           str(Path(__file__).with_name("practice_window.ps1"))])
try:
    time.sleep(3)
    screen = UiaDesktop().snapshot()
    text = screen.render()
    print(text)
    print(f"\n{len(screen.elements)} elements, about {len(text) // 4} tokens")
finally:
    window.terminate()
