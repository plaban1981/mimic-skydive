"""All settings in one place. Everything can be overridden from the .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _list(name: str, default: str) -> list[str]:
    return [p.strip().lower() for p in _env(name, default).split(",") if p.strip()]


@dataclass
class Settings:
    api_key: str = ""
    base_url: str = "https://openrouter.ai/api/v1"
    # The model ladder: cheap first, stronger only after something went wrong.
    fast_model: str = "openai/gpt-6-luna"
    smart_model: str = "openai/gpt-6.1-terra"
    judge_model: str = "anthropic/claude-haiku-5.5"
    planner: str = "auto"  # auto = fast model first; smart = the strong model every time
    sounds: bool = True  # short chimes: heard, done, check, failed
    wake_model: str = "tiny.en"  # speech model on this PC
    pause: float = 0.0  # seconds between announcing an action and doing it
    language: str = "en"  # language of the on-PC speech model; "auto" detects it
    followup: float = 0.0  # seconds after a reply in which no wake word is needed
    browser: str = "tern"  # "mine" = your everyday browser, with your sign-ins
    reply_language: str = "auto"  # auto = the language you asked in; or a name, to always use that one
    stt_model: str = "mistralai/voxtral-mini-transcribe-3-1"
    tts_model: str = "inworld/inworld-tts-2-flash"  # "windows" = the free offline voice
    tts_voice: str = "Ashley"
    tts_usd_per_million: float = 15.0  # characters; OpenRouter list price on 2026-12-31
    max_usd_per_run: float = 0.10
    max_usd_per_day: float = 1.00
    max_steps: int = 12
    max_failures: int = 3
    # Windows whose title contains one of these words are never read or touched.
    blocked_windows: list[str] = field(default_factory=list)
    data_dir: Path = ROOT / "data"

    @classmethod
    def load(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        return cls(
            api_key=_env("OPENROUTER_API_KEY", ""),
            base_url=_env("OPENROUTER_BASE_URL", cls.base_url),
            fast_model=_env("TERN_FAST_MODEL", cls.fast_model),
            smart_model=_env("TERN_SMART_MODEL", cls.smart_model),
            judge_model=_env("TERN_JUDGE_MODEL", cls.judge_model),
            planner=_env("TERN_PLANNER", cls.planner).lower(),
            sounds=_env("TERN_SOUNDS", "1") != "0",
            wake_model=_env("TERN_WHISPER_MODEL", cls.wake_model),
            pause=float(_env("TERN_PAUSE_SECONDS", "1.5")),
            language=_env("TERN_LANGUAGE", cls.language).lower(),
            followup=float(_env("TERN_FOLLOWUP_SECONDS", "10")),
            browser=_env("TERN_BROWSER", cls.browser).lower(),
            reply_language=_env("TERN_REPLY_LANGUAGE", cls.reply_language),
            stt_model=_env("TERN_STT_MODEL", cls.stt_model),
            tts_model=_env("TERN_TTS_MODEL", cls.tts_model),
            tts_voice=_env("TERN_TTS_VOICE", cls.tts_voice),
            tts_usd_per_million=float(_env("TERN_TTS_USD_PER_MILLION", "15")),
            max_usd_per_run=float(_env("TERN_MAX_USD_PER_RUN", "0.10")),
            max_usd_per_day=float(_env("TERN_MAX_USD_PER_DAY", "1.00")),
            max_steps=int(_env("TERN_MAX_STEPS", "12")),
            blocked_windows=_list("TERN_BLOCKED_WINDOWS",
                                  "bank,password,keepass,bitwarden,1password,whatsapp,.env"),
        )
