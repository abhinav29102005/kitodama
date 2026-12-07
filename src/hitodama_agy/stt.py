"""Local push-to-talk microphone capture and faster-whisper transcription."""

from __future__ import annotations

import ctypes
import threading
from typing import Any

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel


def resolve_system_mic_index() -> int | None:
    """Return the built-in Windows system microphone index (ignoring Bluetooth/virtual mics)."""
    try:
        devices = sd.query_devices()
        skip = ("headset", "hands-free", "soundcore", "steam", "stereo mix", "bth", "airpods")
        # Prefer MME/DirectSound built-in Microphone Array
        for idx, dev in enumerate(devices):
            if int(dev.get("max_input_channels", 0)) <= 0:
                continue
            name = str(dev.get("name", "")).lower()
            if any(bad in name for bad in skip):
                continue
            if "microphone array" in name or "intel" in name or "realtek" in name:
                return idx
        # Fallback to Windows default input device if it is not Bluetooth/virtual
        default_in = sd.default.device[0]
        if isinstance(default_in, int) and default_in >= 0:
            return default_in
    except Exception:
        pass
    return None


class LocalWhisperSTT:
    """Push-to-talk & continuous Voice Mode recorder backed by faster-whisper."""

    def __init__(self, model_size: str = "base.en", sample_rate: int = 16000) -> None:
        self.model_size = model_size
        self.sample_rate = sample_rate
        self._capture_rate = 16000
        self._model: WhisperModel | None = None
        self._model_lock = threading.Lock()
        self._frames: list[np.ndarray[Any, Any]] = []
        self._stream: sd.InputStream | None = None
        self._recording = False
        self._heard_speech = False
        self._last_speech_ts = 0.0
        self._noise_floor = 0.008
        self._start_ts = 0.0

    def warmup(self) -> None:
        """Pre-load the Whisper model in the background so Voice Mode is instant."""
        self._ensure_model()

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
        """Start capturing mono 16kHz audio exclusively from the built-in system microphone."""
        if self._recording:
            return
        import time

        self._frames = []
        self._recording = True
        self._heard_speech = False
        self._noise_floor = 0.008
        self._start_ts = time.monotonic()
        self._last_speech_ts = self._start_ts
        mic_idx = resolve_system_mic_index()
        capture_rate = self.sample_rate
        if mic_idx is not None:
            try:
                dev_info = sd.query_devices(mic_idx)
                native_sr = int(float(dev_info.get("default_samplerate", 16000)))
                if native_sr in (44100, 48000):
                    capture_rate = native_sr
            except Exception:
                pass
        self._capture_rate = capture_rate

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
                elapsed = time.monotonic() - self._start_ts
                if elapsed < 0.25:
                    self._noise_floor = max(self._noise_floor, rms * 1.4)
                    return
                thresh = max(0.016, min(0.065, self._noise_floor * 2.2))
                if rms > thresh:
                    self._heard_speech = True
                    self._last_speech_ts = time.monotonic()

        self._stream = sd.InputStream(
            device=mic_idx,
            samplerate=capture_rate,
            channels=1,
            dtype="float32",
            blocksize=max(1024, int(capture_rate * 0.04)),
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

        audio = np.concatenate(self._frames, axis=0).reshape(-1).astype(np.float32)
        if audio.size < int(self._capture_rate * 0.2):
            return ""

        if self._capture_rate != self.sample_rate:
            target_len = max(1, int(audio.size * self.sample_rate / self._capture_rate))
            old_idx = np.linspace(0.0, 1.0, num=audio.size, dtype=np.float64)
            new_idx = np.linspace(0.0, 1.0, num=target_len, dtype=np.float64)
            audio = np.interp(new_idx, old_idx, audio).astype(np.float32)

        peak = float(np.max(np.abs(audio)))
        if peak > 0.015:
            audio = audio * (0.85 / peak)

        hint = (
            "Open Brave, Chrome, VS Code, Terminal, YouTube, Discord, Steam, "
            "Settings, Kitodama, set thermal mode, add todo."
        )
        model = self._ensure_model()
        try:
            segments, _ = model.transcribe(
                audio,
                vad_filter=False,
                beam_size=1,
                best_of=1,
                condition_on_previous_text=False,
                initial_prompt=hint,
            )
            seg_list = list(segments)
        except Exception as exc:
            if "cublas" in str(exc).lower() or "cuda" in str(exc).lower():
                model = self._ensure_model(force_cpu=True)
                segments, _ = model.transcribe(
                    audio,
                    vad_filter=False,
                    beam_size=1,
                    best_of=1,
                    condition_on_previous_text=False,
                    initial_prompt=hint,
                )
                seg_list = list(segments)
            else:
                raise
        text = " ".join(seg.text.strip() for seg in seg_list if seg.text.strip()).strip()
        return text
