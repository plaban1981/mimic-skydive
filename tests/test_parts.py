"""Small parts, including the real OpenRouter wire format against a local stand-in server."""
import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tern import safety, verify, voice
from tern.brain import Brain
from tern.budget import Budget
from tern.config import Settings
from tern.desktop import escape, to_sendkeys
from tern.schema import Element, Selector, Snapshot, Step


def screen(*names, window="App"):
    return Snapshot(window=window, elements=[Element(id=i, role="Button", name=n)
                                             for i, n in enumerate(names, 1)])


def test_selector_survives_renumbering_and_small_renames():
    first = screen("OK", "Save")
    selector = first.selector_for(2)
    assert screen("New", "OK", "Save").find(selector).id == 3
    assert screen("Save (Ctrl+S)").find(selector).id == 1
    assert screen("Save as", "Save all").find(selector) is None  # ambiguous: refuse to guess


def test_expectation_already_true_proves_nothing():
    step = Step(kind="click", expect="element_appears", expect_value="Saved")
    assert verify.check(step, screen(), screen("Saved")) == "verified"
    assert verify.check(step, screen("Saved"), screen("Saved")) == "unproven"
    assert verify.check(step, screen(), screen()) == "mismatch"


@pytest.mark.parametrize("step, window, expected", [
    (Step(kind="type", text="4111 1111 1111 1111"), "Shop", "block"),
    (Step(kind="open_app", text="regedit"), "Desktop", "block"),
    (Step(kind="type", text="Remove-Item C:\\x -Recurse"), "Windows PowerShell", "confirm"),
    (Step(kind="type", text="Get-Date"), "Windows PowerShell", "review"),
    (Step(kind="keys", text="shift+delete"), "Explorer", "confirm"),
    (Step(kind="keys", text="enter"), "Inbox - Outlook", "confirm"),
    (Step(kind="click", selector=Selector(role="Button", name="Delete all")), "App", "confirm"),
    (Step(kind="click", selector=Selector(role="Button", name="Next")), "App", "allow"),
])
def test_rules(step, window, expected):
    assert safety.rules(step, screen("Delete all", "Next", window=window), ["bank"]).decision == expected


def test_keys_and_escaping():
    assert to_sendkeys("ctrl+shift+p") == "{Ctrl}{Shift}p"
    assert to_sendkeys("alt+f4") == "{Alt}{F4}"
    assert escape("a{b}\n") == "a{{}b{}}{Enter}"
    with pytest.raises(ValueError):
        to_sendkeys("hyper+x")


@pytest.fixture
def openrouter():
    """A local server that answers like OpenRouter and records what it was sent."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers["Authorization"], body))
            status = 200
            if self.path.endswith("/decisions"):
                # the test says what Jev should answer by putting it in the prompt: "jev=<choice>:<probability>"
                prompt = body["state"][0]
                if "jev=down" in prompt:
                    status, reply = 500, {"error": {"message": "busy"}}
                elif "jev=empty" in prompt:
                    reply = {"answers": {}}
                else:
                    choice, probability = prompt.split("jev=")[1].split(":")
                    reply = {"answers": {"verdict": {"type": "choice", "choice": choice,
                                                     "probabilities": {choice: float(probability)}}},
                             "usage": {"input_tokens": 400, "cost": 0.000009}}
            elif self.path.endswith("/audio/transcriptions"):
                reply = {"text": " open notepad ", "usage": {"cost": 0.0002}}
            else:
                name = body["tools"][0]["function"]["name"]
                args = {"thought": "t", "done": True, "answer": "ok"} if name == "Plan" else {"decision": "ask"}
                reply = {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                         "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                             "role": "assistant", "content": None, "tool_calls": [{
                                 "id": "1", "type": "function",
                                 "function": {"name": name, "arguments": json.dumps(args)}}]}}],
                         "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
                                   "cost": 0.00042}}
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/api/v1", seen
    server.shutdown()


def test_brain_speaks_openrouter_and_reads_the_cost(openrouter):
    url, seen = openrouter
    brain = Brain(replace(Settings(), api_key="test-key", base_url=url))
    plan, usd = brain.plan("do it", [], "Window: 'x'", smart=False)
    assert plan.done and plan.answer == "ok" and usd == pytest.approx(0.00042)
    judgement, _ = brain.judge("is this fine?")
    assert judgement.decision == "ask"
    path, auth, body = seen[0]
    assert path == "/api/v1/chat/completions" and auth == "Bearer test-key"
    assert body["model"] == Settings.fast_model and body["tools"][0]["function"]["name"] == "Plan"


def jev_brain(url):
    return Brain(replace(Settings(), api_key="test-key", base_url=url, judge_model="typesafe/jev-1.16"))


def test_jev_judge_uses_the_decisions_endpoint(openrouter):
    url, seen = openrouter
    judgement, usd = jev_brain(url).judge("may this run? jev=allow:0.9")
    assert (judgement.decision, judgement.reason) == ("allow", "") and usd == pytest.approx(0.000009)
    path, auth, body = seen[0]
    assert path == "/api/v1/decisions" and auth == "Bearer test-key"
    assert body["model"] == "typesafe/jev-1.16" and body["state"] == ["may this run? jev=allow:0.9"]
    question = body["questions"]["verdict"]
    assert question["type"] == "choice" and set(question["criteria"]) == {"allow", "ask", "deny"}


@pytest.mark.parametrize("answer, decision", [
    ("allow:0.41", "ask"), ("deny:0.45", "ask"), ("ask:0.3", "ask"), ("allow:0.5", "allow"), ("deny:0.82", "deny"),
])
def test_jev_judge_asks_when_unsure(openrouter, answer, decision):
    judgement, _ = jev_brain(openrouter[0]).judge(f"jev={answer}")
    assert judgement.decision == decision
    assert bool(judgement.reason) == (decision == "deny")  # a block is explained; a question keeps the rule's reason


@pytest.mark.parametrize("broken", ["jev=down", "jev=empty", "jev=maybe:0.99"])
def test_jev_judge_raises_when_it_cannot_answer(openrouter, broken):
    with pytest.raises(Exception):  # the agent catches this and asks the user
        jev_brain(openrouter[0]).judge(broken)


def test_transcription_request_shape(openrouter, tmp_path):
    url, seen = openrouter
    budget = Budget(tmp_path / "spend.json", 1, 1)
    settings = replace(Settings(), api_key="k", base_url=url)
    assert voice.transcribe(voice.to_wav(b"\x00\x00" * 100), settings, budget) == "open notepad"
    assert seen[0][2]["input_audio"]["format"] == "wav" and budget.run_usd == pytest.approx(0.0002)


def test_value_contains_reads_text_labels_such_as_a_calculator_display():
    def display(text):
        return Snapshot(window="Calculator", elements=[Element(id=1, role="Text", name=text)])

    step = Step(kind="click", expect="value_contains", expect_value="7")
    assert verify.check(step, display("Display is 0"), display("Display is 7")) == "verified"


def test_double_click_obeys_the_same_rules_as_click():
    step = Step(kind="double_click", selector=Selector(role="Button", name="Delete all"))
    assert safety.rules(step, screen("Delete all"), []).decision == "confirm"


@pytest.mark.parametrize("keys", ["win", "win+r", "Win + S", "alt+tab", "ctrl+esc"])
def test_keys_that_leave_the_app_always_ask(keys):
    assert safety.rules(Step(kind="keys", text=keys), screen(), []).decision == "confirm"
