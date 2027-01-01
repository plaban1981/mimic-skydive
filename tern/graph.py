"""The agent itself, as a LangGraph state machine.

    recall -> observe -+-> plan ----+-> gate -+-> approve -> act -> verify -> observe ...
      (skill)          |            |         +-------------> act
                       +------------+         +-------------> finish (blocked)
                  queue not empty -> gate     plan says done and nothing left -> finish

One model call can produce several steps. They run one after another, each gated and verified,
with NO model call in between. The model is consulted again only when the queue is empty or
reality disagrees with what it expected. That is where the speed comes from.
"""
from __future__ import annotations

import time
import uuid
from typing import Callable, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import instant, safety, verify
from .budget import Budget
from .config import Settings
from .schema import Snapshot, Step, done_words
from .skills import SkillStore

TOOLS = ("goto", "draft_email", "make_folder", "open_folder", "find_files", "volume", "open_app", "wait",
         "sort_folder", "undo_sort", "open_repo", "read_repo", "clone_repo", "write_report", "run_script", "fix_script")


class State(TypedDict, total=False):
    command: str
    history: list[str]     # short notes the planner reads
    queue: list[dict]      # Steps still to run
    done_steps: list[dict] # Steps that ran, for the skill compiler
    screen: dict           # latest Snapshot
    before: dict           # Snapshot just before the running step
    wants_done: bool
    answer: str
    outcome: str           # set when the run is over
    model_calls: int
    turns: int
    failures: int
    unproven: int
    unresolved: str        # a failed step that nothing since has made good
    from_skill: bool
    question: str          # why the human is being asked
    refocus: bool          # asking the human moved focus to the terminal
    proof: str             # set when a tool measured its own effect
    note: str
    detail: str
    routine: bool
    notes: list[str]       # things the user should hear


class Agent:
    def __init__(self, desktop, brain, settings: Settings,
                 approve: Callable[[str], bool] = lambda question: False,
                 say: Callable[[str], None] = print,
                 should_stop: Callable[[], bool] = lambda: False):
        self.desktop, self.brain, self.settings = desktop, brain, settings
        self.approve_fn, self.say, self.should_stop = approve, say, should_stop
        self.last_keys: list[Step] = []
        self.recent: list[str] = []  # the last few requests, so that "open that" can be understood
        self.skills = SkillStore(settings.data_dir / "skills.json")
        self.budget = Budget(settings.data_dir / "spend.json",
                             settings.max_usd_per_run, settings.max_usd_per_day)
        self.graph = self._build()

    @property
    def guiding(self) -> bool:
        return getattr(self.desktop, "teach", False)

    # ------------------------------------------------------------------ nodes
    def recall(self, s: State) -> State:
        steps = self.skills.find(s["command"])
        from_skill = bool(steps)
        if from_skill:
            self.say(f"skill: replaying {len(steps)} verified step(s), no planning call")
        else:
            steps = self.last_keys if instant.again(s["command"]) else instant.match(s["command"])
            if steps:
                self.say("instant command, no planning call")
            # only key presses can be repeated by saying "again": repeating a click or a draft could do harm
            self.last_keys = steps if steps and all(x.kind == "keys" and x.text != "ctrl+w" for x in steps) else []
        return {"queue": [x.model_dump() for x in steps], "from_skill": from_skill,
                "wants_done": bool(steps), "history": list(self.recent), "done_steps": [],
                "model_calls": 0, "turns": 0, "failures": 0, "unproven": 0, "unresolved": "",
                "proof": "", "detail": "", "notes": []}

    def observe(self, s: State) -> State:
        return {"screen": self.desktop.snapshot().model_dump()}

    def plan(self, s: State) -> State:
        over = self.budget.over()
        if over:
            return {"outcome": "budget", "answer": f"I stopped because {over}."}
        if s["turns"] >= self.settings.max_steps:
            return {"outcome": "step_limit", "answer": "I stopped: too many planning turns."}
        if s["failures"] >= self.settings.max_failures:  # flailing: stop before it tries something odd
            return {"outcome": "failed", "answer": f"I gave up after {s['failures']} failed attempts."}
        screen = Snapshot.model_validate(s["screen"])
        blocked = any(w in screen.window.lower() for w in self.settings.blocked_windows)
        # A blocked window is never even SENT to the model.
        shown = f"Window: {screen.window!r}\n(contents hidden: blocked window)" if blocked else screen.render()
        smart = s["failures"] > 0 or self.settings.planner == "smart"
        try:
            plan, usd = self.brain.plan(s["command"], s["history"], shown, smart)
        except Exception as error:  # network or provider trouble: report it, do not crash
            return {"outcome": "error", "answer": f"The model call failed: {type(error).__name__}: {error}"}
        self.budget.add(usd)
        counted = {"model_calls": s["model_calls"] + 1, "turns": s["turns"] + 1}
        if plan is None:
            return {**counted, "failures": s["failures"] + 1,
                    "history": s["history"] + ["Your last reply did not match the schema."]}
        self.say(f"plan ({'smart' if smart else 'fast'}): {plan.thought}")
        steps = []
        for a in plan.actions[:5]:
            selector = screen.selector_for(a.element_id) if a.element_id is not None else None
            if a.element_id is not None and selector is None:
                break  # it referred to an element that is not there: drop this and everything after
            to = a.to if safety.said(a.to, s["command"]) else ""  # never let a model choose a recipient
            steps.append(Step(kind=a.kind, selector=selector, text=a.text, expect=a.expect,
                              expect_value=a.expect_value, to=to, subject=a.subject, place=a.place))
        # "click the box, then type in it": typing focuses the box anyway, and the click can prove nothing.
        steps = [x for i, x in enumerate(steps) if not (
            x.kind == "click" and x.expect == "none" and x.selector and x.selector.role in ("Edit", "Document")
            and i + 1 < len(steps) and steps[i + 1].kind == "type" and steps[i + 1].selector == x.selector)]
        # Going round in circles costs money and achieves nothing: an address already opened is not opened again.
        opened = {x["text"] for x in s["done_steps"] if x["kind"] == "goto"}
        fresh = [x for x in steps if not (x.kind == "goto" and x.text in opened)]
        if steps and not fresh and not plan.done:
            return {**counted, "outcome": "failed", "answer": "I was going round in circles, so I stopped."}
        steps = fresh
        return {**counted, "queue": [x.model_dump() for x in steps],
                "wants_done": plan.done, "answer": plan.answer}

    def gate(self, s: State) -> State:
        if self.should_stop():
            return {"outcome": "stopped", "answer": "Stopped."}
        step = Step.model_validate(s["queue"][0])
        screen = Snapshot.model_validate(s["screen"])
        verdict = safety.rules(step, screen, self.settings.blocked_windows, s["command"])
        if verdict.decision == "review":
            verdict = self._second_opinion(s["command"], step, screen, verdict)
        if verdict.decision == "block":
            self.say(f"blocked: {step.describe()} ({verdict.reason})")
            return {"outcome": "blocked", "answer": f"I did not do that: {verdict.reason}."}
        self.say(f"next: {step.describe()}")
        # In guide mode nothing is performed, so there is nothing to approve.
        ask = verdict.decision == "confirm" and not self.guiding
        question = f"{step.describe()}: {verdict.reason}" if ask else ""
        if ask and hasattr(self.desktop, "preview"):
            try:
                detail = self.desktop.preview(step)
            except Exception as error:  # e.g. no such folder
                return {"outcome": "failed", "answer": f"I could not do that: {error}."}
            question += f" ({detail})" if detail else ""
        if not ask and self._wait_for_stop():
            return {"outcome": "stopped", "answer": "Stopped."}
        return {"question": question, "refocus": bool(question)}

    def _wait_for_stop(self) -> bool:
        """A short gap after each decision, so that "stop" can arrive before the action, not after it."""
        deadline = time.time() + self.settings.pause
        while time.time() < deadline:
            if self.should_stop():
                return True
            time.sleep(0.05)
        return self.should_stop()

    def _second_opinion(self, command: str, step: Step, screen: Snapshot, first: safety.Verdict):
        """Fails closed: if the judge cannot answer, the human is asked."""
        if self.budget.over():
            return safety.Verdict("confirm", first.reason)
        try:
            judgement, usd = self.brain.judge(safety.judge_prompt(command, step, screen.window))
            self.budget.add(usd)
        except Exception:
            judgement = None
        if judgement is None:
            return safety.Verdict("confirm", f"{first.reason} (safety check unavailable)")
        decision = {"allow": "allow", "ask": "confirm", "deny": "block"}[judgement.decision]
        return safety.Verdict(decision, judgement.reason or first.reason)

    def approve(self, s: State) -> State:
        # interrupt() pauses the whole graph. On resume this node runs again from its first line,
        # so nothing with side effects may come before it.
        if not interrupt(s["question"]):
            return {"outcome": "declined", "answer": "You said no, so I did not do it."}
        return {"question": ""}

    def act(self, s: State) -> State:
        step = Step.model_validate(s["queue"][0])
        approved_for = Snapshot.model_validate(s["screen"]).window
        if s.get("refocus"):
            self.desktop.focus(approved_for)  # go back to the window the user was asked about
        before = self.desktop.snapshot()  # fresh: the screen may have moved while the user decided
        element = before.find(step.selector) if step.selector else None
        if step.kind in TOOLS:  # these do not depend on what is on screen now
            element = None
        elif step.selector and element is None:
            return self._failed(s, step, "the element is no longer there")
        if step.kind in ("click", "double_click", "type", "keys") and before.window != approved_for:
            return self._failed(s, step, f"focus moved to {before.window!r}, so nothing was done")
        self.say(f"act: {step.describe()}")
        try:
            result = self.desktop.perform(step, element)
        except Exception as error:
            return self._failed(s, step, f"{type(error).__name__}: {error}")
        if self.guiding:  # point at the next step and stop: the user does it
            return {"outcome": "guided", "queue": [], "before": {},
                    "answer": f"Next step: {step.describe()}. Do it yourself, then ask me again."}
        return {"before": before.model_dump(),
                "proof": result.proof if result else "", "note": result.note if result else "", "detail": result.detail if result else "",
                "routine": bool(result and result.routine)}

    def verify_step(self, s: State) -> State:
        step = Step.model_validate(s["queue"][0])
        before = Snapshot.model_validate(s["before"])
        if s.get("proof"):  # the tool already measured it
            return self._passed(s, step, s["proof"], self.desktop.snapshot(), s.get("note", ""))
        result, after = "mismatch", before
        deadline = time.time() + 3.0  # give the app time to react, but stop as soon as it has
        while True:
            after = self.desktop.snapshot()
            result = verify.check(step, before, after)
            if result != "mismatch" or time.time() > deadline:
                break
            time.sleep(0.2)
        if result == "mismatch":
            return {**self._failed(s, step, f"expected {step.expect} {step.expect_value!r}"),
                    "screen": after.model_dump()}
        return self._passed(s, step, result, after, "")

    def _passed(self, s: State, step: Step, result: str, after: Snapshot, note: str) -> State:
        self.say(f"  {result}" + (f": {note}" if note else ""))
        if result == "ask":  # nothing was done: say the question, never the planner's earlier "I did it"
            self.say(f"  {note}")
            return {"detail": "", "proof": "", "queue": [], "wants_done": True, "outcome": "asked",
                    "answer": note, "notes": [], "screen": after.model_dump()}
        # The planner's own sentence already says it was done. Anything more than that is still passed on.
        extra, note_for_user = {}, "" if s.get("routine") and s.get("answer") else note
        if step.kind in ("read_repo", "find_files") and s.get("detail"):
            extra["wants_done"] = False  # the planner has to see what came back before it can answer
            note_for_user = "" if step.kind == "find_files" else note
        if step.kind in ("write_report", "run_script", "fix_script"):
            extra.update(wants_done=True, answer="")  # only the tool knows what was actually written or started
        if step.kind == "draft_email":
            extra["wants_done"] = True  # one draft is the job; never write it again because it was hard to read back
        detail = s.get("detail", "")
        if s["unresolved"].startswith(step.kind):  # the same thing was tried again and it went through
            extra["unresolved"] = ""
        return {"detail": "", "proof": "", "notes": s["notes"] + ([note_for_user] if note_for_user else []), "queue": s["queue"][1:], "done_steps": s["done_steps"] + [step.model_dump()],
                "history": s["history"] + [f"{step.describe()} -> {result} {note}".rstrip()] + ([detail] if detail else []),
                "unproven": s["unproven"] + (result == "unproven" and step.kind != "wait"),
                "screen": after.model_dump(),
                "unresolved": "" if result == "verified" else s["unresolved"], **extra}

    def _failed(self, s: State, step: Step, why: str) -> State:
        self.say(f"  failed: {why}")
        if s["from_skill"]:
            self.skills.forget(s["command"])
        return {"queue": [], "wants_done": False, "from_skill": False,
                "failures": s["failures"] + 1, "before": {},
                "unresolved": f"{step.describe()}: {why}",
                "history": s["history"] + [f"{step.describe()} -> FAILED ({why})"]}

    def finish(self, s: State) -> State:
        outcome = s.get("outcome") or ("done_unverified" if s["unproven"] else "done")
        if outcome == "done" and not s["done_steps"]:
            outcome = "answered"  # nothing was done on screen, so nothing is claimed
        answer = " ".join(dict.fromkeys([s.get("answer", "")] + s.get("notes", []))).strip()
        if not answer:  # say what was done, not just that something was
            answer = " ".join(dict.fromkeys(done_words(x) for x in s["done_steps"] if x["kind"] != "wait")) or "Done."
        # Whatever the model says now, an unrepaired failure is reported.
        if s["unresolved"] and outcome in ("done", "done_unverified", "answered"):
            outcome = "unconfirmed"
            answer += f" (Warning, please check: {s['unresolved']}.)"
        if outcome == "done_unverified" and "please check" not in answer.lower():  # say it once
            answer += " I couldn't confirm that on screen, so please take a look."
        # Learn only from clean, model-planned runs where every step was proven, and only when all typed
        # text came from the user's own words: text the model composed must be composed again next time.
        own_words = all(x["text"] in s["command"] and x["kind"] != "draft_email"
                        for x in s["done_steps"] if x["kind"] in ("type", "draft_email"))
        if outcome == "done" and s["done_steps"] and s["model_calls"] and own_words and not s["failures"]:
            self.skills.save(s["command"], [Step.model_validate(x) for x in s["done_steps"]])
        return {"outcome": outcome, "answer": answer}

    # ------------------------------------------------------------------ wiring
    @staticmethod
    def _after_observe(s: State) -> str:
        if s["queue"]:
            return "gate"
        return "finish" if s["wants_done"] else "plan"

    @staticmethod
    def _after_plan(s: State) -> str:
        if s.get("outcome") or (s["wants_done"] and not s["queue"]):
            return "finish"
        return "gate" if s["queue"] else "observe"

    @staticmethod
    def _after_gate(s: State) -> str:
        if s.get("outcome"):
            return "finish"
        return "approve" if s["question"] else "act"

    def _build(self):
        g = StateGraph(State)
        for name, node in [("recall", self.recall), ("observe", self.observe), ("plan", self.plan),
                           ("gate", self.gate), ("approve", self.approve), ("act", self.act),
                           ("verify", self.verify_step), ("finish", self.finish)]:
            g.add_node(name, node)
        g.add_edge(START, "recall")
        g.add_edge("recall", "observe")
        g.add_conditional_edges("observe", self._after_observe, ["gate", "plan", "finish"])
        g.add_conditional_edges("plan", self._after_plan, ["gate", "observe", "finish"])
        g.add_conditional_edges("gate", self._after_gate, ["approve", "act", "finish"])
        g.add_conditional_edges("approve", lambda s: "finish" if s.get("outcome") else "act",
                                ["act", "finish"])
        g.add_conditional_edges(
            "act", lambda s: "finish" if s.get("outcome") else "verify" if s.get("before") else "observe",
            ["verify", "observe", "finish"])
        g.add_edge("verify", "observe")
        g.add_edge("finish", END)
        return g.compile(checkpointer=InMemorySaver())

    def run(self, command: str) -> State:
        self.budget.run_usd = 0.0
        config = {"configurable": {"thread_id": uuid.uuid4().hex}, "recursion_limit": 300}
        state = self.graph.invoke({"command": command}, config)
        while state.get("__interrupt__"):  # the graph is paused, waiting for a human
            yes = bool(self.approve_fn(state["__interrupt__"][0].value))
            state = self.graph.invoke(Command(resume=yes), config)
        self.recent = (self.recent + [f"Earlier request: {command} -> {str(state.get('answer', ''))[:300]}"])[-4:]
        return state
