"""Every task ends with a clear confirmation, a folder choice is remembered, and you can hear what happened."""
import os

import numpy as np
import pytest

from tern import chime, listen
from tern.files import Files
from tern.schema import Step, done_words


@pytest.mark.parametrize("step, words", [
    (Step(kind="open_app", text="notepad"), "Notepad is open."),
    (Step(kind="open_app", text="vs code"), "VS Code is open."),
    (Step(kind="type", text="hello"), "I typed it."),
    (Step(kind="keys", text="ctrl+s"), "I pressed ctrl+s."),
    (Step(kind="volume", text="up"), "I turned the volume up."),
    (Step(kind="volume", text="mute"), "I pressed mute."),
])
def test_an_action_has_words_to_confirm_it(step, words):
    assert done_words(step.model_dump()) == words


@pytest.mark.parametrize("outcome, kind", [
    ("done", "done"), ("answered", "done"), ("done_unverified", "check"), ("unconfirmed", "check"),
    ("asked", None), ("declined", "check"), ("budget", "failed"), ("step_limit", "failed"), ("failed", "failed"),
])
def test_each_result_has_its_own_signal(outcome, kind):
    assert chime.kind_for(outcome) == kind


@pytest.mark.parametrize("kind", ["heard", "done", "check", "failed"])
def test_chimes_are_short_and_gentle(kind):
    sound = chime.tone(kind)
    assert 0.05 < len(sound) / chime.RATE < 0.5 and 0 < np.abs(sound).max() <= 0.3


def test_sounds_can_be_turned_off(monkeypatch):
    played = []
    monkeypatch.setattr(chime, "_play", played.append)
    chime.play("done", on=False)
    chime.play(None)
    assert not played
    chime.play("done")
    assert len(played) == 1


class _Ears:
    def __init__(self, *heard):
        self.heard = list(heard)

    def listen(self, timeout=0):
        return np.zeros(10, dtype="float32")

    def local_text(self, audio):
        return self.heard.pop(0)


def test_a_chime_says_the_wake_phrase_was_heard():
    rang = []
    talk = listen.HandsFree(_Ears("talking about lunch", "Hey Computer, open Gmail"), speak=lambda t: None,
                            say=lambda t: None)
    talk.chime = rang.append
    assert talk.next_command() == "open Gmail" and rang == ["heard"]


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr("os.startfile", lambda path: None, raising=False)
    documents = tmp_path / "documents"
    for name in ("loop-engineering", "loop_engineering"):
        (documents / name).mkdir(parents=True)
    return Files({"documents": documents}, log=tmp_path / "data" / "moves.json")


def test_your_folder_choice_is_remembered(folders):
    assert folders.open_folder("documents", "loop engineering").proof == "ask"
    folders.open_folder("documents", "loop-engineering")  # the answer to the question
    folders.open_folder("documents", "loop_engineering")  # later, the other one by name
    later = Files(folders.folders, log=folders.log)        # after a restart
    later.last = folders.folders["documents"]
    assert later.open_folder("documents", "loop engineering").proof != "ask"
    assert later.last.name == "loop_engineering"           # the last one you named wins


def test_a_choice_for_a_folder_that_is_gone_is_asked_again(folders):
    folders.open_folder("documents", "loop engineering")
    folders.open_folder("documents", "loop-engineering")
    documents = folders.folders["documents"]
    (documents / "loop-engineering").rmdir()
    (documents / "loop.engineering").mkdir()
    folders.last = documents
    assert folders.open_folder("documents", "loop engineering").proof == "ask"


@pytest.fixture
def keyboard(monkeypatch):
    from tern import desktop

    log, clip = [], ["what you had copied"]
    monkeypatch.setattr(desktop.auto, "GetClipboardText", lambda: clip[0])
    monkeypatch.setattr(desktop.auto, "SetClipboardText", lambda text: clip.__setitem__(0, text) or True)
    monkeypatch.setattr(desktop.auto, "SendKeys",
                        lambda keys, **kw: log.append((keys, clip[0] if keys == "{Ctrl}v" else "")))
    return desktop, log, clip


def test_text_is_pasted_in_one_piece_and_your_clipboard_comes_back(keyboard):
    desktop, log, clip = keyboard
    desktop.UiaDesktop().perform(Step(kind="type", text="Synopsis\n\nPhotosynthesis"), None)
    assert log == [("{Ctrl}v", "Synopsis\r\n\r\nPhotosynthesis")]
    assert clip[0] == "what you had copied"


def test_if_the_clipboard_is_busy_it_types_instead(keyboard, monkeypatch):
    desktop, log, _ = keyboard
    monkeypatch.setattr(desktop.auto, "SetClipboardText", lambda text: False)
    desktop.UiaDesktop().perform(Step(kind="type", text="hello"), None)
    assert log == [("hello", "")]


def test_typed_text_is_looked_for_inside_the_document():
    from tern import verify
    from tern.schema import Element, Snapshot

    empty = Snapshot(window="Notepad", elements=[Element(id=1, role="Document", name="Text editor", value="")])
    full = Snapshot(window="Notepad", elements=[Element(id=1, role="Document", name="Text editor",
                                                        value="Photosynthesis is the process by which")])
    step = Step(kind="type", text="x", expect="element_appears", expect_value="Photosynthesis is the process")
    assert verify.check(step, empty, full) == "verified"
    assert verify.check(step, empty, empty) == "mismatch"
