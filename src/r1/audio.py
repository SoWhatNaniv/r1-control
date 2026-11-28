"""
The R1's speaker and lights (real robot): speech, sound files, volume and the LED colour.
Follows unitree_sdk2/example/r1/audio/r1_audio_client_example.cpp (service "voice", the same
API as the G1's).

Sound files must reach the robot as 16 kHz mono 16-bit audio; load_wav() converts any WAV.
"""
from __future__ import annotations

import json
import threading
import time
import wave
from pathlib import Path

import numpy as np

from r1.dds import init_dds
from r1.loco import RPC_ERRORS

SERVICE = "voice"
API_TTS, API_START_PLAY, API_STOP_PLAY, API_GET_VOLUME, API_SET_VOLUME, API_LED = 1001, 1003, 1004, 1005, 1006, 1010
RATE = 16000
CHUNK_BYTES = 96000   # 3 s of audio per message, as in Unitree's example
APP_NAME = "r1_control"


def load_wav(path: str | Path) -> bytes:
    """Any PCM WAV → 16 kHz mono 16-bit little-endian samples."""
    with wave.open(str(path), "rb") as w:
        rate, channels, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    if width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2**31
    else:
        raise ValueError(f"{Path(path).name}: {8 * width}-bit WAV files aren't supported")
    return to_robot_pcm(x.reshape(-1, channels).mean(axis=1), rate)


def to_robot_pcm(x: np.ndarray, rate: int) -> bytes:
    """Mono float samples (-1..1) at any rate → 16 kHz 16-bit little-endian, the robot's format."""
    if rate != RATE and len(x):
        t = np.arange(int(len(x) * RATE / rate)) * rate / RATE
        x = np.interp(t, np.arange(len(x)), x)
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def pcm_to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    """Robot-format samples wrapped as a WAV file (for the browser)."""
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class Audio:
    def __init__(self, interface: str = "eth0") -> None:
        try:
            from unitree_sdk2py.rpc.client import Client
        except ImportError as e:
            raise RuntimeError("unitree_sdk2_python is not installed. Run: make install-robot") from e
        init_dds(interface)
        self._c = Client(SERVICE, False)
        self._c._SetApiVerson("1.0.0.0")
        for api in (API_TTS, API_START_PLAY, API_STOP_PLAY, API_GET_VOLUME, API_SET_VOLUME, API_LED):
            self._c._RegistApi(api, 0)
        self._c.SetTimeout(5.0)
        self._lock = threading.Lock()
        self._tts_index = 0
        self._playing = threading.Event()

    def _call(self, api: int, parameter: dict, binary: bytes | None = None) -> str | None:
        with self._lock:
            if binary is None:
                code, data = self._c._Call(api, json.dumps(parameter))
            else:
                code, data = self._c._CallRequestWithParamAndBin(api, json.dumps(parameter), list(binary))
        if code:
            raise RuntimeError(RPC_ERRORS.get(code) or f"the robot's voice service refused (code {code})")
        return data

    def say(self, text: str) -> None:
        self._tts_index += 1
        self._call(API_TTS, {"index": self._tts_index, "text": text, "speaker_id": 0})

    def volume(self) -> int | None:
        data = self._call(API_GET_VOLUME, {})
        try:
            return int(json.loads(data)["volume"])
        except (TypeError, ValueError, KeyError):
            return None

    def set_volume(self, percent: int) -> None:
        self._call(API_SET_VOLUME, {"volume": max(0, min(100, int(percent)))})

    def led(self, r: int, g: int, b: int) -> None:
        clip = lambda v: max(0, min(255, int(v)))
        self._call(API_LED, {"R": clip(r), "G": clip(g), "B": clip(b)})

    def play(self, pcm: bytes) -> None:
        """Send 16 kHz mono 16-bit audio in 3 s pieces, about as fast as it plays. Blocks; stop() ends it."""
        self._playing.set()
        stream_id = str(int(time.time() * 1000))
        try:
            for off in range(0, len(pcm), CHUNK_BYTES):
                if not self._playing.is_set():
                    break
                self._call(API_START_PLAY, {"app_name": APP_NAME, "stream_id": stream_id}, pcm[off:off + CHUNK_BYTES])
                time.sleep(1.0)
        finally:
            self._playing.clear()

    def stop(self) -> None:
        self._playing.clear()
        self._call(API_STOP_PLAY, {"app_name": APP_NAME})
