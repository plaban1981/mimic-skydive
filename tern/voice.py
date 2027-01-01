"""Push-to-talk in, spoken replies out.

Speech-to-text uses OpenRouter's /audio/transcriptions endpoint, so the one key covers it.
The microphone is open only between your two Enter presses: nothing is billed while you are silent.
Text-to-speech is a natural OpenRouter voice (the reply text is sent and billed per character). Set
TERN_TTS_MODEL=windows for the built-in Windows voice, which is free and offline and also the fallback.
"""
from __future__ import annotations

import base64
import io
import wave

import httpx

from .budget import Budget
from .config import Settings

RATE = 16000
TTS_RATE = 24000
MAX_SPOKEN = 600


def to_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm)
    return buffer.getvalue()


def record() -> bytes:
    import sounddevice as sd
    chunks: list[bytes] = []
    input("Press Enter and speak...")
    with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16",
                           callback=lambda data, *_: chunks.append(bytes(data))):
        input("Recording. Press Enter to stop.")
    return to_wav(b"".join(chunks))


def transcribe(wav: bytes, settings: Settings, budget: Budget) -> str:
    response = httpx.post(
        f"{settings.base_url}/audio/transcriptions",
        headers={"Authorization": f"Bearer {settings.api_key}"},
        json={"model": settings.stt_model,
              "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"},
              # without a hint, accented English can come back written in another script
              **({} if settings.language == "auto" else {"language": settings.language})},
        timeout=60,
    )
    response.raise_for_status()
    body = response.json()
    budget.add(float((body.get("usage") or {}).get("cost") or 0.0))
    return body.get("text", "").strip()


def synthesize(text: str, settings: Settings, budget: Budget) -> bytes:
    """16-bit mono audio at 24 kHz from OpenRouter's /audio/speech."""
    text = text[:MAX_SPOKEN]
    response = httpx.post(
        f"{settings.base_url}/audio/speech",
        headers={"Authorization": f"Bearer {settings.api_key}"},
        json={"model": settings.tts_model, "input": text, "voice": settings.tts_voice,
              "response_format": "pcm"},
        timeout=30,
    )
    response.raise_for_status()
    budget.add(len(text) * settings.tts_usd_per_million / 1e6)
    return response.content[:len(response.content) // 2 * 2]


def play(pcm: bytes) -> None:
    import numpy as np
    import sounddevice as sd
    sd.play(np.frombuffer(pcm, dtype=np.int16), TTS_RATE)
    sd.wait()


def speak_windows(text: str) -> None:
    try:
        from comtypes.client import CreateObject
        CreateObject("SAPI.SpVoice").Speak(text)
    except Exception as error:
        print(f"(voice unavailable: {error})")


def speak(text: str, settings: Settings, budget: Budget) -> None:
    if settings.tts_model.lower() != "windows" and settings.api_key and not budget.over():
        try:
            play(synthesize(text, settings, budget))
            return
        except Exception as error:
            print(f"(OpenRouter voice failed, using the Windows voice: {error})")
    speak_windows(text)
