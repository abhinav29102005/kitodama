"""Local push-to-talk microphone capture and faster-whisper transcription."""

from __future__ import annotations

import ctypes
import threading
from typing import Any

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel


class LocalWhisperSTT:
    """Push-to-talk audio recorder backed by faster-whisper."""

    def __init__(self, model_size: str = "base.en", sample_rate: int = 16000) -> None:
        self.model_size = model_size
        self.sample_rate = sample_rate
        self._model: WhisperModel | None = None
        self._model_lock = threading.Lock()
        self._frames: list[np.ndarray[Any, Any]] = []
        self._stream: sd.InputStream | None = None
        self._recording = False
        self._heard_speech = False
        self._last_speech_ts = 0.0

    def _ensure_model(self, force_cpu: bool = False) -> WhisperModel:
        with self._model_lock:
            if force_cpu:
                self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
                return self._model
            if self._model is None:
                has_cublas = False
                try:
                    ctypes.WinDLL("cublas64_12.dll")
                    has_cublas = True
                except OSError:
                    has_cublas = False

                if has_cublas:
                    try:
                        self._model = WhisperModel(
                            self.model_size, device="cuda", compute_type="float16"
                        )
                        return self._model
                    except Exception:
                        pass
                self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
            return self._model

    @property
    def is_recording(self) -> bool:
        """Return whether microphone capture is currently active."""
        return self._recording

    def start_recording(self) -> None:
        """Start capturing mono 16kHz audio frames from the default microphone."""
        if self._recording:
            return
        import time

        self._frames = []
        self._recording = True
        self._heard_speech = False
        self._last_speech_ts = time.monotonic()

        def _callback(
            indata: np.ndarray[Any, Any],
            frames: int,
            time_info: Any,
            status: sd.CallbackFlags,
        ) -> None:
            del frames, time_info, status
            if self._recording:
                chunk = indata.copy()
                self._frames.append(chunk)
                rms = float(np.sqrt(np.mean(np.square(chunk))))
                if rms > 0.012:
                    self._heard_speech = True
                    self._last_speech_ts = time.monotonic()

        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            callback=_callback,
        )
        self._stream.start()

    def silence_seconds_after_speech(self) -> float | None:
        """Return seconds of silence since last speech, or None if no speech heard yet."""
        if not self._recording or not self._heard_speech:
            return None
        import time

        return time.monotonic() - self._last_speech_ts

    def cancel_recording(self) -> None:
        """Stop microphone capture immediately without transcribing."""
        self._recording = False
        self._frames = []
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def stop_and_transcribe(self) -> str:
        """Stop recording and return the transcribed text."""
        if not self._recording:
            return ""
        self._recording = False
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

        if not self._frames:
            return ""

        audio = np.concatenate(self._frames, axis=0).reshape(-1)
        if audio.size < int(self.sample_rate * 0.2):
            return ""

        model = self._ensure_model()
        try:
            segments, _ = model.transcribe(audio, vad_filter=False, beam_size=1)
            seg_list = list(segments)
        except Exception as exc:
            if "cublas" in str(exc).lower() or "cuda" in str(exc).lower():
                model = self._ensure_model(force_cpu=True)
                segments, _ = model.transcribe(audio, vad_filter=False, beam_size=1)
                seg_list = list(segments)
            else:
                raise
        text = " ".join(seg.text.strip() for seg in seg_list if seg.text.strip()).strip()
        return text
