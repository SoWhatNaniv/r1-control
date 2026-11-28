"""
Hebrew speech, made on this PC. The robot's own voice (r1.audio.Audio.say) only speaks Chinese
and English, so Hebrew text is turned into audio here and played through the robot's speaker
(or the browser, in the simulator).

Two voices, both offline:
    espeak  robotic, free for any use (eSpeak NG, GPL-3; bundled by the espeakng-loader package)
    piper   natural, NON-COMMERCIAL use only: Piper's he_IL-saspeech-medium voice is trained on
            the SASPEECH dataset, whose licence forbids commercial use. Not shipped with the
            project; `make hebrew-voice` downloads it to voices/.
"""
from __future__ import annotations

import ctypes
import re
import threading
from pathlib import Path

import numpy as np

from r1.audio import to_robot_pcm

VOICES = {
    "espeak": "Robotic (eSpeak): free for any use",
    "piper": "Natural (Piper): non-commercial use only",
}
VOICE_DIR = Path(__file__).resolve().parents[2] / "voices"
PIPER_MODEL = VOICE_DIR / "he_IL-saspeech-medium.onnx"
_HEBREW = re.compile(r"[֐-׿]")


def has_hebrew(text: str) -> bool:
    return bool(_HEBREW.search(text))


def available() -> dict[str, bool]:
    """Which voices are installed right now."""
    try:
        import espeakng_loader  # noqa: F401
        espeak = True
    except ImportError:
        espeak = False
    try:
        import piper  # noqa: F401
        natural = PIPER_MODEL.is_file() and PIPER_MODEL.with_suffix(".onnx.json").is_file()
    except ImportError:
        natural = False
    return {"espeak": espeak, "piper": natural}


def synthesize(text: str, voice: str = "espeak") -> bytes:
    """Hebrew text → 16 kHz mono 16-bit samples (the robot's format). Raises RuntimeError."""
    if voice not in VOICES:
        raise RuntimeError(f"unknown voice '{voice}'")
    if not available()[voice]:
        raise RuntimeError("the natural Hebrew voice isn't installed (run: make hebrew-voice)" if voice == "piper"
                           else "eSpeak isn't installed (run: bash setup.sh)")
    samples, rate = (_piper if voice == "piper" else _espeak)(text)
    if not len(samples):
        raise RuntimeError("the voice produced no sound for that text")
    peak = float(np.abs(samples).max())
    if peak > 0.9:   # leave headroom: a full-scale voice distorts on a small speaker
        samples = samples * (0.9 / peak)
    return to_robot_pcm(samples, rate)


# ---- Piper ----

_piper_voice = None
_piper_lock = threading.Lock()


def _piper(text: str) -> tuple[np.ndarray, int]:
    global _piper_voice
    with _piper_lock:
        if _piper_voice is None:
            from piper import PiperVoice
            _piper_voice = PiperVoice.load(str(PIPER_MODEL))
        chunks = list(_piper_voice.synthesize(text))
    if not chunks:
        return np.zeros(0, np.float32), 16000
    rate = chunks[0].sample_rate
    return np.concatenate([c.audio_float_array for c in chunks]), rate


# ---- eSpeak NG, through its C library (it isn't thread-safe: one call at a time) ----

_espeak_lock = threading.Lock()
_espeak_engine: "_ESpeak | None" = None


class _ESpeak:
    SYNCHRONOUS, POS_CHARACTER, CHARS_UTF8, RATE = 2, 1, 1, 1
    CALLBACK = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

    def __init__(self) -> None:
        import espeakng_loader
        lib = self.lib = ctypes.CDLL(espeakng_loader.get_library_path())
        # The path argument is the folder that CONTAINS espeak-ng-data
        data_parent = str(Path(espeakng_loader.get_data_path()).parent).encode()
        self.rate = lib.espeak_Initialize(self.SYNCHRONOUS, 0, data_parent, 0)
        if self.rate <= 0:
            raise RuntimeError("eSpeak couldn't start")
        self._chunks: list[np.ndarray] = []
        self._cb = self.CALLBACK(self._collect)   # keep a reference, or ctypes frees it
        lib.espeak_SetSynthCallback(self._cb)
        if lib.espeak_SetVoiceByName(b"he") != 0:
            raise RuntimeError("eSpeak has no Hebrew voice")
        lib.espeak_SetParameter(self.RATE, 150, 0)   # words per minute; the default 175 is hurried

    def _collect(self, wav, n, events) -> int:
        if wav and n > 0:
            self._chunks.append(np.ctypeslib.as_array(wav, shape=(n,)).astype(np.float32) / 32768)
        return 0

    def say(self, text: str) -> tuple[np.ndarray, int]:
        self._chunks = []
        data = text.encode() + b"\0"
        self.lib.espeak_Synth(ctypes.c_char_p(data), ctypes.c_size_t(len(data)), 0, self.POS_CHARACTER, 0,
                                   self.CHARS_UTF8, None, None)
        self.lib.espeak_Synchronize()
        return (np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)), self.rate


def _espeak(text: str) -> tuple[np.ndarray, int]:
    global _espeak_engine
    with _espeak_lock:
        if _espeak_engine is None:
            _espeak_engine = _ESpeak()
        return _espeak_engine.say(text)
