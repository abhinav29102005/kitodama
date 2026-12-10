"""Tests for agy server client, PC actions validation, scheduler, and Qt UI."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from hitodama_agy import pc_actions
from hitodama_agy.agy_server import AgyCliServer, find_agy_executable
from hitodama_agy.hivemind import HiveMindStore
from hitodama_agy.scheduler import RoutineScheduler
from hitodama_agy.stt import LocalWhisperSTT, resolve_system_mic_index
from hitodama_agy.ui.island import KitodamaIsland
from hitodama_agy.ui.overlay import crop_screenshot
from hitodama_agy.ui.tabs.device_media import collect_device_media
from hitodama_agy.ui.theme import PURE_BLACK, KitodamaSettings


def test_find_agy_and_validation() -> None:
    exe = find_agy_executable()
    assert Path(exe).exists()

    with pytest.raises(ValueError, match="Unknown app"):
        pc_actions.launch_app("nonexistent_app_xyz")

    with pytest.raises(ValueError, match="Mode must be one of"):
        pc_actions.set_thermal_mode("invalid")


def test_crop_screenshot(tmp_path: Path) -> None:
    img = Image.new("RGB", (400, 300), color=(20, 30, 40))
    out = crop_screenshot(img, (50, 40, 250, 190), output_dir=tmp_path)
    assert out.exists()
    with Image.open(out) as cropped:
        assert cropped.size == (200, 150)


def test_scheduler_parse_and_reload(tmp_path: Path) -> None:
    store = HiveMindStore(base_dir=tmp_path)
    store.add_routine("Daily Code", "09:30", "app", "vscode")
    store.add_routine("Bad Cron", "not-a-schedule", "app", "vscode")
    sched = RoutineScheduler(store=store)
    sched.start()
    try:
        assert sched.reload() == 1
    finally:
        sched.stop()


def test_kitodama_settings_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "kitodama_settings.json"
    s = KitodamaSettings(pinned=True, island_x=450, island_y=12, personality="True Chad")
    s.save(cfg_path)
    loaded = KitodamaSettings.load(cfg_path)
    assert loaded.pinned is True
    assert loaded.island_x == 450
    assert loaded.island_y == 12
    assert loaded.personality == "True Chad"


def test_island_offscreen_ui(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    store = HiveMindStore(base_dir=tmp_path)
    store.add_todo("Verify Kitodama UI")
    settings = KitodamaSettings(island_x=640, island_y=0)
    island = KitodamaIsland(store=store, settings=settings)
    assert PURE_BLACK in island.shell.styleSheet()
    assert island.pill_title.text() == "Kitodama"

    island.show()
    island.set_expanded(True)
    app.processEvents()
    assert island.panel.isVisible() is True
    assert island.tabs_stack.count() == 9

    for tab_idx in range(9):
        island.select_tab(tab_idx)
        app.processEvents()
        assert island.tabs_stack.currentIndex() == tab_idx

    assert island.today_tab.td_count_lbl.text() == "0/1"
    island.today_tab._set_pomodoro(10)
    assert island.today_tab.pomo_readout.text() == "0 h   10 min"

    from PySide6.QtCore import QPoint

    assert island._cursor_near_edge(QPoint(640, 3)) is True
    assert island._cursor_near_edge(QPoint(640, 500)) is False
    island._edge_hidden = True
    assert island._cursor_near_edge(QPoint(640, 3)) is True
    assert island._cursor_near_edge(QPoint(640, 20)) is False

    island.set_voice_listening(True)
    assert island.btn_voice_mode.isChecked() is True
    assert "Stop Voice" in island.btn_voice_mode.text()
    island.set_voice_listening(False)
    assert island.btn_voice_mode.isChecked() is False

    island.set_mode("cool", trigger_system=False)
    assert island.settings.active_mode == "cool"
    assert island.status_label.text() == "Cool Mode"
    island.set_mode("game", trigger_system=False)
    assert island.settings.active_mode == "game"
    assert island.status_label.text() == "Game Mode"
    island.set_mode("balanced", trigger_system=False)
    assert island.settings.active_mode == "balanced"

    island.close()
    del app


def test_stt_cpu_fallback_and_transcribe() -> None:
    """Verify system mic selection and faster-whisper CPU transcription without CUDA errors."""
    import numpy as np

    mic_idx = resolve_system_mic_index()
    assert mic_idx is None or mic_idx >= 0
    stt = LocalWhisperSTT(model_size="tiny.en")
    model = stt._ensure_model()
    assert model is not None
    silence = np.zeros(16000, dtype=np.float32)
    segments, _ = model.transcribe(silence, vad_filter=True, beam_size=1)
    assert isinstance(list(segments), list)


def test_device_media_snapshot() -> None:
    snap = collect_device_media()
    assert isinstance(snap.audio_name, str) and len(snap.audio_name) > 0
    assert isinstance(snap.wifi_ssid, str)


def test_agy_cli_server_headless_roundtrip(tmp_path: Path) -> None:
    """Verify the isolated agy server answers using Gemini 4 Hydrogen and saves to Hive Mind."""
    store = HiveMindStore(base_dir=tmp_path)
    srv = AgyCliServer(store=store)
    reply = srv.ask("Reply with exactly one word: PONG", save_kind="note")
    assert "PONG" in reply.upper()
    hits = store.search_memory("PONG")
    assert len(hits) >= 1
