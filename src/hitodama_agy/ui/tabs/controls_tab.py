"""Controls tab for Kitodama Control Centre (tiles, volume slider, GSMTC media bar)."""

from __future__ import annotations

import contextlib
import ctypes
import os
import subprocess
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy.ui.tabs.device_media import (
    DeviceMediaSnapshot,
    collect_device_media,
    control_media_session,
    set_dark_mode,
)
from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    GOLD_ACCENT,
    GOLD_INK,
    MEDIA_BLUE,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
    TILE_HOVER,
    make_vector_icon,
)

_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF


def _send_vk(vk: int) -> None:
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)
    except Exception:
        pass


def _run_ps_async(script: str) -> None:
    def _worker() -> None:
        with contextlib.suppress(Exception):
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True,
                timeout=8,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

    threading.Thread(target=_worker, daemon=True).start()


def _set_windows_volume_percent(pct: int) -> None:
    """Set master volume smoothly via Windows Shell / CoreAudio SendKeys step or PowerShell."""
    clamped = max(0, min(100, pct))
    ps = (
        "$w = New-Object -ComObject WScript.Shell; "
        "$steps = [math]::Round(" + str(clamped) + " / 2); "
        "1..50 | ForEach-Object { $w.SendKeys([char]174) }; "
        "if ($steps -gt 0) { 1..$steps | ForEach-Object { $w.SendKeys([char]175) } }"
    )
    _run_ps_async(ps)


class ControlTile(QPushButton):
    """Rounded Kitodama control tile with crisp monochrome vector glyph."""

    def __init__(self, icon_name: str, title: str, subtitle: str, active: bool = False) -> None:
        super().__init__()
        self._icon_name = icon_name
        self._title = title
        self._subtitle = subtitle
        self._active = active
        self.setCheckable(True)
        self.setChecked(active)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(64)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)

        top = QHBoxLayout()
        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(18, 18)
        self.icon_lbl.setStyleSheet("background: transparent; border: none;")
        top.addWidget(self.icon_lbl)
        top.addStretch(1)
        lay.addLayout(top)

        self.title_lbl = QLabel(title)
        self.sub_lbl = QLabel(subtitle)
        lay.addWidget(self.title_lbl)
        lay.addWidget(self.sub_lbl)
        self.toggled.connect(self._apply_style)
        self._apply_style(active)

    def set_subtitle(self, text: str) -> None:
        self._subtitle = text
        self.sub_lbl.setText(text)

    def _apply_style(self, checked: bool) -> None:
        self._active = checked
        ink = GOLD_INK if checked else TEXT_PRIMARY
        self.icon_lbl.setPixmap(make_vector_icon(self._icon_name, ink, 16).pixmap(16, 16))
        if checked:
            self.setStyleSheet(
                f"""
                QPushButton {{
                    background: {GOLD_ACCENT};
                    border: 1px solid {GOLD_ACCENT};
                    border-radius: 16px;
                    text-align: left;
                }}
                """
            )
            self.title_lbl.setStyleSheet(
                f"font-size: 12px; font-weight: 700; color: {GOLD_INK}; background: transparent;"
            )
            self.sub_lbl.setStyleSheet(
                f"font-size: 11px; color: {GOLD_INK}; background: transparent;"
            )
        else:
            self.setStyleSheet(
                f"""
                QPushButton {{
                    background: {TILE_BG};
                    border: 1px solid {BORDER_SUBTLE};
                    border-radius: 16px;
                    text-align: left;
                }}
                QPushButton:hover {{
                    background: {TILE_HOVER};
                }}
                """
            )
            self.title_lbl.setStyleSheet(
                f"font-size: 12px; font-weight: 600; color: {TEXT_PRIMARY}; "
                "background: transparent;"
            )
            self.sub_lbl.setStyleSheet(
                f"font-size: 11px; color: {TEXT_MUTED}; background: transparent;"
            )


class _DeviceMediaBridge(QObject):
    updated = Signal(object)


class ControlsTab(QWidget):
    """Kitodama Controls tab: live device tiles, thermal & battery, volume slider, GSMTC media."""

    def __init__(
        self,
        on_thermal_mode: Callable[[str], object] | None = None,
        on_toggle_dnd: Callable[[bool], None] | None = None,
        on_kitodama_mode: Callable[[str], None] | None = None,
        dnd_enabled: bool = False,
        active_mode: str = "balanced",
    ) -> None:
        super().__init__()
        self.on_thermal_mode = on_thermal_mode
        self.on_toggle_dnd = on_toggle_dnd
        self.on_kitodama_mode = on_kitodama_mode
        self._playing = False
        self._polling = False
        self._audio_name = "Speakers"
        self._bridge = _DeviceMediaBridge()
        self._bridge.updated.connect(self._apply_snapshot)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # 3x2 Control Tiles
        grid = QGridLayout()
        grid.setSpacing(8)

        self.tile_wifi = ControlTile("wifi", "Wi-Fi", "Connected", active=True)
        self.tile_wifi.toggled.connect(self._on_wifi_toggled)

        self.tile_bt = ControlTile("bluetooth", "Bluetooth", "On", active=True)
        self.tile_bt.toggled.connect(self._on_bt_toggled)

        self.tile_audio = ControlTile("speaker", "Speakers", "Default Output", active=True)
        self.tile_audio.toggled.connect(self._on_audio_toggled)

        self.tile_dnd = ControlTile(
            "dnd", "Do Not Disturb", "On" if dnd_enabled else "Off", active=dnd_enabled
        )
        self.tile_dnd.toggled.connect(self._on_dnd_toggled)

        self.tile_night = ControlTile("night", "Night Light", "Off", active=False)
        self.tile_night.toggled.connect(self._on_night_toggled)

        self.tile_dark = ControlTile("theme", "Pure Black", "Kitodama", active=True)
        self.tile_dark.toggled.connect(self._on_dark_toggled)

        tiles = [
            self.tile_wifi,
            self.tile_bt,
            self.tile_audio,
            self.tile_dnd,
            self.tile_night,
            self.tile_dark,
        ]
        for idx, tile in enumerate(tiles):
            grid.addWidget(tile, idx // 3, idx % 3)
        root.addLayout(grid)

        # Dell G15 Thermal / Power Mode Strip
        if self.on_thermal_mode is not None:
            thermal_bar = QFrame()
            thermal_bar.setStyleSheet(
                f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 14px;"
            )
            t_lay = QHBoxLayout(thermal_bar)
            t_lay.setContentsMargins(12, 6, 12, 6)
            t_lay.setSpacing(6)
            t_lbl = QLabel("Thermal")
            t_lbl.setStyleSheet(
                f"color: {TEXT_MUTED}; font-size: 11px; font-weight: 600; border: none;"
            )
            self.battery_lbl = QLabel("")
            self.battery_lbl.setStyleSheet(
                f"color: {GOLD_ACCENT}; font-size: 11px; font-weight: 600; border: none;"
            )
            t_lay.addWidget(t_lbl)
            t_lay.addWidget(self.battery_lbl)
            t_lay.addStretch(1)

            self._thermal_btns: dict[str, QPushButton] = {}
            for mode, label in [
                ("quiet", "Quiet"),
                ("balanced", "Balanced"),
                ("performance", "Perf"),
                ("gmode", "G-Mode"),
            ]:
                btn = QPushButton(label)
                btn.setCheckable(True)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(self._thermal_btn_style(mode == "balanced"))
                if mode == "balanced":
                    btn.setChecked(True)
                btn.clicked.connect(lambda _c, m=mode: self._select_thermal(m))
                self._thermal_btns[mode] = btn
                t_lay.addWidget(btn)
            root.addWidget(thermal_bar)

        # Kitodama Modes Strip (Balanced · Cool · Focus · Game)
        modes_bar = QFrame()
        modes_bar.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 14px;"
        )
        km_lay = QHBoxLayout(modes_bar)
        km_lay.setContentsMargins(12, 6, 12, 6)
        km_lay.setSpacing(6)
        km_lbl = QLabel("Laptop Mode")
        km_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 11px; font-weight: 600; border: none;"
        )
        km_lay.addWidget(km_lbl)
        km_lay.addStretch(1)

        self._mode_btns: dict[str, QPushButton] = {}
        for m_key, m_label in [
            ("balanced", "Balanced"),
            ("cool", "Cool PC"),
            ("focus", "Focus"),
            ("game", "Game"),
        ]:
            btn = QPushButton(m_label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setChecked(m_key == active_mode)
            btn.setStyleSheet(self._thermal_btn_style(m_key == active_mode))
            btn.clicked.connect(lambda _c, k=m_key: self._select_kitodama_mode(k))
            self._mode_btns[m_key] = btn
            km_lay.addWidget(btn)
        root.addWidget(modes_bar)

        # Full-width Volume Card
        vol_card = QFrame()
        vol_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        v_lay = QVBoxLayout(vol_card)
        v_lay.setContentsMargins(14, 10, 14, 10)
        v_lay.setSpacing(6)

        v_head = QHBoxLayout()
        v_head.setSpacing(6)
        v_ic = QLabel()
        v_ic.setPixmap(make_vector_icon("volume", TEXT_PRIMARY, 14).pixmap(14, 14))
        v_ic.setStyleSheet("border: none;")
        v_title = QLabel("Volume")
        v_title.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 600; border: none;"
        )
        self.vol_pct_lbl = QLabel("75%")
        self.vol_pct_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 11px; font-weight: 600; border: none;"
        )
        v_head.addWidget(v_ic)
        v_head.addWidget(v_title)
        v_head.addStretch(1)
        v_head.addWidget(self.vol_pct_lbl)
        v_lay.addLayout(v_head)

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(75)
        self.vol_slider.setStyleSheet(
            f"""
            QSlider::groove:horizontal {{
                height: 8px;
                background: #242424;
                border-radius: 4px;
            }}
            QSlider::sub-page:horizontal {{
                background: {GOLD_ACCENT};
                border-radius: 4px;
            }}
            QSlider::handle:horizontal {{
                background: #FFFFFF;
                width: 14px;
                height: 14px;
                margin: -3px 0;
                border-radius: 7px;
            }}
            """
        )
        self.vol_slider.valueChanged.connect(lambda val: self.vol_pct_lbl.setText(f"{val}%"))
        self.vol_slider.sliderReleased.connect(
            lambda: _set_windows_volume_percent(self.vol_slider.value())
        )
        v_lay.addWidget(self.vol_slider)
        root.addWidget(vol_card)

        # Bottom Media Bar
        media_card = QFrame()
        media_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        m_lay = QHBoxLayout(media_card)
        m_lay.setContentsMargins(14, 10, 14, 10)
        m_lay.setSpacing(10)

        badge = QLabel()
        badge.setFixedSize(42, 42)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(make_vector_icon("music", MEDIA_BLUE, 18).pixmap(18, 18))
        badge.setStyleSheet(
            """
            background: rgba(164, 204, 242, 0.14);
            border: 1px solid rgba(164, 204, 242, 0.25);
            border-radius: 10px;
            """
        )
        self.media_thumb = badge
        m_lay.addWidget(badge)

        info = QVBoxLayout()
        info.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        self.media_title = QLabel("System Media")
        self.media_title.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 600; border: none;"
        )
        self.media_state_pill = QLabel("Idle")
        self.media_state_pill.setStyleSheet(
            f"background: #202020; color: {TEXT_MUTED}; border-radius: 7px; "
            f"padding: 1px 6px; font-size: 9px; font-weight: 700; border: none;"
        )
        title_row.addWidget(self.media_title, 1)
        title_row.addWidget(self.media_state_pill)
        self.media_sub = QLabel("Checking active media...")
        self.media_sub.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
        info.addLayout(title_row)
        info.addWidget(self.media_sub)
        m_lay.addLayout(info, 1)

        btn_style = f"""
            QPushButton {{
                background: #1F1F1F;
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 14px;
                font-size: 12px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background: #2C2C2C;
            }}
        """
        self.btn_prev = QPushButton("⏮")
        self.btn_prev.setFixedSize(30, 30)
        self.btn_prev.setStyleSheet(btn_style)
        self.btn_prev.clicked.connect(self._prev_media)

        self.btn_play = QPushButton("▶")
        self.btn_play.setFixedSize(34, 34)
        self.btn_play.setStyleSheet(
            f"""
            QPushButton {{
                background: {MEDIA_BLUE};
                color: #09131D;
                border: none;
                border-radius: 17px;
                font-size: 13px;
                font-weight: 800;
            }}
            QPushButton:hover {{ background: #BFE0FF; }}
            """
        )
        self.btn_play.clicked.connect(self._toggle_media_play)

        self.btn_next = QPushButton("⏭")
        self.btn_next.setFixedSize(30, 30)
        self.btn_next.setStyleSheet(btn_style)
        self.btn_next.clicked.connect(self._next_media)

        m_lay.addWidget(self.btn_prev)
        m_lay.addWidget(self.btn_play)
        m_lay.addWidget(self.btn_next)
        root.addWidget(media_card)
        root.addStretch(1)

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_if_visible)
        self._poll_timer.start(5000)
        self.refresh_async()

    @staticmethod
    def _thermal_btn_style(active: bool) -> str:
        if active:
            return (
                f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
                f"border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 700; }}"
            )
        return (
            f"QPushButton {{ background: #1D1D1D; color: {TEXT_MUTED}; border: none; "
            f"border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ color: {TEXT_PRIMARY}; background: #292929; }}"
        )

    def _select_kitodama_mode(self, mode: str) -> None:
        self.set_active_mode_pill(mode)
        if self.on_kitodama_mode is not None:
            self.on_kitodama_mode(mode)

    def set_active_mode_pill(self, mode: str) -> None:
        for k, btn in self._mode_btns.items():
            btn.setChecked(k == mode)
            btn.setStyleSheet(self._thermal_btn_style(k == mode))

    def _select_thermal(self, mode: str) -> None:
        for k, btn in self._thermal_btns.items():
            btn.setChecked(k == mode)
            btn.setStyleSheet(self._thermal_btn_style(k == mode))
        if self.on_thermal_mode is not None:
            threading.Thread(
                target=lambda: self.on_thermal_mode and self.on_thermal_mode(mode),
                daemon=True,
            ).start()

    def _on_wifi_toggled(self, on: bool) -> None:
        self.tile_wifi.set_subtitle("Connected" if on else "Opened Settings")
        if not on:
            with contextlib.suppress(Exception):
                os.startfile("ms-settings:network-wifi")

    def _on_bt_toggled(self, on: bool) -> None:
        self.tile_bt.set_subtitle("On" if on else "Opened Settings")
        if not on:
            with contextlib.suppress(Exception):
                os.startfile("ms-settings:bluetooth")

    def _on_audio_toggled(self, on: bool) -> None:
        _send_vk(_VK_VOLUME_MUTE)
        self.tile_audio.set_subtitle(self._audio_name if on else "Muted")

    def _on_dnd_toggled(self, on: bool) -> None:
        self.tile_dnd.set_subtitle("On" if on else "Off")
        if self.on_toggle_dnd is not None:
            self.on_toggle_dnd(on)

    def _on_night_toggled(self, on: bool) -> None:
        self.tile_night.set_subtitle("Opened" if on else "Off")
        with contextlib.suppress(Exception):
            os.startfile("ms-settings:nightlight")

    def _on_dark_toggled(self, on: bool) -> None:
        self.tile_dark.set_subtitle("Dark" if on else "Light")
        set_dark_mode(on)

    def _prev_media(self) -> None:
        threading.Thread(target=lambda: control_media_session("prev"), daemon=True).start()
        _send_vk(_VK_MEDIA_PREV_TRACK)
        QTimer.singleShot(500, self.refresh_async)

    def _next_media(self) -> None:
        threading.Thread(target=lambda: control_media_session("next"), daemon=True).start()
        _send_vk(_VK_MEDIA_NEXT_TRACK)
        QTimer.singleShot(500, self.refresh_async)

    def _toggle_media_play(self) -> None:
        threading.Thread(target=lambda: control_media_session("play_pause"), daemon=True).start()
        self._playing = not self._playing
        self.btn_play.setText("❚❚" if self._playing else "▶")
        QTimer.singleShot(500, self.refresh_async)

    def _poll_if_visible(self) -> None:
        if self.isVisible():
            self.refresh_async()

    def refresh_async(self) -> None:
        if self._polling:
            return
        self._polling = True

        def _worker() -> None:
            try:
                snap = collect_device_media()
                self._bridge.updated.emit(snap)
            finally:
                self._polling = False

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_snapshot(self, snap: DeviceMediaSnapshot) -> None:
        # Wi-Fi
        self.tile_wifi.blockSignals(True)
        self.tile_wifi.setChecked(snap.wifi_connected)
        self.tile_wifi._apply_style(snap.wifi_connected)
        self.tile_wifi.blockSignals(False)
        wifi_sub = (
            f"{snap.wifi_ssid[:14]} · {snap.wifi_signal}"
            if snap.wifi_connected and snap.wifi_signal
            else snap.wifi_ssid[:18]
        )
        self.tile_wifi.set_subtitle(wifi_sub)

        # Bluetooth
        self.tile_bt.blockSignals(True)
        self.tile_bt.setChecked(snap.bt_on)
        self.tile_bt._apply_style(snap.bt_on)
        self.tile_bt.blockSignals(False)
        self.tile_bt.set_subtitle(snap.bt_label)

        # Audio Device
        self._audio_name = snap.audio_name
        if self.tile_audio.isChecked():
            self.tile_audio.set_subtitle(snap.audio_name)

        # Dark Mode
        self.tile_dark.blockSignals(True)
        self.tile_dark.setChecked(snap.dark_mode)
        self.tile_dark._apply_style(snap.dark_mode)
        self.tile_dark.blockSignals(False)
        self.tile_dark.set_subtitle("Dark" if snap.dark_mode else "Light")

        # Battery
        if hasattr(self, "battery_lbl") and snap.battery_pct is not None:
            plug = "AC" if snap.battery_plugged else "Bat"
            self.battery_lbl.setText(f"· {plug} {snap.battery_pct}%")

        # GSMTC System Media + Real Thumbnail Glimpse
        self.media_title.setText(snap.media_title[:36])
        self.media_sub.setText(snap.media_artist[:44])
        self._playing = snap.media_playing
        self.btn_play.setText("❚❚" if self._playing else "▶")
        if snap.media_title != "Nothing Playing":
            pill_bg = "rgba(163, 201, 125, 0.22)" if self._playing else "#202020"
            pill_fg = "#A3C97D" if self._playing else TEXT_MUTED
            self.media_state_pill.setText("Playing" if self._playing else "Paused")
            self.media_state_pill.setStyleSheet(
                f"background: {pill_bg}; color: {pill_fg}; border-radius: 7px; "
                "padding: 1px 6px; font-size: 9px; font-weight: 700; border: none;"
            )
        else:
            self.media_state_pill.setText("Idle")
            self.media_state_pill.setStyleSheet(
                f"background: #202020; color: {TEXT_MUTED}; border-radius: 7px; "
                "padding: 1px 6px; font-size: 9px; font-weight: 700; border: none;"
            )

        if snap.media_thumb_path:
            raw_pix = QPixmap(snap.media_thumb_path)
            if not raw_pix.isNull():
                rounded = QPixmap(42, 42)
                rounded.fill(Qt.GlobalColor.transparent)
                painter = QPainter(rounded)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                clip = QPainterPath()
                clip.addRoundedRect(0, 0, 42, 42, 10, 10)
                painter.setClipPath(clip)
                scaled = raw_pix.scaled(
                    42,
                    42,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(0, 0, scaled)
                painter.end()
                self.media_thumb.setPixmap(rounded)
                return
        self.media_thumb.setPixmap(make_vector_icon("music", MEDIA_BLUE, 18).pixmap(18, 18))
