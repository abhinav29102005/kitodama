"""Main desktop application wiring Kitodama UI, Whisper STT, scheduler, and agy CLI server."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from hitodama_agy import pc_actions
from hitodama_agy.agy_server import AgyCliServer, LocalTriggerServer
from hitodama_agy.hivemind import HiveMindStore
from hitodama_agy.hotkeys import GlobalHotkeyManager
from hitodama_agy.scheduler import RoutineScheduler
from hitodama_agy.stt import LocalWhisperSTT
from hitodama_agy.ui.island import KitodamaIsland
from hitodama_agy.ui.overlay import CircleAskOverlay
from hitodama_agy.ui.theme import KitodamaSettings
from hitodama_agy.ui.tray import KitodamaTray

logger = logging.getLogger(__name__)


class AppBridge(QObject):
    """Thread-safe Qt signal bridge for hotkey, HTTP, and agy streaming callbacks."""

    sig_circle = Signal()
    sig_dictate = Signal()
    sig_command = Signal(object)
    sig_voice_turn_ready = Signal()
    sig_voice_next_turn = Signal()
    sig_busy = Signal(bool, str)
    sig_chunk = Signal(str)
    sig_done = Signal(str)
    sig_error = Signal(str)


class KitodamaApp:
    """Coordinates Kitodama desktop companion lifecycle."""

    def __init__(self) -> None:
        self.qt_app = QApplication(sys.argv)
        self.qt_app.setQuitOnLastWindowClosed(False)

        self.store = HiveMindStore()
        self.settings = KitodamaSettings.load()
        self.settings.model = "gemini-4-hydrogen-medium"
        self.server = AgyCliServer(store=self.store, model="gemini-4-hydrogen-medium")
        self.stt = LocalWhisperSTT(model_size=self.settings.whisper_model)
        self._voice_mode_session = False
        self.bridge = AppBridge()

        self.island = KitodamaIsland(
            store=self.store,
            on_thermal_mode=pc_actions.set_thermal_mode,
            settings=self.settings,
        )
        self.overlay = CircleAskOverlay(captures_dir=self.store.captures_dir)
        self.tray = KitodamaTray(
            on_toggle_island=self._toggle_island,
            on_circle=self.bridge.sig_circle.emit,
            on_dictate=self.bridge.sig_dictate.emit,
            on_command=lambda: self.bridge.sig_command.emit(None),
            on_quit=self.shutdown,
        )

        self.hotkeys = GlobalHotkeyManager(
            on_circle=self.bridge.sig_circle.emit,
            on_dictate_toggle=self.bridge.sig_dictate.emit,
            on_command=lambda: self.bridge.sig_command.emit(None),
        )
        self.http_server = LocalTriggerServer(
            on_circle=self.bridge.sig_circle.emit,
            on_dictate=self.bridge.sig_dictate.emit,
            on_command=lambda p: self.bridge.sig_command.emit(p),
            store=self.store,
        )
        self.scheduler = RoutineScheduler(
            store=self.store,
            on_prompt_routine=lambda p: self.bridge.sig_command.emit(p),
        )

        self._wire_signals()

    def _wire_signals(self) -> None:
        self.bridge.sig_circle.connect(self.overlay.start_capture)
        self.bridge.sig_dictate.connect(self._toggle_dictation)
        self.bridge.sig_command.connect(self._handle_command_trigger)
        self.bridge.sig_voice_turn_ready.connect(self._submit_recorded_voice)
        self.bridge.sig_voice_next_turn.connect(self._start_voice_turn)
        self.bridge.sig_busy.connect(self.island.set_busy)
        self.bridge.sig_chunk.connect(self.island.append_chunk)
        self.bridge.sig_done.connect(self._on_ask_done)
        self.bridge.sig_error.connect(self._on_ask_error)

        self.island.submit_prompt.connect(lambda p: self._run_ask(p, None, "note"))
        self.island.request_circle.connect(self.overlay.start_capture)
        self.island.request_dictate.connect(self._toggle_dictation)
        self.island.request_voice_command.connect(lambda: self._handle_command_trigger(None))
        self.island.settings_changed.connect(self._on_settings_changed)

        self.overlay.captured.connect(lambda img, p: self._run_ask(p, Path(img), "capture"))
        self.overlay.voice_requested.connect(self._voice_about_image)

    def _on_settings_changed(self, new_settings: KitodamaSettings) -> None:
        self.settings = new_settings
        self.server.model = new_settings.model
        self.stt.model_size = new_settings.whisper_model

    def _toggle_island(self) -> None:
        self.island.set_expanded(not self.island._expanded)

    def _toggle_dictation(self) -> None:
        if not self.stt.is_recording:
            self.island.set_busy(True, "Listening (Dictation)...")
            self.stt.start_recording()
            return

        def _finish() -> None:
            self.bridge.sig_busy.emit(True, "Transcribing...")
            try:
                text = self.stt.stop_and_transcribe()
                if text:
                    pc_actions.type_at_cursor(text)
                    self.store.save_memory(
                        kind="dictation",
                        title=text[:48],
                        content=text,
                        tags=["dictation"],
                        source="whisper",
                    )
                    self.bridge.sig_done.emit(f"Typed: {text}")
                else:
                    self.bridge.sig_done.emit("No speech detected.")
            except Exception as exc:
                self.bridge.sig_error.emit(str(exc))

        threading.Thread(target=_finish, daemon=True).start()

    def _handle_command_trigger(self, prompt: object) -> None:
        if isinstance(prompt, str) and prompt.strip():
            self._run_ask(prompt.strip(), None, "command")
            return

        if not self._voice_mode_session:
            self._voice_mode_session = True
            self.island.set_voice_listening(True)
            self._start_voice_turn()
        else:
            self._voice_mode_session = False
            self.stt.cancel_recording()
            self.island.set_voice_listening(False)
            self.island.set_busy(False, "Ready")

    def _start_voice_turn(self) -> None:
        if not self._voice_mode_session or self.stt.is_recording:
            return
        try:
            self.island.set_voice_listening(True)
            self.island.set_busy(True, "Listening (Voice Mode)...")
            self.island.append_chunk(
                "Listening... Speak now (Voice Mode stays active until you click Stop Voice).\n"
            )
            self.stt.start_recording()
            threading.Thread(target=self._watch_voice_silence, daemon=True).start()
        except Exception as exc:
            self._voice_mode_session = False
            self.island.set_voice_listening(False)
            self.bridge.sig_error.emit(f"Microphone error: {exc}")

    def _watch_voice_silence(self) -> None:
        """Auto-send a Voice Mode turn after speech + 0.75s pause (or 10s max)."""
        started = time.monotonic()
        while self.stt.is_recording and self._voice_mode_session:
            time.sleep(0.08)
            sil = self.stt.silence_seconds_after_speech()
            if (sil is not None and sil >= 0.75) or (time.monotonic() - started >= 10.0):
                self.bridge.sig_voice_turn_ready.emit()
                return

    def _submit_recorded_voice(self) -> None:
        if not self._voice_mode_session:
            return

        def _finish_cmd() -> None:
            self.bridge.sig_busy.emit(True, "Transcribing...")
            try:
                text = self.stt.stop_and_transcribe()
                if not text:
                    if self._voice_mode_session:
                        self.bridge.sig_voice_next_turn.emit()
                    else:
                        self.bridge.sig_done.emit("No speech detected.")
                    return
                self.bridge.sig_busy.emit(True, "Thinking (Hydrogen Medium)...")
                self.bridge.sig_chunk.emit(f"You: {text}\n\n")
                self._execute_ask_sync(text, None, "command", speak_reply=True, sync_tts=True)
                if self._voice_mode_session:
                    self.bridge.sig_voice_next_turn.emit()
            except Exception as exc:
                self.bridge.sig_error.emit(str(exc))
                if self._voice_mode_session:
                    time.sleep(0.6)
                    self.bridge.sig_voice_next_turn.emit()

        threading.Thread(target=_finish_cmd, daemon=True).start()

    def _voice_about_image(self, image_path: str) -> None:
        def _record_and_ask() -> None:
            self.bridge.sig_busy.emit(True, "Speak about selection (4s)...")
            self.stt.start_recording()
            time.sleep(4.0)
            text = (
                self.stt.stop_and_transcribe() or "Explain what is in this circled screen region."
            )
            self._execute_ask_sync(text, Path(image_path), "capture")

        threading.Thread(target=_record_and_ask, daemon=True).start()

    def _run_ask(self, prompt: str, image_path: Path | None, save_kind: str) -> None:
        self.island.show_response("Thinking...")
        self.island.set_busy(True, "Thinking (Hydrogen)...")
        threading.Thread(
            target=self._execute_ask_sync,
            args=(prompt, image_path, save_kind),
            daemon=True,
        ).start()

    def _execute_ask_sync(
        self,
        prompt: str,
        image_path: Path | None,
        save_kind: str,
        speak_reply: bool = False,
        sync_tts: bool = False,
    ) -> None:
        try:
            reply = self.server.ask(
                prompt=prompt,
                image_path=image_path,
                on_chunk=self.bridge.sig_chunk.emit,
                save_kind=save_kind,
            )
            self.bridge.sig_done.emit(reply)
            if speak_reply and reply.strip():
                if sync_tts:
                    self._speak_text_sync(reply)
                else:
                    self._speak_text_async(reply)
        except Exception as exc:
            self.bridge.sig_error.emit(str(exc))

    @staticmethod
    def _speak_text_sync(text: str) -> None:
        """Speak Antigravity Voice Mode reply aloud and wait until finished."""
        spoken = " ".join(text.strip().split())[:420].replace("'", " ")
        if not spoken:
            return
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 1; "
            f"$s.Speak('{spoken}')"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    @classmethod
    def _speak_text_async(cls, text: str) -> None:
        threading.Thread(target=lambda: cls._speak_text_sync(text), daemon=True).start()

    def _on_ask_done(self, text: str) -> None:
        self.island.set_busy(False, "Ready")
        self.island.show_response(text)
        self.island.refresh_todos()

    def _on_ask_error(self, err: str) -> None:
        self.island.set_busy(False, "Error")
        self.island.show_response(f"Error: {err}")

    def run(self) -> int:
        """Start background services, show the top-center Island & Tray, and enter Qt loop."""
        self.island.show()
        self.tray.show()
        self.hotkeys.start()
        self.http_server.start()
        self.scheduler.start()
        threading.Thread(target=self._warm_cli_server, daemon=True).start()
        return self.qt_app.exec()

    def _warm_cli_server(self) -> None:
        try:
            self.server.start()
        except Exception as exc:
            logger.warning("Lazy CLI warmup deferred: %s", exc)
        try:
            self.stt.warmup()
        except Exception as exc:
            logger.warning("Whisper warmup deferred: %s", exc)

    def shutdown(self) -> None:
        """Cleanly shut down hotkeys, scheduler, HTTP server, and agy ACP server."""
        self.hotkeys.stop()
        self.scheduler.stop()
        self.http_server.stop()
        self.server.stop()
        self.tray.hide()
        self.qt_app.quit()


def main() -> None:
    """Entry point for Kitodama."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    app = KitodamaApp()
    raise SystemExit(app.run())


HitodamaApp = KitodamaApp


if __name__ == "__main__":
    main()
