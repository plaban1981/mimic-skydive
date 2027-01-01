"""Four short sounds, so you know what happened without looking: heard, done, check, failed."""
from __future__ import annotations

import numpy as np

RATE = 24000
# notes in order (Hz): rising means it went well, falling means it did not
NOTES = {"heard": (880,), "done": (660, 990), "check": (660, 660), "failed": (440, 294)}
_KINDS = {"done": "done", "answered": "done", "guided": "done", "done_unverified": "check",
          "unconfirmed": "check", "declined": "check", "stopped": "check", "asked": None}


def kind_for(outcome: str) -> str | None:
    """The signal for a task's outcome. A question has none: the spoken question is the signal."""
    return _KINDS.get(outcome, "failed")


def tone(kind: str) -> np.ndarray:
    parts = []
    for frequency in NOTES[kind]:
        t = np.arange(int(RATE * 0.09)) / RATE
        fade = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.015)  # soft edges, no clicks
        parts.append(0.2 * fade * np.sin(2 * np.pi * frequency * t))
    return np.concatenate(parts).astype("float32")


def _play(sound: np.ndarray) -> None:
    import sounddevice

    sounddevice.play(sound, RATE, blocking=True)


def play(kind: str | None, on: bool = True) -> None:
    if not on or kind is None:
        return
    try:
        _play(tone(kind))
    except Exception:
        pass  # no speaker is not a reason to stop
