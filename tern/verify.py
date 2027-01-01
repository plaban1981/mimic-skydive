"""Did the action really work? Answered by code, by comparing the screen before and after."""
from __future__ import annotations

from .schema import Snapshot, Step


def _holds(step: Step, screen: Snapshot) -> bool:
    needle = step.expect_value.lower()
    if step.expect == "window_contains":
        return needle in screen.window.lower()
    if step.expect == "value_contains":
        # Labels (a calculator display, a status bar) carry their content in the name, not in a value.
        return any(needle in (e.name if e.role == "Text" else e.value).lower() for e in screen.elements)
    # what you typed is inside a box, not in any element's name
    typed = step.kind == "type"
    present = any(needle in e.name.lower() or (typed and needle in e.value.lower()) for e in screen.elements)
    if step.expect == "element_disappears":
        return not present
    return present  # element_appears


def check(step: Step, before: Snapshot, after: Snapshot) -> str:
    """Returns 'verified', 'unproven' or 'mismatch'.

    'unproven' means we cannot claim success: there was no expectation, or it was already true before
    the action ran, so seeing it afterwards proves nothing.
    """
    if step.expect == "none" or not step.expect_value:
        return "unproven"
    if not _holds(step, after):
        return "mismatch"
    return "unproven" if _holds(step, before) else "verified"
