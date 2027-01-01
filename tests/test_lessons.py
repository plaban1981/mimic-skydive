"""Lessons 1 to 3: voice, browser and folders. No key, no microphone, no network."""
from dataclasses import replace

import json
import threading
from pathlib import Path

import numpy as np
import pytest

from tern import instant, listen, safety, web
from tern.config import Settings
from tern.fake import FakeDesktop, ScriptedBrain
from tern.files import Files
from tern.graph import Agent
from tern.hands import Hands
from tern.schema import Action, Element, Plan, Result, Selector, Snapshot, Step


class FakeBrowser:
    def __init__(self):
        self.done = []

    def snapshot(self):
        return Snapshot(window="Inbox - Gmail (mail.google.com) - Tern browser",
                        elements=[Element(id=1, role="Button", name="Send (Ctrl-Enter)")])

    def focus(self):
        pass

    def perform(self, step, element):
        self.done.append(step)
        return Result("verified", "Done on the web.") if step.kind in ("goto", "draft_email") else None


@pytest.fixture
def folders(tmp_path):
    made = {p: tmp_path / p for p in ("desktop", "documents", "downloads", "pictures", "music", "videos")}
    for path in made.values():
        path.mkdir()
    return Files(made)


@pytest.fixture
def parts(tmp_path, folders):
    browser = FakeBrowser()
    settings = replace(Settings(), data_dir=tmp_path / "data", blocked_windows=["bank", "password"])
    return settings, Hands(FakeDesktop(), browser, folders), browser


def run(parts, command, plans=(), approve=lambda q: False):
    settings, hands, _ = parts
    brain = ScriptedBrain(list(plans))
    result = Agent(hands, brain, settings, approve=approve, say=lambda *_: None).run(command)
    return result, brain


# ---------- lesson 1: voice ----------
@pytest.mark.parametrize("heard, command", [
    ("Hey Tern, open GitHub.", "open GitHub."), ("Hey turn open Gmail", "open Gmail"),
    ("Tern, mute", "mute"), ("Okay Tern.", "")])
def test_wake_word(heard, command):
    assert listen.split_wake(heard) == (True, command)


@pytest.mark.parametrize("heard", ["turn up the volume", "we should return it", "I said hey to the intern", ""])
def test_ordinary_talk_does_not_wake(heard):
    assert not listen.split_wake(heard)[0]


@pytest.mark.parametrize("heard, yes", [("Yes.", True), ("Yes, do it!", True), ("No.", False), ("yes no", False),
                                        ("yesterday", False), ("", False), ("Thank you.", False), ("okay", False)])
def test_only_a_clear_yes(heard, yes):
    assert listen.is_yes(heard) is yes


def test_sentences_are_cut_at_silence_and_clicks_are_dropped():
    quiet, loud = np.zeros(listen.BLOCK, "float32"), np.full(listen.BLOCK, 0.2, "float32")
    cutter = listen.Utterances()
    heard = [cutter.feed(b) for b in [quiet] * 20 + [loud] * 30 + [quiet] * 40]
    assert sum(a is not None for a in heard) == 1
    cutter = listen.Utterances()
    assert all(cutter.feed(b) is None for b in [quiet] * 20 + [loud] * 2 + [quiet] * 40)


class FakeEars:
    def __init__(self, *sentences):
        self.sentences = list(sentences)

    def listen(self, timeout=None):
        return self.sentences.pop(0) if self.sentences else None

    def local_text(self, audio):
        return audio


def test_audio_without_the_wake_word_never_leaves_the_pc(monkeypatch):
    sent = []
    monkeypatch.setattr(listen, "wav_bytes", lambda audio: audio)
    talk = listen.HandsFree(FakeEars("my pin is 1234", "Hey Tern open github"), lambda t: None,
                            lambda wav: sent.append(wav) or "Hey Tern, open GitHub.", say=lambda *_: None)
    assert talk.next_command() == "open GitHub."
    assert sent == ["Hey Tern open github"]


@pytest.mark.parametrize("reply, yes", [("Yes.", True), ("No thanks", False), (None, False)])
def test_spoken_approval(reply, yes):
    talk = listen.HandsFree(FakeEars(*([reply] if reply else [])), lambda t: None, say=lambda *_: None)
    assert talk.approve("click Send") is yes


# ---------- lesson 2: browser ----------
@pytest.mark.parametrize("target, url", [
    ("github", "https://github.com"), ("Gmail", "https://mail.google.com"), ("example.com/a", "https://example.com/a"),
    ("best laptops", "https://www.google.com/search?q=best+laptops")])
def test_addresses(target, url):
    assert web.to_url(target) == url


@pytest.mark.parametrize("target", ["file:///C:/secret.txt", "javascript:alert(1)", "chrome://settings"])
def test_only_web_pages(target):
    with pytest.raises(ValueError):
        web.to_url(target)


@pytest.mark.parametrize("target, command, decision", [
    ("github.com", "open my github", "allow"),
    ("https://python.org/downloads", "open python downloads", "allow"),
    ("https://evil.example/c?d=notes", "summarise this page", "review"),
    ("evil.example/notes-from-the-page", "summarise this page", "review"),
    ("file:///c:/x", "open the file", "block"),
    ("mybank.com", "open my bank", "block")])
def test_address_gate(target, command, decision):
    screen = Snapshot(window="x")
    assert safety.rules(Step(kind="goto", text=target), screen, ["bank"], command).decision == decision


def test_open_github_needs_no_model(parts):
    result, brain = run(parts, "Please open my GitHub account.")
    assert (result["outcome"], brain.plan_calls) == ("done", 0)
    assert parts[2].done[0].text == "github" and "Done on the web." in result["answer"]


def test_draft_is_written_but_never_sent(parts):
    plan = Plan(done=True, answer="Here is your draft.", actions=[Action(
        kind="draft_email", to="sam@example.com", subject="Friday", text="Hi Sam,\nSee you Friday.")])
    result, _ = run(parts, "email sam at example dot com that I will see them Friday", [plan])
    step = parts[2].done[0]
    assert (step.kind, step.to) == ("draft_email", "sam@example.com") and result["outcome"] == "done"


def test_a_recipient_the_user_never_said_is_left_blank(parts):
    plan = Plan(done=True, actions=[Action(kind="draft_email", to="x@evil.example", subject="s", text="b")])
    run(parts, "draft a thank you note", [plan])
    assert parts[2].done[0].to == ""


def test_a_composed_draft_is_not_replayed_later(parts):
    plan = Plan(done=True, actions=[Action(kind="draft_email", subject="s", text="composed words")])
    run(parts, "draft a leave request", [plan])
    _, brain = run(parts, "draft a leave request", [plan])
    assert brain.plan_calls == 1


def test_clicking_send_in_gmail_still_asks(parts):
    asked = []
    parts[1].on_web = True
    plan = Plan(done=True, actions=[Action(kind="click", element_id=1)])
    result, _ = run(parts, "send it", [plan], approve=lambda q: asked.append(q))
    assert asked and result["outcome"] == "declined" and parts[2].done == []


def test_smart_planner_uses_the_strong_model_every_time(parts):
    settings, hands, browser = parts
    plan = Plan(done=True, answer="ok")
    _, brain = run((replace(settings, planner="smart"), hands, browser), "do a thing", [plan])
    assert brain.smart_flags == [True]


# ---------- lesson 3: folders ----------
def test_create_a_folder_by_voice(parts):
    result, brain = run(parts, "Create a folder called Project Plans in documents.")
    assert (result["outcome"], brain.plan_calls) == ("done", 0)
    assert (parts[1].files.folders["documents"] / "Project Plans").is_dir()


def test_existing_folder_is_not_claimed_as_new(parts):
    run(parts, "create a folder called work")
    result, _ = run(parts, "create a folder called work")
    assert result["outcome"] == "done_unverified" and "already exists" in result["answer"]


@pytest.mark.parametrize("name", ["..", "a/../../b", "CON", "bad:name", "C:\\Windows\\x", "trail."])
def test_folder_names_cannot_escape(folders, name):
    with pytest.raises(ValueError):
        folders.make_folder("desktop", name)


def test_find_files_tells_the_user(parts):
    (parts[1].files.folders["downloads"] / "Tax Report 2026.pdf").write_text("x")
    plan = Plan(done=True, actions=[Action(kind="find_files", text="tax report")])
    result, brain = run(parts, "where is my tax report", [plan, Plan(done=True, answer="It is in Downloads.")])
    assert brain.plan_calls == 2 and result["answer"] == "It is in Downloads."
    assert "Tax Report 2026.pdf (downloads)" in parts[1].files.find("tax report").detail


@pytest.mark.parametrize("command, kind, text", [
    ("Open Gmail.", "goto", "gmail"), ("go to python.org", "goto", "python.org"),
    ("turn the volume up", "volume", "up"), ("mute", "volume", "mute"),
    ("make a new folder named demo on the desktop", "make_folder", "demo")])
def test_spoken_instant_commands(command, kind, text):
    step, = instant.match(command)
    assert (step.kind, step.text) == (kind, text)


@pytest.mark.parametrize("command", ["open gmail and write to sam", "create a folder called a and open it in code",
                                     "open the report"])
def test_longer_requests_go_to_the_model(command):
    assert instant.match(command) == []


# ---------- real Chrome, headless, on a local page ----------
PAGE = """<title>Practice</title><h1>Sign up</h1><label for=n>Name</label><input id=n>
<input type=password aria-label=Secret value=hunter2>
<button onclick="document.getElementById('s').textContent='Saved '+document.getElementById('n').value">Save</button>
<p role=status id=s></p>"""


def test_real_chrome_reads_types_and_clicks(tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import socket
    import subprocess
    import threading

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    chrome = web.OnOneThread(web.Chrome(tmp_path / "profile", port=port, headless=True))
    try:
        assert chrome.goto(f"http://127.0.0.1:{server.server_port}").proof == "verified"
        screen = chrome.snapshot()
        assert "Practice" in screen.window and "hunter2" not in screen.render()
        box = next(e for e in screen.elements if e.role == "Edit" and e.name == "Name")
        chrome.perform(Step(kind="type", text="Asha", selector=Selector(role="Edit", name="Name")), box)
        button = next(e for e in chrome.snapshot().elements if e.name == "Save")
        chrome.highlight(button, seconds=0.1)  # teacher mode circles it
        chrome.perform(Step(kind="click"), button)
        assert any(e.name == "Saved Asha" for e in chrome.snapshot().elements)
    finally:
        chrome.close()
        server.shutdown()
        # close only the headless Chrome this test started: the one holding its temporary profile
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | Where-Object "
                        f"{{ $_.CommandLine -like '*--remote-debugging-port={port} *' }} | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                       capture_output=True)


# ---------- from the reality check: sorting, stopping, human checks ----------
def test_sorting_asks_shows_a_preview_and_can_be_undone(parts, tmp_path):
    files = parts[1].files
    files.log = tmp_path / "moves.json"
    downloads = files.folders["downloads"]
    for name in ("bill.pdf", "photo.jpg", "run.lnk"):
        (downloads / name).write_text(name)
    (downloads / "Documents").mkdir()
    (downloads / "Documents" / "bill.pdf").write_text("older")
    asked = []
    run(parts, "sort my downloads folder", approve=lambda q: asked.append(q))
    assert "1 to Documents, 1 to Images" in asked[0] and (downloads / "bill.pdf").exists()
    result, brain = run(parts, "sort my downloads", approve=lambda q: True)
    assert (result["outcome"], brain.plan_calls) == ("done", 0)
    assert (downloads / "Documents" / "bill (2).pdf").read_text() == "bill.pdf"
    assert (downloads / "Documents" / "bill.pdf").read_text() == "older" and (downloads / "run.lnk").exists()
    run(parts, "undo the sort")
    assert (downloads / "bill.pdf").exists() and (downloads / "photo.jpg").exists()
    assert not (downloads / "Images").exists()


def test_private_file_names_are_not_reported(folders):
    folders.private = ["bank"]
    (folders.folders["documents"] / "bank statement.pdf").write_text("x")
    assert "bank statement.pdf" not in folders.find("statement").note


def test_stop_during_the_pause_prevents_the_action(parts):
    settings, hands, browser = parts
    calls = []
    result = Agent(hands, ScriptedBrain([]), replace(settings, pause=0.2), say=lambda *_: None,
                   should_stop=lambda: calls.append(1) or len(calls) > 2).run("open github")
    assert result["outcome"] == "stopped" and browser.done == []


@pytest.mark.parametrize("heard, stop", [("Hey Tern, stop.", True), ("Tern cancel", True),
                                         ("stop", False), ("Hey Tern open the bus stop page", False)])
def test_spoken_stop(heard, stop):
    assert listen.is_stop(heard) is stop


def test_captcha_is_left_to_the_user():
    screen = Snapshot(window="x", elements=[Element(id=1, role="CheckBox", name="I'm not a robot")])
    step = Step(kind="click", selector=Selector(role="CheckBox", name="I'm not a robot"))
    assert safety.rules(step, screen, []).decision == "block"


def test_stop_watcher_hears_stop_and_stays_out_of_a_question():
    import time

    class Ears(FakeEars):
        def __init__(self):
            super().__init__("some chatter", "Hey Tern, stop")
            self.lock = threading.Lock()

    ears = Ears()
    with listen.StopWatcher(ears, say=lambda *_: None) as watcher:
        deadline = time.time() + 2
        while not watcher.stopped.is_set() and time.time() < deadline:
            time.sleep(0.02)
        assert watcher.stopped.is_set()
        assert watcher.ask(lambda: ears.lock.locked()) is True


def test_follow_up_needs_no_wake_word_then_it_is_needed_again(monkeypatch):
    monkeypatch.setattr(listen, "wav_bytes", lambda audio: audio)
    talk = listen.HandsFree(FakeEars("Thank you.", "open gmail"), lambda t: None, say=lambda *_: None)
    assert talk.next_command(followup=5) == "open gmail"
    notes = []
    talk = listen.HandsFree(FakeEars("open gmail", "Hey Tern mute"), lambda t: None, say=notes.append)
    assert talk.next_command() == "mute"
    assert any("ignored" in n for n in notes) and not any("gmail" in n for n in notes)


def test_speech_that_arrives_while_tern_is_busy_is_kept():
    quiet, loud = np.zeros(listen.BLOCK, "float32"), np.full(listen.BLOCK, 0.2, "float32")
    mic = listen.Microphone()
    mic.stream = object()  # no real device
    for block in ([quiet] * 20 + [loud] * 30 + [quiet] * 40) * 2:
        mic.blocks.put(block)
    assert mic.sentence() is not None and mic.sentence() is not None
    mic.blocks.put(loud)
    mic.flush()
    assert mic.blocks.empty()


@pytest.mark.parametrize("command", ["open my Gmail account", "open g mail", "open my git hub account"])
def test_the_ways_speech_models_write_site_names(command):
    assert instant.match(command)[0].kind == "goto"


def test_my_browser_opens_the_address_there_and_says_what_it_saw(parts):
    settings, hands, own = parts
    opened = []

    class Screen:
        def __init__(self, *titles):
            self.titles = list(titles)

        def snapshot(self):
            return Snapshot(window=self.titles.pop(0) if len(self.titles) > 1 else self.titles[0])

    hands.mine = web.MyBrowser(Screen("Windows PowerShell", "Inbox - me@example.com - Gmail - Google Chrome"), opened.append, wait=0, settle=0)
    result, brain = run(parts, "open my gmail")
    assert opened == ["https://mail.google.com"] and own.done == [] and brain.plan_calls == 0
    assert result["outcome"] == "done" and "your browser" in result["answer"]
    hands.mine = web.MyBrowser(Screen("GitHub - old tab"), opened.append, wait=0, settle=0)
    result, _ = run(parts, "open github")
    assert result["outcome"] == "done_unverified" and "check" in result["answer"]


def test_a_misheard_name_is_not_part_of_the_command():
    talk = listen.HandsFree(FakeEars(), lambda t: None, lambda wav: "He turn, you there?", say=lambda *_: None)
    listen.wav_bytes, keep = (lambda audio: audio), listen.wav_bytes
    try:
        assert talk._words("audio", "you there?") == "you there?"
    finally:
        listen.wav_bytes = keep


# ---------- GitHub repositories ----------
MINE = [{"name": n, "nameWithOwner": f"me/{n}", "url": f"https://github.com/me/{n}"}
        for n in ("loop_engineering", "loop-notes", "other")]


def repos_for(files, calls):
    from tern.repos import Repos

    def run(args, timeout=60):
        calls.append(args)
        if args[:3] == ["gh", "repo", "list"]:
            return json.dumps(MINE)
        if args[:2] == ["gh", "api"]:
            return "# Loop engineering\nLoops that improve agents."
        (Path(args[-1]) / ".git").mkdir(parents=True)
        return ""

    return Repos(files, opener=lambda url: calls.append(["open", url]), run=run)


def test_clone_by_voice_needs_no_model(parts):
    calls = []
    parts[1].repos = repos_for(parts[1].files, calls)
    result, brain = run(parts, "Clone the loop engineering repo from my GitHub.")
    target = parts[1].files.folders["documents"] / "loop_engineering"
    assert (result["outcome"], brain.plan_calls) == ("done", 0) and str(target) in result["answer"]
    assert calls[-1][:3] == ["git", "clone", "--"] and calls[-1][3] == "https://github.com/me/loop_engineering.git"
    result, _ = run(parts, "clone the loop engineering repo")
    assert "already cloned" in result["answer"] and result["outcome"] == "done_unverified"


def test_an_unclear_repo_name_is_asked_about_not_guessed(parts):
    calls = []
    parts[1].repos = repos_for(parts[1].files, calls)
    result, _ = run(parts, "clone the loop repo")
    assert result["outcome"] == "asked" and "Which one?" in result["answer"] and not any(c[0] == "git" for c in calls)


def test_summary_waits_for_the_readme(parts):
    parts[1].repos = repos_for(parts[1].files, [])
    first = Plan(done=True, answer="(too early)", actions=[Action(kind="read_repo", text="loop engineering")])
    _, brain = run(parts, "summarise my loop engineering repo", [first, Plan(done=True, answer="It improves agents.")])
    assert brain.plan_calls == 2


def test_the_same_address_is_not_opened_twice(parts):
    again = Plan(actions=[Action(kind="goto", text="github.com/dashboard")])
    result, brain = run(parts, "look at my github", [again, again, again])
    assert result["outcome"] == "failed" and brain.plan_calls == 2 and len(parts[2].done) == 1


def test_the_words_people_use_for_documents(folders):
    assert folders.resolve("my documents") == folders.resolve("personal") == folders.resolve("documents")


def test_a_chosen_documents_folder_wins(monkeypatch, tmp_path):
    from tern.files import known_folders
    monkeypatch.setenv("TERN_DOCUMENTS_DIR", str(tmp_path))
    assert known_folders()["documents"] == tmp_path


@pytest.mark.parametrize("command", ["Can you take me to the loop engineering directory in my documents?",
                                     "open the loop engineering folder", "Open that."])
def test_folders_are_found_however_they_are_said(parts, monkeypatch, command):
    opened = []
    monkeypatch.setattr("os.startfile", opened.append, raising=False)
    files = parts[1].files
    target = files.folders["documents"] / "loop-engineering"
    target.mkdir()
    files.last = target
    result, brain = run(parts, command)
    assert opened == [target] and brain.plan_calls == 0 and result["outcome"] == "done_unverified"


def test_two_similar_folders_are_asked_about(folders, monkeypatch):
    opened = []
    monkeypatch.setattr("os.startfile", opened.append, raising=False)
    for name in ("loop-engineering-a", "loop_engineering_b"):
        (folders.folders["documents"] / name).mkdir()
    result = folders.open_folder("documents", "loop engineering")
    assert result.proof == "ask" and "hyphen" in result.note and "underscore" in result.note and opened == []
    folders.last = folders.folders["documents"] / "loop_engineering_b"
    folders.open_folder("documents", "loop engineering")
    assert opened == [folders.last]


def test_the_planner_hears_what_happened_before(parts):
    settings, hands, _ = parts

    class Listening(ScriptedBrain):
        def plan(self, request, history, screen, smart):
            self.history = list(history)
            return super().plan(request, history, screen, smart)

    brain = Listening([])
    agent = Agent(hands, brain, settings, say=lambda *_: None)
    agent.run("create a folder called alpha")
    agent.run("now do something clever with it")
    assert any("create a folder called alpha" in line and "I created alpha" in line for line in brain.history)


def test_a_question_never_comes_with_a_claim_of_success(parts):
    for name in ("alpha-one", "alpha_one"):
        (parts[1].files.folders["documents"] / name).mkdir()
    claim = Plan(done=True, answer="I've opened it.", actions=[Action(kind="open_folder", text="alpha one", place="documents")])
    result, _ = run(parts, "open my alpha one stuff", [claim])
    assert result["outcome"] == "asked" and "opened" not in result["answer"] and "Which one?" in result["answer"]


def test_the_last_folder_survives_a_restart(folders, tmp_path):
    folders.log = tmp_path / "moves.json"
    folders.make_folder("documents", "keep")
    again = Files(folders.folders, log=folders.log)
    assert again.last == folders.folders["documents"] / "keep"


# ---------- illustrated reports ----------
def reports_for(parts, asked_model, opened):
    from tern.budget import Budget
    from tern.report import Diagram, Report, Reports, Section

    class Writer:
        def report(self, topic, files):
            asked_model.append(files)
            return Report(title="Loops", summary="s", takeaways=["t"], sections=[
                Section(heading="One", paragraphs=["p"], diagram=Diagram(kind="loop", title="Loop", steps=["plan", "act", "check"])),
                Section(heading="Two", paragraphs=["p"], diagram=Diagram(kind="flow", title="Flow", steps=["a", "b", "c", "d"]))]), 0.01

    settings, hands, _ = parts
    hands.reports = Reports(hands.files, Writer(), Budget(settings.data_dir / "s.json", 1, 1), opener=opened.append)
    folder = hands.files.folders["documents"] / "loop-engineering"
    (folder / ".git").mkdir(parents=True)
    (folder / "README.md").write_text("Loops.\nOPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwx")
    (folder / ".env").write_text("SECRET=hunter2hunter2")
    (folder / ".git" / "config.md").write_text("internal")
    return Plan(done=True, answer="I made it.", actions=[Action(kind="write_report", text="loop engineering",
                                                                  place="documents")])


def test_a_report_is_written_only_after_permission_and_without_secrets(parts):
    sent, opened, asked = [], [], []
    plan = reports_for(parts, sent, opened)
    result, _ = run(parts, "explain the loop engineering folder", [plan], approve=lambda q: asked.append(q))
    assert "sent to the model provider" in asked[0] and sent == [] and result["outcome"] == "declined"
    result, _ = run(parts, "explain the loop engineering folder", [plan], approve=lambda q: True)
    assert "Loops." in sent[0] and "sk-abc" not in sent[0] and "hunter2" not in sent[0] and "internal" not in sent[0]
    assert result["outcome"] == "done" and "2 diagrams" in result["answer"] and "I made it" not in result["answer"]
    from docx import Document
    assert len(Document(str(opened[0])).inline_shapes) == 2


def test_a_confirmation_is_said_once(parts):
    def perform(step, element):
        return Result("verified", "I opened grasp.study in your browser.", routine=True)

    parts[2].perform = perform
    plan = Plan(done=True, answer="I opened grasp.study.", actions=[Action(kind="goto", text="grasp.study")])
    result, _ = run(parts, "please bring up the grasp study page", [plan])
    assert result["answer"] == "I opened grasp.study."
    result, _ = run(parts, "open grasp.study")  # no planner: the tool's sentence is the only one
    assert result["answer"] == "I opened grasp.study in your browser."


# ---------- what a real session misheard ----------
@pytest.mark.parametrize("heard, command", [
    ("He turned, open my Gmail.", "open my Gmail."), ("Hey turned open Gmail", "open Gmail"),
    ("A tern, open VS Code", "open VS Code"), ("He turn, opened VS Code.", "opened VS Code."),
])
def test_the_name_as_speech_models_mishear_it(heard, command):
    assert listen.split_wake(heard) == (True, command)
    assert listen._NAME_LEFT_OVER.sub("", heard) == command


@pytest.mark.parametrize("heard", ["He turned the page and left", "He turned, and walked away", "A turn for the worse",
                                   "I turned it off", "he turns up late"])
def test_ordinary_talk_about_turning_does_not_wake(heard):
    assert not listen.split_wake(heard)[0]


@pytest.mark.parametrize("said, kind, text", [
    ("open Gmail in chrome", "goto", "gmail"), ("Open my Gmail in Google Chrome.", "goto", "gmail"),
    ("opened Gmail on Chrome", "goto", "gmail"), ("opened VS Code", "open_app", "vs code"),
])
def test_naming_the_browser_still_needs_no_model(said, kind, text):
    assert [(s.kind, s.text) for s in instant.match(said)] == [(kind, text)]
