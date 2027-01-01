"""The Tern Orb, seen from Tern's side.

The window runs as its own small program (orb_window.py), so a fault in it cannot stop Tern. We send it
one JSON line per change and it sends back clicks. Every method is safe to call when there is no window.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time

from .config import ROOT


class Orb:
    def __init__(self, command: list[str] | None = None, env: dict | None = None):
        self.stopped = threading.Event()  # the stop button was clicked
        self.ready = threading.Event()
        self._answer: bool | None = None
        self._lock = threading.Lock()
        self._last_level = 0.0
        self.process = None
        try:
            self.process = subprocess.Popen(command or [sys.executable, "-m", "tern.orb_window"], cwd=ROOT, env=env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                            encoding="utf-8")
        except OSError:
            return
        threading.Thread(target=self._read, daemon=True, name="tern-orb").start()

    def _read(self) -> None:
        for line in self.process.stdout:
            try:
                event = json.loads(line).get("event")
            except (ValueError, AttributeError):
                continue
            if event == "ready":
                self.ready.set()
            elif event == "stop":
                self.stopped.set()
            elif event in ("yes", "no"):
                self._answer = event == "yes"

    def _send(self, message: dict) -> None:
        if self.process is None or self.process.poll() is not None:
            return
        with self._lock:
            try:
                self.process.stdin.write(json.dumps(message) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass

    def show(self, state: str, caption: str = "") -> None:
        """state: waiting, listening, working, asking or speaking."""
        if state == "asking":
            self._answer = None
        self._send({"state": state, "caption": caption})

    def level(self, value: float) -> None:
        now = time.time()
        if now - self._last_level >= 0.06:
            self._last_level = now
            self._send({"level": round(float(value), 3)})

    def click_through(self, on: bool) -> None:
        """While Tern itself clicks, its click must reach the app underneath, not the orb."""
        self._send({"ghost": on})

    def take_answer(self) -> bool | None:
        answer, self._answer = self._answer, None
        return answer

    def close(self) -> None:
        if self.process is None:
            return
        try:
            self.process.stdin.close()
            self.process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
