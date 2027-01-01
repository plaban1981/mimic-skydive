"""Command line entry point.  python -m tern --help"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from dataclasses import replace

from .config import ROOT, Settings


def ask_user(question: str) -> bool:
    return input(f"\nAllow this?  {question}\nType yes to continue: ").strip().lower() == "yes"


def in_their_language(agent, command: str, answer: str) -> str:
    try:
        said, cost = agent.brain.in_language_of(command, answer)
    except Exception:  # an English reply is better than none
        return answer
    agent.budget.add(cost)
    return said


def countdown(seconds: int) -> None:
    for left in range(seconds, 0, -1):
        print(f"Switch to the window you want me to use... {left} ", end="\r")
        time.sleep(1)
    print()


def handsfree(agent, settings, orb=None) -> int:
    from . import chime, listen, voice

    def ring(kind: str | None) -> None:
        chime.play(kind, settings.sounds)

    def speak(text: str, look: str = "speaking") -> None:
        if orb:
            orb.show(look, text)
        voice.speak(text, settings, agent.budget)

    def transcribe(wav: bytes) -> str:
        if agent.budget.over():
            raise RuntimeError("budget")
        return voice.transcribe(wav, settings, agent.budget)

    ears = listen.Ears(settings.wake_model, settings.language)
    talk = listen.HandsFree(ears, speak, transcribe)
    talk.chime = ring
    watcher = listen.StopWatcher(ears)
    mouse = agent.should_stop
    agent.should_stop = lambda: watcher.stopped.is_set() or mouse()
    agent.approve_fn = lambda question: watcher.ask(lambda: talk.approve(question))
    command = ""
    if orb:
        talk.orb, ears.on_level = orb, orb.level
        ears.on_words = lambda words: orb.show("listening", words)
        stop_so_far, say = agent.should_stop, agent.say

        def step(line: str) -> None:
            say(line)
            orb.show("working", f"{command}\n{line.strip()}")
            orb.click_through(line.startswith("act:"))

        agent.say = step
        agent.should_stop = lambda: orb.stopped.is_set() or stop_so_far()
    print('Say "Hey Tern" or "Hey Computer" and then what you want. Say "Hey Tern, stop listening" to quit.')
    print('While it works, say "Hey Tern, stop", or press Esc twice, or move the mouse to the top-left corner.')
    followup = 0.0
    try:
        while True:
            agent.budget.run_usd = 0.0  # a new request: the last task's limit must not block hearing it
            try:
                command = talk.next_command(followup)
            except RuntimeError as error:
                print(f"({error}; opening it again)")
                time.sleep(2)
                continue
            followup = settings.followup
            if not command:
                continue
            print(f"\nYou said: {command}")
            if listen.is_quit(command):
                speak("Goodbye.")
                return 0
            agent.budget.run_usd = 0.0
            agent.escape.stopped = False
            if orb:
                orb.stopped.clear()
                orb.show("working", command)
            try:
                with watcher:
                    result = agent.run(command)
                answer = in_their_language(agent, command, result["answer"])
                print(f"{answer}\n[{result['outcome']}; model calls {result['model_calls']}; "
                      f"about ${agent.budget.run_usd:.4f}]")
                kind = chime.kind_for(result["outcome"])
            except Exception as error:  # one bad task must not end the listening
                answer = f"That failed: {type(error).__name__}."
                print(f"{answer} {error}")
                kind = "failed"
            ring(kind)
            speak(answer, kind or "speaking")
    except KeyboardInterrupt:
        print("\nBye.")
        return 0
    finally:
        if orb:
            orb.close()


def main() -> int:
    parser = argparse.ArgumentParser(prog="tern", description="A verifiable computer-use agent for Windows.")
    parser.add_argument("command", nargs="*", help='e.g. open notepad and write "hello"')
    parser.add_argument("--demo", action="store_true", help="run on a pretend desktop: no key, no risk")
    parser.add_argument("--read", action="store_true", help="print what Tern sees in the front window")
    parser.add_argument("--teach", action="store_true", help="guide mode: highlight the next step and stop, never act")
    parser.add_argument("--voice", action="store_true", help="push-to-talk and spoken replies")
    parser.add_argument("--speak", action="store_true", help="read replies aloud (you still type)")
    parser.add_argument("--web", action="store_true", help="start on Tern's browser window (useful with --teach)")
    parser.add_argument("--mic-test", action="store_true", help="show what Tern hears, on this PC only")
    parser.add_argument("--handsfree", action="store_true", help='say "Hey Tern ..." and answer yes or no out loud')
    parser.add_argument("--no-orb", action="store_true", help="hands-free without the on-screen orb")
    parser.add_argument("--delay", type=int, default=3, help="seconds to switch windows before starting")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")

    if args.demo:
        from .fake import FakeDesktop, ScriptedBrain, notepad_plans
        from .graph import Agent
        settings = replace(Settings(), data_dir=ROOT / "data" / "demo")
        (settings.data_dir / "skills.json").unlink(missing_ok=True)
        for attempt in (1, 2):
            text = f"note number {attempt}"
            print(f'\n=== run {attempt}: open notepad and write "{text}" ===')
            brain = ScriptedBrain(notepad_plans(text))
            result = Agent(FakeDesktop(), brain, settings).run(f'open notepad and write "{text}"')
            print(f"outcome={result['outcome']}  model calls={brain.plan_calls}  answer={result['answer']}")
        return 0

    from .desktop import EscTwice, UiaDesktop, mouse_in_corner
    desktop = UiaDesktop(teach=args.teach)
    if args.handsfree:
        import ctypes
        desktop.own_window = ctypes.windll.user32.GetForegroundWindow()
    if args.read:
        countdown(args.delay)
        print(desktop.snapshot().render())
        return 0

    if args.mic_test:
        from . import listen
        settings = Settings.load()
        try:
            listen.mic_test(listen.Ears(settings.wake_model, settings.language))
        except KeyboardInterrupt:
            return 0

    from . import voice
    from .brain import Brain
    from .files import Files
    from .graph import Agent
    from .hands import Hands
    from .report import Reports
    from .repos import Repos
    from .web import Chrome, MyBrowser, OnOneThread
    settings = Settings.load()
    files = Files(log=settings.data_dir / "moves.json", private=settings.blocked_windows)
    browser = None
    if settings.browser == "chrome" and not args.web:
        from .bridge import Bridge, EXTENSION
        browser = Bridge()
        if browser.wait(8):
            print("Connected to your Chrome.")
        else:
            print(f"Your Chrome is not connected yet. Load the extension once: chrome://extensions, Developer "
                  f"mode, Load unpacked, {EXTENSION}. Until then, pages open in your browser from outside.")
    browser = browser or OnOneThread(Chrome(settings.data_dir / "chrome-profile"))
    hands = Hands(desktop, browser, files, repos=Repos(files),
                  mine=MyBrowser(desktop) if settings.browser in ("mine", "chrome") and not args.web else None)
    hands.on_web = args.web
    brain = Brain(settings)
    esc = EscTwice()

    def watch_escape() -> None:  # keys are polled, not captured: the Esc still reaches your app
        while True:
            esc.poll()
            time.sleep(0.03)

    threading.Thread(target=watch_escape, daemon=True, name="tern-esc").start()
    agent = Agent(hands, brain, settings, approve=ask_user, should_stop=lambda: esc.stopped or mouse_in_corner())
    agent.escape = esc
    hands.reports = Reports(files, brain, agent.budget, settings.blocked_windows)
    from .repair import Repairs

    hands.repairs = Repairs(files, hands.scripts, brain, agent.budget, settings.blocked_windows)
    if args.handsfree:
        orb = None
        if not args.no_orb:
            from .orb import Orb
            orb = Orb()
        return handsfree(agent, settings, orb)

    def one(command: str) -> None:
        countdown(args.delay)
        agent.escape.stopped = False
        result = agent.run(command)
        result["answer"] = in_their_language(agent, command, result["answer"])
        print(f"\n{result['answer']}\n[{result['outcome']}; model calls {result['model_calls']}; "
              f"about ${agent.budget.run_usd:.4f}]")
        if args.voice or args.speak:
            from . import chime

            chime.play(chime.kind_for(result["outcome"]), settings.sounds)
            voice.speak(result["answer"], settings, agent.budget)

    if args.voice:
        from . import listen, voice

    try:
        if args.command:
            one(" ".join(args.command))
            return 0
        while True:
            if args.voice:
                heard = listen.strip_name(voice.transcribe(voice.record(), settings, agent.budget))
                print(f"You said: {heard}")
                if listen.is_quit(heard):  # "exit" ends Tern; it is not a task for the planner
                    voice.speak("Goodbye.", settings, agent.budget)
                    return 0
                if heard and input("Run it? [Y/n] ").strip().lower() != "n":
                    one(heard)
            else:
                command = input("\ntern> ").strip()
                if command in ("quit", "exit"):
                    return 0
                if command:
                    one(command)
    except (KeyboardInterrupt, EOFError):
        print("\nBye.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
