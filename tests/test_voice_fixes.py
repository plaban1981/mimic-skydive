"""Changes made from a real session: a second wake phrase, a misheard app name, English written in Hindi letters."""
from dataclasses import replace

import pytest

from tern import brain, instant, listen
from tern.config import Settings


@pytest.mark.parametrize("heard, command", [
    ("Hey Computer, open Gmail.", "open Gmail."), ("hey computer open VS Code", "open VS Code"),
    ("Okay, computer. Scroll down", "Scroll down"), ("Hey Tern, open Gmail", "open Gmail"),
])
def test_hey_computer_wakes_tern_too(heard, command):
    assert listen.split_wake(heard) == (True, command)


@pytest.mark.parametrize("heard", ["My computer is slow today", "Computer says no", "I bought a computer",
                                   "Hit on the idea yesterday", "Here turn left"])
def test_ordinary_talk_still_does_not_wake(heard):
    assert not listen.split_wake(heard)[0]


def test_hey_computer_can_stop_a_task():
    assert listen.is_stop("Hey computer, stop.")


@pytest.mark.parametrize("cloud, command", [
    ("Here turn open Gmail", "open Gmail"), ("Hit on sort my downloads folder.", "sort my downloads folder."),
    ("Hit turn, run script.py in my calculator folder.", "run script.py in my calculator folder."),
    ("He turned, sought my downloads folder.", "sought my downloads folder."),
    ("Hit on the idea and write it down", "Hit on the idea and write it down"),
])
def test_a_misheard_name_is_taken_off_the_front(cloud, command):
    assert listen._NAME_LEFT_OVER.sub("", cloud) == command


@pytest.mark.parametrize("said", ["open his code", "Opened his code.", "open his code in VS Code" ])
def test_his_code_means_vs_code(said):
    expected = [] if said.endswith("in VS Code") else [("open_app", "vs code")]
    assert [(s.kind, s.text.lower()) for s in instant.match(said)] == expected


@pytest.mark.parametrize("english", ["हे टर्न, ओपन जीमेल.", "हिट ऑन ओपन जीमेल.", "ओपन वीएस कोड"])
def test_english_written_in_hindi_letters_is_english(english):
    assert not brain.is_hindi(english)


@pytest.mark.parametrize("hindi", ["जीमेल खोलो", "मेरा GitHub ओपन करो", "डाउनलोड फ़ोल्डर को सॉर्ट करें",
                                   "आज मौसम कैसा है"])
def test_real_hindi_is_still_hindi(hindi):
    assert brain.is_hindi(hindi)


@pytest.mark.parametrize("request_text, wanted", [("हे टर्न, ओपन जीमेल.", "English"), ("जीमेल खोलो", "language of the request")])
def test_the_planner_is_told_which_language_to_answer_in(request_text, wanted, monkeypatch):
    model = brain.Brain(replace(Settings(), api_key="test-key"))
    sent = []
    monkeypatch.setattr(model, "_ask", lambda name, schema, messages, long=False: sent.append(messages) or (None, 0.0))
    model.plan(request_text, [], "Window: 'x'", smart=False)
    rule = sent[0][0].content.splitlines()[-1]
    assert wanted in rule


def test_tern_limits_the_maths_library_and_leaves_your_scripts_alone():
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k not in ("OPENBLAS_NUM_THREADS", "TERN_SET_OPENBLAS")}
    code = ("import os, tern; from tern import scripts; print(os.environ['OPENBLAS_NUM_THREADS'], "
            "'OPENBLAS_NUM_THREADS' in scripts._clean_environment())")
    ask = lambda extra: subprocess.run([sys.executable, "-c", code], env={**env, **extra}, capture_output=True,
                                       text=True, cwd=os.path.dirname(os.path.dirname(__file__))).stdout.split()
    assert ask({}) == ["1", "False"]                               # Tern's own limit stays with Tern
    assert ask({"OPENBLAS_NUM_THREADS": "4"}) == ["4", "True"]     # yours is kept, and passed on


class _Box:
    ControlTypeName, IsOffscreen, NativeWindowHandle, Name = "ButtonControl", False, 7, "Send"

    def GetPattern(self, _):
        return None


@pytest.mark.parametrize("failures, found", [(1, 1), (99, 1)])
def test_a_page_that_changes_while_it_is_read_does_not_crash_tern(failures, found, monkeypatch):
    from tern import desktop

    walks = []

    def walk(window, maxDepth):
        walks.append(1)
        yield _Box(), 1
        if len(walks) <= failures:
            raise OSError(-2147220991, "An event was unable to invoke any of the subscribers")

    monkeypatch.setattr(desktop.auto, "WalkControl", walk)
    monkeypatch.setattr(desktop.time, "sleep", lambda _: None)
    eyes = desktop.UiaDesktop()
    monkeypatch.setattr(eyes, "_window", lambda: _Box())
    screen = eyes.snapshot()
    assert len(screen.elements) == found and len(walks) == 2  # read again once, then use what there is


@pytest.mark.parametrize("heard, command", [
    ("Hey Tan, open Gmail.", "open Gmail."), ("Hey Tom, can you run script.py?", "can you run script.py?"), ("Hey Thorne, run script.py.", "run script.py."),
    ("Hey turns, sort my downloads folder.", "sort my downloads folder."),
    ("Hey, Tons. Sort my downloads folder.", "Sort my downloads folder."), ("I turn open Gmail.", "open Gmail."),
    ("Head turn, open Gmail.", "open Gmail."), ("Hey Computer, open Gmail", "open Gmail"),
    ("Tern, open Gmail", "open Gmail"),
    ("Turn up the volume", "Turn up the volume"), ("I turned the page", "I turned the page"),
    ("Ten files are missing", "Ten files are missing"), ("open Gmail", "open Gmail"),
])
def test_a_misheard_name_is_removed_in_either_mode(heard, command):
    assert listen.strip_name(heard) == command


def test_push_to_talk_uses_the_cleaned_command():
    import inspect

    from tern import __main__

    assert "listen.strip_name(voice.transcribe(" in inspect.getsource(__main__.main)


@pytest.mark.parametrize("said", ["Exit.", "quit", "Goodbye!", "stop listening", "go to sleep"])
def test_these_words_quit(said):
    assert listen.is_quit(said)


def test_push_to_talk_quits_on_a_spoken_exit():
    import inspect

    from tern import __main__

    assert "if listen.is_quit(heard):" in inspect.getsource(__main__.main)
