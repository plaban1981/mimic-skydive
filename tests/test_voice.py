from tern import voice
from tern.budget import Budget
from tern.config import Settings


def setup(monkeypatch, tmp_path, fail=False, **settings):
    heard = []

    def synthesize(text, s, budget):
        if fail:
            raise RuntimeError("offline")
        return b"cloud"

    monkeypatch.setattr(voice, "synthesize", synthesize)
    monkeypatch.setattr(voice, "play", lambda pcm: heard.append("cloud"))
    monkeypatch.setattr(voice, "speak_windows", lambda text: heard.append("windows"))
    voice.speak("Done.", Settings(api_key="k", **settings), Budget(tmp_path / "spend.json", 0.1, 1.0))
    return heard


def test_openrouter_voice_by_default(monkeypatch, tmp_path):
    assert setup(monkeypatch, tmp_path) == ["cloud"]


def test_falls_back_to_the_windows_voice(monkeypatch, tmp_path):
    assert setup(monkeypatch, tmp_path, fail=True) == ["windows"]


def test_windows_can_be_chosen(monkeypatch, tmp_path):
    assert setup(monkeypatch, tmp_path, tts_model="windows") == ["windows"]
