"""The orb, drawn off screen, and what it is allowed to show."""
import os
import sys
import time

import numpy as np
import pytest

from tern import listen
from tern.orb import Orb

OFFSCREEN = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}


def test_the_window_draws_every_state_and_reports_clicks(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from tern.orb_window import ORB_AREA, Window
    app = QApplication.instance() or QApplication([])
    clicks = []
    window = Window(clicks.append)
    for state in ("waiting", "listening", "working", "asking", "speaking"):
        window.handle({"state": state, "caption": "" if state == "waiting" else "open github \u0928\u092e\u0938\u094d\u0924\u0947"})
        window.handle({"level": 0.6})
        window.tick()
        assert not window.grab().isNull()
    window.handle({"state": "asking", "caption": "Send this email?"})
    assert window.height() > ORB_AREA and set(window.buttons) == {"yes", "no"}
    centre = window.buttons["no"].center()
    window.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, centre, centre, Qt.LeftButton, Qt.LeftButton,
                                       Qt.NoModifier))
    assert clicks == ["no"]
    window.handle({"state": "working", "caption": "x"})
    assert set(window.buttons) == {"stop"}
    window.handle({"state": "speaking", "caption": "Done."})
    window.handle({"state": "waiting", "caption": ""})
    assert window.caption == "Done." and window.linger.isActive()  # the reply stays up long enough to read


def test_the_program_starts_takes_messages_and_ends():
    orb = Orb(env=OFFSCREEN)
    assert orb.ready.wait(30)
    orb.show("listening", "open github")
    orb.level(0.5)
    orb.close()
    assert orb.process.poll() == 0


def test_no_window_is_not_a_fault():
    orb = Orb(command=["this-program-does-not-exist"])
    orb.show("asking", "x")
    orb.level(1)
    assert orb.take_answer() is None
    orb.close()


def test_clicks_come_back():
    script = """print('{"event": "yes"}'); print('{"event": "stop"}', flush=True)"""
    orb = Orb(command=[sys.executable, "-c", script])
    assert orb.stopped.wait(10) and orb.take_answer() is True and orb.take_answer() is None


class Words(listen.Ears):
    def __init__(self, text):
        self.text, self._sentence, self._busy, self.heard = text, 0, False, []
        self.on_words = self.heard.append

    def local_text(self, audio):
        return self.text


@pytest.mark.parametrize("text, show, expected", [
    ("we will meet the bank tomorrow", "wake", []),      # not meant for Tern: never on screen
    ("Hey Tern, open GitHub", "wake", ["open GitHub"]),
    ("open GitHub", "all", ["open GitHub"]),
])
def test_words_appear_only_when_meant_for_tern(text, show, expected):
    ears = Words(text)
    ears._so_far(np.zeros(100), 0, show)
    assert ears.heard == expected


def test_stale_words_are_dropped():
    ears = Words("open GitHub")
    ears._sentence = 2
    ears._so_far(np.zeros(100), 1, "all")
    assert ears.heard == []


class Silent:
    def listen(self, timeout=None):
        time.sleep(min(timeout or 0, 0.05))

    def local_text(self, audio):
        return ""


@pytest.mark.parametrize("click", [True, False])
def test_a_button_answers_the_question(click):
    class Clicked:
        def show(self, *a):
            pass

        def take_answer(self):
            return click

    talk = listen.HandsFree(Silent(), speak=lambda text: None, say=lambda text: None)
    talk.orb = Clicked()
    assert talk.approve("Send it?") is click


def test_replies_follow_the_language_of_the_request():
    from tern.brain import is_hindi, language_rule
    assert is_hindi("मेरा GitHub खोलो") and not is_hindi("open my GitHub account")
    assert "Hindi (Devanagari) only when" in language_rule("auto") and "in English," in language_rule("English")
