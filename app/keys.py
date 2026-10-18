"""Non-blocking single-key reader for the terminal (works on X11, Wayland and over SSH)."""
from __future__ import annotations

import queue
import sys
import termios
import threading
import tty


class KeyReader:
    """Context manager: puts the terminal in cbreak mode and queues key presses."""

    def __init__(self) -> None:
        self._q: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()

    def __enter__(self) -> "KeyReader":
        self._fd = sys.stdin.fileno()
        self._old = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)
        threading.Thread(target=self._read, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self._stop.set()
        termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)

    def get(self) -> str | None:
        try:
            return self._q.get_nowait()
        except queue.Empty:
            return None

    def _read(self) -> None:
        while not self._stop.is_set():
            ch = sys.stdin.read(1)
            if ch:
                self._q.put(ch)
