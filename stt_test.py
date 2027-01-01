"""Compare two cloud speech models on YOUR voice. Run from this folder: python stt_test.py

Every sentence you speak during this test is sent to OpenRouter, once per model (a fraction of a cent).
Nothing is saved. Ctrl+C ends the test.
"""
import sys
import time
from dataclasses import replace

from tern import listen, voice
from tern.budget import Budget
from tern.config import Settings

MODELS = [m.rstrip(".,;") for m in sys.argv[1:]] or ["mistralai/voxtral-mini-transcribe-3-1", "mistralai/voxtral-small-24b-2507-stt"]
SAY = ["Hey Tern, open Gmail", "Hey Tern, open VS Code", "Hey Tern, run script dot py in my calculator folder",
       "Hey Tern, open my GitHub account", "Hey Tern, sort my downloads folder"]


def main() -> None:
    settings = Settings.load()
    budget = Budget(settings.data_dir / "spend.json", settings.max_usd_per_run, settings.max_usd_per_day)
    microphone = listen.Microphone()
    try:
        for number, sentence in enumerate(SAY, 1):
            print(f'\n{number}/{len(SAY)}  Say: "{sentence}"')
            microphone.flush()
            audio = microphone.sentence(timeout=15)
            if audio is None:
                print("  nothing heard")
                continue
            for model in MODELS:
                start = time.perf_counter()
                try:
                    heard = voice.transcribe(listen.wav_bytes(audio), replace(settings, stt_model=model), budget)
                except Exception as error:
                    reply = getattr(error, "response", None)  # OpenRouter says why in the body
                    heard = f"failed: {reply.text[:150] if reply is not None else type(error).__name__}"
                print(f"  {model.split('/')[-1]:32} {time.perf_counter() - start:4.1f}s  {heard!r}")
    except KeyboardInterrupt:
        pass
    finally:
        microphone.close()


if __name__ == "__main__":
    main()
