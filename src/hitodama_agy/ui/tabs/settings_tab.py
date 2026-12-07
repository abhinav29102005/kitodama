"""Settings / Shape your Kitodama Loadout tab."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy.agy_server import find_agy_executable
from hitodama_agy.hivemind import HiveMindStore
from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    GOLD_ACCENT,
    GOLD_INK,
    SOUL_CYAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
    TILE_SUB_BG,
    KitodamaSettings,
)


class _AuthBridge(QObject):
    status_ready = Signal(str)


class SettingsTab(QWidget):
    """Shape your Kitodama Loadout & Settings view."""

    def __init__(
        self,
        store: HiveMindStore,
        settings: KitodamaSettings,
        on_settings_saved: Callable[[KitodamaSettings], None] | None = None,
        on_reset_position: Callable[[], None] | None = None,
        on_back: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.store = store
        self.settings = settings
        self._on_saved = on_settings_saved
        self._on_reset_pos = on_reset_position
        self._on_back = on_back
        self._auth_bridge = _AuthBridge()
        self._auth_bridge.status_ready.connect(self._on_auth_status)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("Shape your Kitodama · Loadout")
        title.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700;")
        hdr.addWidget(title)
        hdr.addStretch(1)

        if self._on_back is not None:
            btn_back = QPushButton("← Back to Tabs")
            btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_back.setStyleSheet(
                f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
                f"border-radius: 10px; padding: 4px 10px; font-size: 11px; font-weight: 600; }}"
            )
            btn_back.clicked.connect(self._on_back)
            hdr.addWidget(btn_back)
        root.addLayout(hdr)

        # Loadout 4-node display card
        loadout = QFrame()
        loadout.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        l_grid = QGridLayout(loadout)
        l_grid.setContentsMargins(14, 12, 14, 12)
        l_grid.setSpacing(8)

        nodes = [
            ("Soul", "Kitodama 人魂", SOUL_CYAN),
            ("Model", self.settings.model, GOLD_ACCENT),
            ("Personality", self.settings.personality, "#A3C97D"),
            ("Dictation", f"Whisper {self.settings.whisper_model}", "#D3A6ED"),
        ]
        self._node_vals: dict[str, QLabel] = {}
        for idx, (k, v, col) in enumerate(nodes):
            box = QFrame()
            box.setStyleSheet(
                f"background: {TILE_SUB_BG}; border: 1px solid {BORDER_SUBTLE}; "
                "border-radius: 12px;"
            )
            b_lay = QVBoxLayout(box)
            b_lay.setContentsMargins(10, 8, 10, 8)
            b_lay.setSpacing(1)
            kl = QLabel(k.upper())
            kl.setStyleSheet(f"color: {col}; font-size: 9px; font-weight: 700; border: none;")
            vl = QLabel(v)
            vl.setStyleSheet(
                f"color: {TEXT_PRIMARY}; font-size: 11px; font-weight: 600; border: none;"
            )
            b_lay.addWidget(kl)
            b_lay.addWidget(vl)
            self._node_vals[k] = vl
            l_grid.addWidget(box, idx // 2, idx % 2)
        root.addWidget(loadout)

        # Configuration selectors
        cfg = QFrame()
        cfg.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        c_lay = QGridLayout(cfg)
        c_lay.setContentsMargins(14, 12, 14, 12)
        c_lay.setSpacing(8)

        combo_style = f"""
            QComboBox {{
                background: {TILE_SUB_BG};
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 9px;
                padding: 4px 8px;
                font-size: 11px;
            }}
        """

        c_lay.addWidget(self._muted_lbl("Isolated agy Model"), 0, 0)
        self.model_combo = QComboBox()
        self.model_combo.addItems(
            ["gemini-4-hydrogen-high", "gemini-4-hydrogen-low", "gemini-2.5-pro"]
        )
        self.model_combo.setCurrentText(self.settings.model)
        self.model_combo.setStyleSheet(combo_style)
        c_lay.addWidget(self.model_combo, 0, 1)

        c_lay.addWidget(self._muted_lbl("Personality"), 1, 0)
        self.pers_combo = QComboBox()
        self.pers_combo.addItems(["Direct", "True Chad", "Concise Technical", "Calm Companion"])
        self.pers_combo.setCurrentText(self.settings.personality)
        self.pers_combo.setStyleSheet(combo_style)
        c_lay.addWidget(self.pers_combo, 1, 1)

        c_lay.addWidget(self._muted_lbl("Whisper STT"), 2, 0)
        self.stt_combo = QComboBox()
        self.stt_combo.addItems(["base.en", "small.en", "tiny.en"])
        self.stt_combo.setCurrentText(self.settings.whisper_model)
        self.stt_combo.setStyleSheet(combo_style)
        c_lay.addWidget(self.stt_combo, 2, 1)

        root.addWidget(cfg)

        # Antigravity CLI Account Card
        auth_card = QFrame()
        auth_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        a_lay = QHBoxLayout(auth_card)
        a_lay.setContentsMargins(14, 10, 14, 10)
        a_lay.setSpacing(8)
        self.auth_status_lbl = QLabel("Antigravity CLI: Checking login...")
        self.auth_status_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 11px; border: none;")
        btn_check_auth = QPushButton("Check Quota")
        btn_check_auth.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_check_auth.setStyleSheet(
            f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
            f"border-radius: 9px; padding: 4px 10px; font-size: 11px; }}"
        )
        btn_check_auth.clicked.connect(self.refresh_auth_status)

        btn_login = QPushButton("Login / Switch")
        btn_login.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_login.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 9px; padding: 4px 10px; font-size: 11px; font-weight: 700; }}"
        )
        btn_login.clicked.connect(self._launch_agy_login)
        a_lay.addWidget(self.auth_status_lbl, 1)
        a_lay.addWidget(btn_check_auth)
        a_lay.addWidget(btn_login)
        root.addWidget(auth_card)
        self.refresh_auth_status()

        # Hotkeys + Actions footer
        foot = QHBoxLayout()
        foot.setSpacing(8)
        hk = QLabel(
            "Circle: Ctrl+Shift+Space  ·  Dictate: Ctrl+Alt+Space  ·  Voice: Alt+Shift+Space"
        )
        hk.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px;")
        foot.addWidget(hk, 1)

        if self._on_reset_pos is not None:
            btn_center = QPushButton("Re-center Top")
            btn_center.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_center.setStyleSheet(
                f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
                f"border-radius: 9px; padding: 5px 10px; font-size: 11px; }}"
            )
            btn_center.clicked.connect(self._on_reset_pos)
            foot.addWidget(btn_center)

        btn_save = QPushButton("Save Loadout")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 9px; padding: 5px 14px; font-size: 11px; font-weight: 700; }}"
        )
        btn_save.clicked.connect(self._save)
        foot.addWidget(btn_save)
        root.addLayout(foot)
        root.addStretch(1)

    @staticmethod
    def _muted_lbl(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
        return lbl

    def refresh_auth_status(self) -> None:
        """Check Antigravity CLI login/quota silently in background."""

        def _worker() -> None:
            try:
                agy = find_agy_executable()
                res = subprocess.run(
                    [agy, "usage"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if res.returncode == 0 and res.stdout.strip():
                    lines = [ln.strip().replace("\t", " · ") for ln in res.stdout.splitlines()]
                    summary = " | ".join(lines[:2])[:72]
                    self._auth_bridge.status_ready.emit(f"Antigravity Signed In · {summary}")
                else:
                    self._auth_bridge.status_ready.emit(
                        "Antigravity: Not signed in (click Login / Switch)"
                    )
            except Exception as exc:
                self._auth_bridge.status_ready.emit(f"Antigravity CLI: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_auth_status(self, text: str) -> None:
        self.auth_status_lbl.setText(text)

    def _launch_agy_login(self) -> None:
        try:
            agy = find_agy_executable()
            subprocess.Popen(["cmd.exe", "/k", agy], close_fds=True)
            self.auth_status_lbl.setText("Opened Antigravity CLI terminal for login...")
        except Exception as exc:
            self.auth_status_lbl.setText(f"Could not launch agy: {exc}")

    def _save(self) -> None:
        self.settings.model = self.model_combo.currentText()
        self.settings.personality = self.pers_combo.currentText()
        self.settings.whisper_model = self.stt_combo.currentText()
        self.settings.save()
        self._node_vals["Model"].setText(self.settings.model)
        self._node_vals["Personality"].setText(self.settings.personality)
        self._node_vals["Dictation"].setText(f"Whisper {self.settings.whisper_model}")
        if self._on_saved is not None:
            self._on_saved(self.settings)
