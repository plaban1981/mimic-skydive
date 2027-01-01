"""The whole agent, driven by a pretend desktop and a scripted model. No key, no network."""
from dataclasses import replace

import pytest

from tern.config import Settings
from tern.fake import FakeDesktop, ScriptedBrain, notepad_plans
from tern.graph import Agent
from tern.schema import Action, Plan


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path, blocked_windows=["bank"])


def run(settings, desktop, brain, command, approve=lambda q: False):
    agent = Agent(desktop, brain, settings, approve=approve, say=lambda *_: None)
    return agent, agent.run(command)


def test_verified_run_is_done_and_learned(settings):
    desktop, brain = FakeDesktop(), ScriptedBrain(notepad_plans("hello"))
    agent, result = run(settings, desktop, brain, 'open notepad and write "hello"')
    assert result["outcome"] == "done"
    assert desktop.text == "hello"
    assert len(agent.skills.find('open notepad and write "bye"')) == 2


def test_replay_uses_no_model_and_new_parameter(settings):
    run(settings, FakeDesktop(), ScriptedBrain(notepad_plans("hello")), 'open notepad and write "hello"')
    desktop, brain = FakeDesktop(), ScriptedBrain([])
    _, result = run(settings, desktop, brain, 'open notepad and write "second"')
    assert (result["outcome"], brain.plan_calls, desktop.text) == ("done", 0, "second")


def test_broken_skill_heals_through_the_model(settings):
    run(settings, FakeDesktop(), ScriptedBrain(notepad_plans("hello")), 'open notepad and write "hello"')

    class Renamed(FakeDesktop):  # the "app update": the editor element has a new role
        def snapshot(self):
            screen = super().snapshot()
            for element in screen.elements:
                element.role = "Edit"
            return screen

    brain = ScriptedBrain([Plan(done=True, actions=[Action(
        kind="type", element_id=1, text="x", expect="value_contains", expect_value="x")])])
    desktop = Renamed()
    _, result = run(settings, desktop, brain, 'open notepad and write "x"')
    assert brain.plan_calls == 1 and brain.smart_flags == [True]
    assert desktop.text == "x" and result["outcome"] == "done"


def test_false_expectation_is_never_reported_as_done(settings):
    lie = Plan(done=True, answer="Sent!", actions=[Action(
        kind="wait", text="0", expect="element_appears", expect_value="Message sent")])
    brain = ScriptedBrain([lie])
    _, result = run(settings, FakeDesktop("Mail"), brain, "send the mail")
    assert brain.plan_calls == 2  # the mismatch forced a second, smarter look
    assert brain.smart_flags == [False, True]
    assert result["outcome"] == "unconfirmed" and "please check" in result["answer"]


SEND = Plan(done=True, answer="Sent.", actions=[Action(
    kind="click", element_id=2, expect="element_appears", expect_value="Message sent")])


@pytest.mark.parametrize("says, outcome, sent", [(True, "done", True), (False, "declined", False)])
def test_send_always_asks_the_human(settings, says, outcome, sent):
    desktop, asked = FakeDesktop("Mail"), []
    _, result = run(settings, desktop, ScriptedBrain([SEND]), "send it",
                    approve=lambda q: asked.append(q) or says)
    assert len(asked) == 1 and "Send" in asked[0]
    assert (result["outcome"], desktop.sent) == (outcome, sent)


def test_blocked_window_is_neither_sent_to_the_model_nor_touched(settings):
    desktop = FakeDesktop("My Bank - Mail")
    desktop.text = "balance 5000"
    brain = ScriptedBrain([Plan(actions=[Action(kind="click", element_id=2)])])
    _, result = run(settings, desktop, brain, "look at this")
    assert "5000" not in brain.screens[0]
    assert desktop.performed == []


def test_judge_deny_blocks(settings):
    brain = ScriptedBrain([Plan(actions=[Action(kind="keys", text="enter")])], judgement="deny")
    desktop = FakeDesktop("Some form")
    _, result = run(settings, desktop, brain, "read this page")
    assert (result["outcome"], brain.judge_calls, desktop.performed) == ("blocked", 1, [])


def test_broken_judge_fails_closed(settings):
    class Broken(ScriptedBrain):
        def judge(self, prompt):
            raise TimeoutError

    desktop, asked = FakeDesktop("Some form"), []
    brain = Broken([Plan(actions=[Action(kind="keys", text="enter")])])
    _, result = run(settings, desktop, brain, "fill it", approve=lambda q: asked.append(q))
    assert asked and result["outcome"] == "declined" and desktop.performed == []


def test_budget_stops_before_any_call(settings):
    brain = ScriptedBrain(notepad_plans("a"))
    _, result = run(replace(settings, max_usd_per_run=0.0), FakeDesktop(), brain, "open the editor")
    assert (result["outcome"], brain.plan_calls) == ("budget", 0)


def test_endless_failure_hits_the_step_limit(settings):
    bad = Plan(actions=[Action(kind="wait", text="0", expect="window_contains", expect_value="never")])
    brain = ScriptedBrain([bad] * 50)
    _, result = run(replace(settings, max_steps=3), FakeDesktop(), brain, "loop")
    assert (result["outcome"], brain.plan_calls) == ("step_limit", 3)


def test_approval_returns_to_the_window_the_user_was_asked_about(settings):
    desktop = FakeDesktop("Mail")

    def approve(question):
        desktop.window = "Windows PowerShell"  # typing "yes" happens in the terminal
        return True

    _, result = run(settings, desktop, ScriptedBrain([SEND]), "send it", approve=approve)
    assert desktop.sent and result["outcome"] == "done"


def test_nothing_is_clicked_if_another_window_takes_focus(settings):
    class Stolen(FakeDesktop):
        looks = 0

        def snapshot(self):
            self.looks += 1
            if self.looks == 2:  # between the gate and the click
                self.window = "Other Mail"
            return super().snapshot()

    desktop = Stolen("Mail")
    run(settings, desktop, ScriptedBrain([SEND]), "send it", approve=lambda q: True)
    assert desktop.performed == [] and not desktop.sent


def test_needless_focus_click_is_dropped_so_the_run_can_be_learned(settings):
    plan = Plan(done=True, actions=[
        Action(kind="click", element_id=1),
        Action(kind="type", element_id=1, text="hi", expect="value_contains", expect_value="hi")])
    desktop = FakeDesktop("Untitled - Notepad")
    agent, result = run(settings, desktop, ScriptedBrain([plan]), 'write "hi"')
    assert result["outcome"] == "done" and len(desktop.performed) == 1
    assert agent.skills.find('write "yo"')


def test_instant_command_needs_no_model_and_is_not_saved(settings):
    brain = ScriptedBrain([])
    agent, result = run(settings, FakeDesktop(), brain, "open notepad")
    assert (result["outcome"], brain.plan_calls) == ("done", 0)
    assert agent.skills.find("open notepad") == []


def test_longer_commands_are_not_instant(settings):
    brain = ScriptedBrain([])
    run(settings, FakeDesktop(), brain, "open notepad and tidy it")
    assert brain.plan_calls == 1


def test_guide_mode_points_at_one_step_and_stops(settings):
    desktop, asked = FakeDesktop("Mail"), []
    desktop.teach = True
    desktop.perform = lambda step, element: desktop.performed.append(step.describe())  # highlight only
    brain = ScriptedBrain([SEND])
    _, result = run(settings, desktop, brain, "send it", approve=lambda q: asked.append(q))
    assert (result["outcome"], brain.plan_calls, len(desktop.performed)) == ("guided", 1, 1)
    assert not asked and not desktop.sent


def test_text_composed_by_the_model_is_not_learned(settings):
    plan = Plan(done=True, actions=[Action(
        kind="type", element_id=1, text="roses are red", expect="value_contains", expect_value="roses")])
    agent, result = run(settings, FakeDesktop("Untitled - Notepad"), ScriptedBrain([plan]), "write a poem")
    assert result["outcome"] == "done" and agent.skills.find("write a poem") == []


def test_repeated_failure_stops_early(settings):
    bad = Plan(actions=[Action(kind="wait", text="0", expect="window_contains", expect_value="never")])
    brain = ScriptedBrain([bad] * 50)
    _, result = run(settings, FakeDesktop(), brain, "loop")
    assert (result["outcome"], brain.plan_calls) == ("failed", 3)
