"""Repairing your script: shows the change, asks, keeps a copy, and only then writes and runs."""
import subprocess
import sys

import pytest

from tern import instant, repair, safety, scripts
from tern.budget import Budget
from tern.files import Files
from tern.schema import Snapshot, Step

BROKEN = 'a = 2\n    aat((( int("Sum:", a)\n'
FIXED = 'a = 2\nprint("Sum:", a)\n'


@pytest.fixture
def files(tmp_path):
    made = {p: tmp_path / "home" / p for p in ("desktop", "documents", "downloads")}
    for folder in made.values():
        folder.mkdir(parents=True)
    (made["documents"] / "s.py").write_text(BROKEN)
    return Files(made, log=tmp_path / "data" / "moves.json")


@pytest.fixture
def started(monkeypatch):
    calls = []

    class Running:
        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: calls.append(args) or Running())
    monkeypatch.setattr(scripts, "SETTLE", 0)
    return calls


class Model:
    def __init__(self, code=FIXED):
        self.code, self.sent = code, []

    def fix_script(self, name, source, error):
        self.sent.append((name, source, error))
        return repair.Fix(explanation="Line 2 was garbled.", code=self.code), 0.01


def make(files, tmp_path, model):
    shown = []
    budget = Budget(tmp_path / "data" / "spend.json", 1.0, 3.0)
    return repair.Repairs(files, scripts.Scripts(files), model, budget, [], say=shown.append), shown


def test_it_shows_the_change_and_writes_nothing_until_you_say_yes(files, started, tmp_path):
    model = Model()
    tool, shown = make(files, tmp_path, model)
    question = tool.preview("documents", "s.py")
    assert "Line 2 was garbled" in question and "run it" in question
    assert '+print("Sum:", a)' in "\n".join(shown)
    assert "mistake" not in model.sent[0][2] or "line 2" in model.sent[0][2]
    assert (files.folders["documents"] / "s.py").read_text() == BROKEN and not started


def test_yes_keeps_a_copy_writes_the_fix_and_runs_it(files, started, tmp_path):
    tool, _ = make(files, tmp_path, Model())
    tool.preview("documents", "s.py")
    result = tool.apply()
    folder = files.folders["documents"]
    assert (folder / "s.py").read_text() == FIXED
    assert (folder / "s.py.before-fix").read_text() == BROKEN
    assert result.proof == "verified" and len(started) == 1
    with pytest.raises(PermissionError):  # one yes, one change
        tool.apply()


def test_a_file_changed_after_the_question_is_left_alone(files, started, tmp_path):
    tool, _ = make(files, tmp_path, Model())
    tool.preview("documents", "s.py")
    (files.folders["documents"] / "s.py").write_text("print('mine')")
    with pytest.raises(PermissionError):
        tool.apply()
    assert (files.folders["documents"] / "s.py").read_text() == "print('mine')" and not started


@pytest.mark.parametrize("source, code, why", [
    ('api_key = "abcd1234abcd1234abcd"\n  x\n', FIXED, "key or password"),
    ("print(1)\n", FIXED, "no error"),
    (BROKEN, BROKEN, "could not"),
    (BROKEN, "def (:\n", "could not"),
])
def test_what_it_will_not_do(files, tmp_path, source, code, why):
    (files.folders["documents"] / "s.py").write_text(source)
    model = Model(code)
    tool, _ = make(files, tmp_path, model)
    with pytest.raises(ValueError, match=why):
        tool.preview("documents", "s.py")
    if why == "key or password":
        assert not model.sent  # it never left the PC


def test_new_powers_in_the_fix_are_called_out(files, tmp_path):
    tool, _ = make(files, tmp_path, Model("import subprocess\n" + FIXED))
    assert "adds import subprocess" in tool.preview("documents", "s.py")


def test_an_error_from_the_last_run_is_what_gets_fixed(files, tmp_path):
    script = files.folders["documents"] / "s.py"
    script.write_text("print(1/0)\n")
    report = scripts.error_file(files, script)
    report.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(scripts.RUNNER), str(script), str(report)], input="\n", text=True,
                   capture_output=True, timeout=30)
    assert "ZeroDivisionError" in report.read_text()
    model = Model()
    make(files, tmp_path, model)[0].preview("documents", "s.py")
    assert "ZeroDivisionError" in model.sent[0][2]
    script.write_text("print(2)\n")  # edited since: that error is old news
    assert scripts.last_error(files, script) == ""


@pytest.mark.parametrize("said, name, place", [
    ("fix script.py in my calculator folder", "calculator/script.py", "documents"),
    ("repair the script dot py", "script.py", "documents"),
])
def test_asking_for_a_fix_needs_no_planner(said, name, place):
    step = instant.match(said)[0]
    assert (step.kind, step.text, step.place) == ("fix_script", name, place)


def test_a_fix_always_asks():
    step = Step(kind="fix_script", text="s.py", place="documents")
    assert safety.rules(step, Snapshot(window="x"), [], "fix s.py").decision == "confirm"
