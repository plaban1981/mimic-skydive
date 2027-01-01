"""The orb sits in the bottom-right corner and its caption opens upward, away from your window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from tern import orb_window


def test_the_orb_stays_in_the_bottom_right_as_captions_come_and_go():
    app = QApplication.instance() or QApplication([])
    screen = QApplication.primaryScreen().availableGeometry()
    window = orb_window.Window()
    corner = (window.x() + window.width(), window.y() + window.height())
    assert screen.right() - corner[0] < 20 and screen.bottom() - corner[1] < 20
    window.handle({"state": "asking", "caption": "sort_folder in 'downloads': this moves your files"})
    assert (window.x() + window.width(), window.y() + window.height()) == corner
    assert window.buttons["yes"].bottom() < window.card_height()  # the buttons are on the card, above the orb
    for state in ("done", "check", "failed"):
        window.handle({"state": state, "caption": "Notepad is open."})
        assert window.state == state
    window.handle({"state": "waiting"})
    assert window.caption == "Notepad is open."  # left up long enough to read
