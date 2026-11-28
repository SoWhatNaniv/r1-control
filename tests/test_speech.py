"""Hebrew speech made on the PC (the robot's own voice has no Hebrew)."""
import numpy as np
import pytest

from r1 import speech


def test_detects_hebrew():
    assert speech.has_hebrew("שלום R1") and not speech.has_hebrew("Hello R1")


@pytest.mark.parametrize("voice", list(speech.VOICES))
def test_voice_speaks_hebrew_in_the_robots_format(voice):
    if not speech.available()[voice]:
        pytest.skip(f"{voice} isn't installed")
    pcm = np.frombuffer(speech.synthesize("שלום, ברוכים הבאים", voice), "<i2")
    seconds = len(pcm) / 16000
    assert 0.5 < seconds < 6
    assert 0.1 < np.abs(pcm).max() / 32768 <= 0.91   # audible, with headroom


def test_unknown_or_missing_voice_is_a_clear_error(monkeypatch):
    with pytest.raises(RuntimeError, match="unknown voice"):
        speech.synthesize("שלום", "nope")
    monkeypatch.setattr(speech, "available", lambda: {"espeak": True, "piper": False})
    with pytest.raises(RuntimeError, match="make hebrew-voice"):
        speech.synthesize("שלום", "piper")
