"""Spoken guidance for steps done away from the screen (e.g. at the laser bed).

speak(text) says the text in German (Microsoft neural voice via edge-tts, needs internet);
without edge-tts or offline it falls back to a short beep. Never blocks the GUI.
Switched off with LASERWERK_NO_SPEECH=1 (tests set it).
"""
from __future__ import annotations

import os
import tempfile
import threading
import time

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtWidgets import QApplication

VOICE = "de-DE-KatjaNeural"


class _Speaker(QObject):
    ready = Signal(str)

    def __init__(self):
        super().__init__()
        self.ready.connect(self._play)
        self._player = None
        self._out = None
        self._n = 0

    def say(self, text: str):
        if os.environ.get("LASERWERK_NO_SPEECH") or os.environ.get("LASERWERK_NO_PROMPTS"):
            return
        self._n += 1
        n = self._n
        threading.Thread(target=self._make, args=(text, n), daemon=True).start()

    def _make(self, text: str, n: int):
        try:
            import asyncio
            import edge_tts
            path = os.path.join(tempfile.gettempdir(), f"laserwerk_say_{int(time.time() * 1000)}.mp3")
            asyncio.run(edge_tts.Communicate(text, VOICE).save(path))
            if n == self._n:                 # only the newest message is spoken
                self.ready.emit(path)
        except Exception:  # noqa: BLE001 - offline or edge-tts missing
            self.ready.emit("")

    def _play(self, path: str):
        if not path:
            QApplication.beep()
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            if self._player is None:
                self._player = QMediaPlayer()
                self._out = QAudioOutput()
                self._out.setVolume(1.0)
                self._player.setAudioOutput(self._out)
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(path))
            self._player.play()
        except Exception:  # noqa: BLE001
            QApplication.beep()


_speaker: _Speaker | None = None


def speak(text: str) -> None:
    global _speaker
    if _speaker is None:
        _speaker = _Speaker()
    _speaker.say(text)
