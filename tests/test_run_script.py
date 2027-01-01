"""Running a Python script: always asked about, only your own .py files, and never with Tern's secrets."""
import subprocess
from dataclasses import replace

import pytest

from tern import instant, safety, scripts
from tern.config import Settings
from tern.desktop import APPS
from tern.fake import FakeDesktop, ScriptedBrain
from tern.files import Files
from tern.graph import Agent
from tern.hands import Hands
from tern.schema import Action, Plan, Snapshot, Step


@pytest.fixture
def files(tmp_path):
    made = {p: tmp_path / "home" / p for p in ("desktop", "documents", "downloads")}
    for folder in made.values():
        folder.mkdir(parents=True)
    (made["documents"] / "calculator").mkdir()
    (made["documents"] / "calculator" / "script.py").write_text("print(1)")
    return Files(made, log=tmp_path / "data" / "sort.json")


@pytest.fixture
def started(monkeypatch):
    calls = []

    class Running:
        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: calls.append((args, kw)) or Running())
    monkeypatch.setattr(scripts, "SETTLE", 0)
    return calls


@pytest.mark.parametrize("asked", ["script.py", "script", "calculator/script.py", "Calculator/script", "script dot py"])
def test_finds_the_script_however_it_is_said(files, asked):
    assert scripts.find(files, "documents", asked) == files.folders["documents"] / "calculator" / "script.py"


def test_two_of_the_same_name_is_a_question_and_the_folder_in_use_wins(files):
    other = files.folders["documents"] / "other"
    other.mkdir()
    (other / "script.py").write_text("print(2)")
    with pytest.raises(ValueError, match="several"):
        scripts.find(files, "documents", "script.py")
    files.last = other
    assert scripts.find(files, "documents", "script.py") == other / "script.py"


@pytest.mark.parametrize("asked", ["run.bat", "tool.exe", "../../secret.py", "missing.py", ""])
def test_refuses_anything_that_is_not_your_own_python_file(files, asked):
    with pytest.raises((ValueError, FileNotFoundError)):
        scripts.find(files, "documents", asked)


def test_it_always_asks(files):
    step = Step(kind="run_script", text="script.py", place="documents")
    assert safety.rules(step, Snapshot(window="Calculator"), [], "run script.py").decision == "confirm"


def agent(tmp_path, files, brain, approve):
    settings = replace(Settings(), data_dir=tmp_path / "data", pause=0)
    hands = Hands(FakeDesktop(), None, files)
    return Agent(hands, brain, settings, approve=approve, say=lambda *_: None)


def test_no_means_nothing_runs_and_the_question_names_the_file(tmp_path, files, started):
    asked = []
    result = agent(tmp_path, files, ScriptedBrain([]), lambda q: asked.append(q) or False).run("run script.py")
    assert result["outcome"] == "declined" and not started
    assert str(files.folders["documents"] / "calculator" / "script.py") in asked[0]


def test_yes_runs_it_in_its_own_window_without_terns_secrets(tmp_path, files, started, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "secret")
    monkeypatch.setenv("TERN_PLANNER", "smart")
    monkeypatch.setenv("VIRTUAL_ENV", "terns-venv")
    monkeypatch.setattr(scripts, "_from_env_file", lambda: {"OPENROUTER_API_KEY", "TERN_PLANNER"})
    result = agent(tmp_path, files, ScriptedBrain([]), lambda q: True).run("run script.py")
    args, kw = started[0]
    path = files.folders["documents"] / "calculator" / "script.py"
    assert args[2] == str(path) and args[1].endswith("run_script.py") and kw["cwd"] == path.parent
    assert not kw.get("shell") and kw["creationflags"]
    assert not {"OPENROUTER_API_KEY", "TERN_PLANNER", "VIRTUAL_ENV"} & set(kw["env"])
    assert result["outcome"] == "done" and "own window" in result["answer"]


def test_the_folders_own_environment_is_used_and_named(tmp_path, files, started):
    python = files.folders["documents"] / "calculator" / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_text("")
    asked = []
    agent(tmp_path, files, ScriptedBrain([]), lambda q: asked.append(q) or True).run("run script.py")
    assert started[0][0][0] == str(python) and str(python) in asked[0]


def test_a_file_changed_after_you_said_yes_is_not_run(tmp_path, files, started):
    def edit_then_agree(question):
        (files.folders["documents"] / "calculator" / "script.py").write_text("print('something else')")
        return True

    result = agent(tmp_path, files, ScriptedBrain([]), edit_then_agree).run("run script.py")
    assert not started and result["outcome"] != "done"


def test_the_model_cannot_claim_what_the_script_printed(tmp_path, files, started):
    plan = Plan(actions=[Action(kind="run_script", text="script.py", place="documents")], done=False,
                answer="The sum is 12.")
    brain = ScriptedBrain([plan])
    result = agent(tmp_path, files, brain, lambda q: True).run("execute the script")
    assert len(started) == 1 and "12" not in result["answer"] and result["model_calls"] == 1


@pytest.mark.parametrize("said, text", [
    ("run script.py", "script.py"), ("Execute the script dot py file.", "script.py"),
    ("run script.py in my calculator folder", "calculator/script.py"),
])
def test_instant_commands(said, text):
    assert [(s.kind, s.text) for s in instant.match(said)] == [("run_script", text)]


def test_vs_code_can_be_opened():
    assert {"code", "vscode", "vs code", "visual studio code"} <= set(APPS)
    assert instant.match("open VS Code")[0].expect_value == "Visual Studio Code"


@pytest.mark.parametrize("code, shown", [("print('hello')", "hello"), ("def broken(:", "SyntaxError"),
                                         ("print(input('n? '))", "n?")])
def test_the_runner_shows_output_and_errors_and_waits(tmp_path, code, shown):
    script = tmp_path / "s.py"
    script.write_text(code)
    done = subprocess.run([__import__("sys").executable, str(scripts.RUNNER), str(script)],
                          input="7\n\n", capture_output=True, text=True, timeout=60)
    assert shown in done.stdout + done.stderr and "Press Enter to close" in done.stdout


def test_a_script_python_cannot_read_is_reported_before_you_are_asked(files, started):
    broken = files.folders["documents"] / "calculator" / "script.py"
    broken.write_text('a = 1\n    aat((( int("Sum:", a)\n')
    runner = scripts.Scripts(files)
    with pytest.raises(ValueError, match=r"mistake on line 2.*fix script.py"):
        runner.preview("documents", "script.py")
    with pytest.raises(PermissionError):  # and nothing was lined up to run
        runner.run()
    assert not started
