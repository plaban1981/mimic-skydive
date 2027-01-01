"""Lesson 1: hands-free. "Hey Tern" is recognised on this PC, and so is your yes or no.

Privacy rule: audio is only sent to OpenRouter when it began with the wake word (or follows "Yes?").
Everything else is checked on this PC and thrown away, without being printed or saved.
"""
from __future__ import annotations

import io
import queue
import re
import threading
import time
import wave

RATE = 16000
BLOCK = 480  # 30 ms
_GREET = r"(?:hey|hi|ok|okay|hello)"
# What speech-to-text tends to write for "Tern". The look-alikes only count after a greeting.
_NAMES = r"(?:computer|tern|turn|turned|terned|terne|tarn|turne|ten|term|tan)"  # "Hey Computer" is easier to hear
# "Hey Tern" is also written "He turned". That is ordinary English too, so it counts only before a command.
_BEFORE_COMMAND = r"(?=\W+(?:open|opened|go|run|execute|type|press|scroll|create|make|sort|sought|clone|mute|search|draft)\b)"
_MISHEARD = r"(?:he|a)\W+(?:tern|turn|turned|terned)" + _BEFORE_COMMAND
_WAKE = re.compile(rf"^\W*(?:{_GREET}\W+{_NAMES}|{_MISHEARD}|tern)\b\W*(.*)$", re.I | re.S)
# the cloud transcript sometimes writes "Hey Tern" as "He turn": do not pass that on as part of the command
_NAME_LEFT_OVER = re.compile(rf"^\W*(?:hey\W+{_NAMES}|(?:he|a)\W+(?:tern|turn)|{_MISHEARD}|"
                             rf"(?:he|here|head|hit|a|i)\W+(?:tern|turn|turned|terned|then|on){_BEFORE_COMMAND}|"
                             rf"hey\W+(?:thorne|turns|tons|tom)|tern(?=\W*,))\b\W*", re.I)


def strip_name(text: str) -> str:
    """The command without the name in front of it, however speech-to-text wrote the name."""
    return _NAME_LEFT_OVER.sub("", text).strip()


_YES = {"yes", "yes please", "yes do it", "yes go ahead", "yes send it", "confirm", "yes confirm",
        "haan", "haan ji", "haan karo"}
# what speech models tend to invent from a cough or a fan
_JUNK = {"", "you", "thank you", "thanks", "thanks for watching", "bye", "okay", "hmm", "um", "uh"}
_QUIT = {"stop listening", "goodbye", "good bye", "exit", "quit", "go to sleep"}


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split())


def split_wake(text: str) -> tuple[bool, str]:
    """('Hey Tern, open GitHub.') -> (True, 'open GitHub.')"""
    found = _WAKE.match(text.strip())
    return (True, found.group(1).strip()) if found else (False, "")


def is_yes(text: str) -> bool:
    """Only a clear yes. "yes no", "yesterday", silence and noise are all no."""
    return plain(text) in _YES


def is_quit(text: str) -> bool:
    return plain(text) in _QUIT


def wav_bytes(audio) -> bytes:
    import numpy as np
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(audio, -1, 1) * 32767).astype("int16").tobytes())
    return buffer.getvalue()


class Utterances:
    """Cuts a stream of microphone blocks into sentences: speech starts when it is loud, ends after quiet."""

    def __init__(self, end_silence: float = 0.8, longest: float = 20.0):
        self.end_silence, self.longest = end_silence, longest
        self.floor = 0.004  # background noise, learnt as we go
        self._reset()

    def _reset(self) -> None:
        self.before, self.sound, self.loud_run, self.quiet = [], [], 0, 0.0

    def feed(self, block):
        """Returns the finished sentence as one array, or None."""
        import numpy as np
        level = float(np.sqrt(np.mean(block ** 2)))
        loud = level > max(self.floor * 3.2, 0.007)
        if not self.sound:
            if not loud:
                self.floor = self.floor * 0.97 + min(level, 0.05) * 0.03
            self.before = (self.before + [block])[-17:]  # keep half a second, so the first sound is not cut off
            self.loud_run = self.loud_run + 1 if loud else 0
            if self.loud_run >= 2:
                self.sound = list(self.before)
            return None
        self.sound.append(block)
        self.quiet = 0.0 if loud else self.quiet + len(block) / RATE
        if self.quiet < self.end_silence and len(self.sound) * BLOCK / RATE < self.longest:
            return None
        spoken = len(self.sound) * BLOCK / RATE - self.quiet - len(self.before) * BLOCK / RATE
        audio = np.concatenate(self.sound)
        self._reset()
        return audio if spoken >= 0.15 else None  # shorter than that is a click or a bump


class Ears:
    def __init__(self, model: str = "tiny.en", language: str = "en"):
        from faster_whisper import WhisperModel
        if language != "en" and model.endswith(".en"):
            model = "small"  # the ".en" models only understand English
        print("Loading the speech model (first time downloads it)...")
        self.model = WhisperModel(model, device="cpu", compute_type="int8")
        self.language = None if language == "auto" else language
        self.lock = threading.Lock()  # one listener at a time: the stop watcher or a question
        self.mic = Microphone()
        self.mic.on_block = self._watch
        self.model_lock = threading.Lock()
        # for the orb: show None (no words), "wake" (only after "Hey Tern") or "all" (Tern is expecting you)
        self.show, self.on_level, self.on_words = None, None, None
        self._sentence, self._busy, self._looked = 0, False, 0.0

    def _watch(self, block, cutter) -> None:
        """Every 30 ms of sound: move the orb, and now and then write what is being said so far."""
        if self.on_level is not None:
            self.on_level(min(1.0, float((block ** 2).mean()) ** 0.5 * 12))
        if self.on_words is None or self.show is None or not cutter.sound or self._busy:
            return
        if time.time() - self._looked < 0.9 or len(cutter.sound) * BLOCK / RATE < 0.8:
            return
        import numpy as np
        self._busy, self._looked = True, time.time()
        threading.Thread(target=self._so_far, args=(np.concatenate(cutter.sound), self._sentence, self.show),
                         daemon=True, name="tern-words").start()

    def _so_far(self, audio, sentence: int, show: str) -> None:
        try:
            text = self.local_text(audio)
            called, command = split_wake(text)
            words = command if called else (text if show == "all" else "")
            if words and sentence == self._sentence and self.on_words is not None:
                self.on_words(words)
        finally:
            self._busy = False

    def local_text(self, audio) -> str:
        with self.model_lock:
            segments, _ = self.model.transcribe(audio, language=self.language, beam_size=1, vad_filter=True,
                                                hotwords="Hey Tern, Hey Computer")
            return " ".join(s.text.strip() for s in segments).strip()

    def flush(self) -> None:
        """Forget what the microphone picked up while Tern itself was talking."""
        self.mic.flush()

    def listen(self, timeout: float | None = None):
        audio = self.mic.sentence(timeout)
        self._sentence += 1  # words still being worked out for the last one are now out of date
        return audio


class Microphone:
    """One stream that stays open. Sound waits in a queue while Tern is busy recognising, so a sentence
    that starts in that moment is not lost."""

    def __init__(self):
        self.blocks: queue.Queue = queue.Queue()
        self.cutter = Utterances()
        self.stream = None
        self.loudest = 0.0
        self.on_block = None

    def _open(self) -> None:
        import sounddevice as sd
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK,
                                     callback=lambda data, *_: self.blocks.put(data[:, 0].copy()))
        self.stream.start()

    def close(self) -> None:
        if self.stream is not None:
            stream, self.stream = self.stream, None
            stream.close()

    def flush(self) -> None:
        while not self.blocks.empty():
            self.blocks.get_nowait()
        self.cutter._reset()  # keeps what it learnt about the room's noise

    def sentence(self, timeout: float | None = None):
        """The next sentence, or None if nothing started within `timeout` seconds."""
        if self.stream is None:
            self._open()
        started = time.time()
        while True:
            try:
                block = self.blocks.get(timeout=3)
            except queue.Empty:  # headset unplugged, or the device went to sleep: reopen next time
                self.close()
                raise RuntimeError("the microphone stopped sending sound")
            self.loudest = max(self.loudest, float((block ** 2).mean()) ** 0.5)
            audio = self.cutter.feed(block)
            if self.on_block is not None:
                self.on_block(block, self.cutter)
            if audio is not None:
                return audio
            if timeout and not self.cutter.sound and time.time() - started > timeout:
                return None


class HandsFree:
    """The conversation: wait for the wake word, take one command, ask yes or no out loud."""

    def __init__(self, ears, speak, transcribe=None, say=print):
        self.ears, self.speak, self.say = ears, speak, say
        self.transcribe = transcribe  # None = keep everything on this PC
        self.orb = None
        self.chime = lambda kind: None

    def _orb(self, state: str, caption: str = "") -> None:
        if self.orb is not None:
            self.orb.show(state, caption)

    def _expect(self, show) -> None:
        self.ears.show = show

    def _flush(self) -> None:
        getattr(self.ears, "flush", lambda: None)()

    def next_command(self, followup: float = 0.0) -> str:
        """Wait for a command. For `followup` seconds after a reply, no wake word is needed."""
        try:
            return self._next(followup)
        finally:
            self._expect(None)

    def _next(self, followup: float) -> str:
        self._flush()
        if followup > 0:
            self.say(f"(listening: just speak, no 'Hey Tern' needed for {followup:.0f} seconds)")
            self._expect("all")
            self._orb("listening", "Just speak - no 'Hey Tern' needed")
            command = self._follow_up(followup)
            if command:
                return command
        self.say('(waiting for "Hey Tern")')
        self._orb("waiting")
        while True:
            self._expect("wake")
            audio = self.ears.listen()
            called, command = split_wake(self.ears.local_text(audio))
            if not called:
                # show that something was heard, but never what: it was not meant for Tern
                self.say('(heard speech without "Hey Tern": ignored)')
                self._orb("waiting")
                continue
            self.chime("heard")
            if not command:
                self.speak("Yes?")
                self._flush()
                self._expect("all")
                self._orb("listening", "Yes?")
                audio = self.ears.listen(timeout=8)
                if audio is None:
                    continue
            return self._words(audio, command)

    def _follow_up(self, seconds: float) -> str:
        deadline = time.time() + seconds
        while (left := deadline - time.time()) > 0:
            audio = self.ears.listen(timeout=left)
            if audio is None:
                break
            text = self.ears.local_text(audio)
            called, command = split_wake(text)
            if plain(text) in _JUNK or (called and not command):
                continue
            return self._words(audio, command if called else text)
        return ""

    def _words(self, audio, local_command: str) -> str:
        return strip_name(self._transcript(audio, local_command))

    def _transcript(self, audio, local_command: str) -> str:
        if self.transcribe is not None:
            try:
                text = self.transcribe(wav_bytes(audio))
                return split_wake(text)[1] if split_wake(text)[0] else text
            except Exception as error:
                self.say(f"(cloud transcription failed, using this PC: {type(error).__name__})")
        return local_command or self.ears.local_text(audio)

    def approve(self, question: str) -> bool:
        self.say(f"Allow this? {question}")
        self._orb("asking", question)
        self.speak(f"Should I do this? {question}. Say yes or no.")
        self._orb("asking", question)
        self._flush()
        yes = self._yes_or_no()
        self.say("You said yes." if yes else "Taken as no.")
        self._orb("working", "Going ahead" if yes else "Not doing that")
        return yes

    def _yes_or_no(self, seconds: float = 8) -> bool:
        """By voice, or by the buttons under the orb. Anything else, or silence, is no."""
        if self.orb is None:
            audio = self.ears.listen(timeout=seconds)
            return audio is not None and is_yes(self.ears.local_text(audio))
        deadline = time.time() + seconds
        while time.time() < deadline:
            clicked = self.orb.take_answer()
            if clicked is not None:
                return clicked
            audio = self.ears.listen(timeout=0.3)
            if audio is not None:
                return is_yes(self.ears.local_text(audio))
        return False


def is_stop(text: str) -> bool:
    called, command = split_wake(text)
    return called and plain(command) in {"stop", "stop it", "stop now", "cancel", "wait"}


class StopWatcher:
    """Listens on this PC, while a task runs, for "Hey Tern, stop". Nothing it hears is sent or kept."""

    def __init__(self, ears, say=print):
        self.ears, self.say = ears, say
        self.stopped, self._done, self._hold = threading.Event(), threading.Event(), threading.Event()
        self._thread = None

    def __enter__(self):
        self.stopped.clear()
        self._done.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="tern-stop")
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._done.set()
        self._thread.join(timeout=25)

    def ask(self, question_and_answer):
        """Run a spoken question while the watcher stays out of the way (and does not hear Tern talk)."""
        self._hold.set()
        try:
            with self.ears.lock:
                return question_and_answer()
        finally:
            self._hold.clear()

    def _run(self) -> None:
        while not self._done.is_set():
            if self._hold.is_set():
                time.sleep(0.05)
                continue
            try:
                with self.ears.lock:
                    audio = self.ears.listen(timeout=0.5)
                    heard = self.ears.local_text(audio) if audio is not None else ""
            except Exception as error:
                self.say(f"(cannot listen for stop: {error}. Use the top-left corner of the screen.)")
                return
            if is_stop(heard):
                self.say("Heard stop.")
                self.stopped.set()


def mic_test(ears, say=print) -> None:
    """Shows what Tern hears, on this PC only. Nothing is sent or saved."""
    say('Say "Hey Tern, open Gmail" a few times. Ctrl+C ends the test.')
    while True:
        ears.mic.loudest = 0.0
        audio = ears.listen(timeout=8)
        need = max(ears.mic.cutter.floor * 3.2, 0.007)
        if audio is None:
            say(f"nothing heard. Loudest sound {ears.mic.loudest:.4f}, speech needs {need:.4f}")
            continue
        text = ears.local_text(audio)
        called, command = split_wake(text)
        say(f"heard {text!r} -> " + (f"wake word OK, command {command!r}" if called else "no wake word")
            + f"  (loudness {ears.mic.loudest:.4f}, needs {need:.4f})")
