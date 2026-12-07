"""Hitodama-style top-center Dynamic Island, Control Centre, and response view."""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPaintEvent, QWheelEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy import pc_actions
from hitodama_agy.hivemind import HiveMindStore

INK_BG = "#0B0D14"
CARD_BG = "#121622"
BORDER_COLOR = "#232836"
CREAM_TEXT = "#F3EDDF"
MUTED_TEXT = "#8E96AA"
SOUL_ACCENT = "#8CD8FF"


class SoulOrb(QWidget):
    """Minimal glowing Hitodama soul orb indicator."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self._active = False

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        core = QColor("#8CD8FF" if self._active else "#5FC6E6")
        halo = QColor("#8CD8FF")
        halo.setAlpha(95 if self._active else 45)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(1, 1, 12, 12)
        painter.setBrush(core)
        painter.drawEllipse(3, 3, 8, 8)


class HitodamaIsland(QWidget):
    """Top-center Dynamic Island pill expanding on scroll/click into Control Centre."""

    submit_prompt = Signal(str)
    request_circle = Signal()
    request_dictate = Signal()
    request_voice_command = Signal()

    def __init__(
        self,
        store: HiveMindStore,
        on_thermal_mode: Callable[[str], object] | None = None,
    ) -> None:
        super().__init__()
        self.store = store
        self.on_thermal_mode = on_thermal_mode
        self._expanded = False
        self._collapsed_size = (210, 34)
        self._expanded_size = (520, 390)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 6)

        self.shell = QFrame()
        self.shell.setObjectName("IslandShell")
        self.shell.setStyleSheet(
            f"""
            #IslandShell {{
                background-color: {INK_BG};
                border: 1px solid {BORDER_COLOR};
                border-radius: 17px;
            }}
            QLabel {{
                color: {CREAM_TEXT};
                font-family: 'Segoe UI';
            }}
            QLineEdit {{
                background-color: {CARD_BG};
                color: {CREAM_TEXT};
                border: 1px solid {BORDER_COLOR};
                border-radius: 8px;
                padding: 6px 10px;
                font-size: 12px;
            }}
            QPushButton {{
                background-color: {CARD_BG};
                color: {CREAM_TEXT};
                border: 1px solid {BORDER_COLOR};
                border-radius: 8px;
                padding: 5px 9px;
                font-size: 11px;
            }}
            QPushButton:hover {{
                border-color: {SOUL_ACCENT};
            }}
            QCheckBox {{
                color: {CREAM_TEXT};
                font-size: 11px;
                spacing: 6px;
            }}
            """
        )
        root.addWidget(self.shell)

        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(12, 6, 12, 8)
        shell_layout.setSpacing(8)

        # Compact header pill
        header = QHBoxLayout()
        header.setSpacing(8)
        self.orb = SoulOrb()
        self.status_label = QLabel("人魂  Hitodama")
        self.status_label.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {CREAM_TEXT};")
        self.hint_label = QLabel("Scroll ↓")
        self.hint_label.setStyleSheet(f"font-size: 10px; color: {MUTED_TEXT};")
        header.addWidget(self.orb)
        header.addWidget(self.status_label, 1)
        header.addWidget(self.hint_label)
        shell_layout.addLayout(header)

        # Expandable Control Centre + Response body
        self.body = QWidget()
        self.body.setVisible(False)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 4, 0, 0)
        body_layout.setSpacing(8)

        # Prompt bar
        prompt_row = QHBoxLayout()
        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Command Antigravity CLI (Hydrogen)...")
        self.prompt_input.returnPressed.connect(self._on_submit)
        btn_circle = QPushButton("Circle")
        btn_circle.clicked.connect(self.request_circle.emit)
        btn_mic = QPushButton("Talk")
        btn_mic.clicked.connect(self.request_voice_command.emit)
        btn_dict = QPushButton("Dictate")
        btn_dict.clicked.connect(self.request_dictate.emit)
        prompt_row.addWidget(self.prompt_input, 1)
        prompt_row.addWidget(btn_circle)
        prompt_row.addWidget(btn_mic)
        prompt_row.addWidget(btn_dict)
        body_layout.addLayout(prompt_row)

        # Response area
        self.response_box = QLabel("Ready on isolated agy server.")
        self.response_box.setWordWrap(True)
        self.response_box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.response_box.setStyleSheet(
            f"background-color: {CARD_BG}; border: 1px solid {BORDER_COLOR}; "
            f"border-radius: 8px; padding: 8px; font-size: 12px; color: {CREAM_TEXT};"
        )
        resp_scroll = QScrollArea()
        resp_scroll.setWidgetResizable(True)
        resp_scroll.setFixedHeight(96)
        resp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        resp_scroll.setStyleSheet("background: transparent; border: none;")
        resp_scroll.viewport().setStyleSheet("background: transparent;")
        resp_scroll.setWidget(self.response_box)
        body_layout.addWidget(resp_scroll)

        # Control Centre: Quick Apps + Media + Thermal
        ctrl_grid = QGridLayout()
        ctrl_grid.setSpacing(6)
        quick_apps: list[tuple[str, Callable[[], object]]] = [
            ("YouTube", lambda: pc_actions.launch_app("youtube")),
            ("Discord", lambda: pc_actions.launch_app("discord")),
            ("Apple Music", lambda: pc_actions.launch_app("apple_music")),
            ("Brave", lambda: pc_actions.launch_app("brave")),
            ("Antigravity", lambda: pc_actions.launch_app("antigravity")),
            ("VS Code", lambda: pc_actions.launch_app("vscode")),
        ]
        for idx, (label, app_fn) in enumerate(quick_apps):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, cb=app_fn: cb())
            ctrl_grid.addWidget(b, 0, idx)

        media_modes: list[tuple[str, Callable[[], object]]] = [
            ("Prev", lambda: self._send_media("prev")),
            ("Play/Pause", lambda: self._send_media("playpause")),
            ("Next", lambda: self._send_media("next")),
            ("Quiet", lambda: self._trigger_mode("quiet")),
            ("Balanced", lambda: self._trigger_mode("balanced")),
            ("G-Mode", lambda: self._trigger_mode("gmode")),
        ]
        for idx, (label, mode_fn) in enumerate(media_modes):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, cb=mode_fn: cb())
            ctrl_grid.addWidget(b, 1, idx)
        body_layout.addLayout(ctrl_grid)

        # To-Do list preview
        self.todo_header = QLabel("TO-DO LIST")
        self.todo_header.setFixedHeight(16)
        self.todo_header.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {MUTED_TEXT};")
        body_layout.addWidget(self.todo_header)

        self.todo_host = QWidget()
        self.todo_container = QVBoxLayout(self.todo_host)
        self.todo_container.setContentsMargins(0, 0, 0, 0)
        self.todo_container.setSpacing(4)
        body_layout.addWidget(self.todo_host)
        body_layout.addStretch(1)

        footer = QHBoxLayout()
        btn_collapse = QPushButton("Collapse ↑")
        btn_collapse.clicked.connect(lambda: self.set_expanded(False))
        footer.addStretch(1)
        footer.addWidget(btn_collapse)
        body_layout.addLayout(footer)

        shell_layout.addWidget(self.body)

        self._anim = QPropertyAnimation(self, b"geometry")
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._apply_geometry(expanded=False, animate=False)
        self.refresh_todos()

    @staticmethod
    def _send_media(cmd: str) -> None:
        vk_map = {"playpause": 0xB3, "next": 0xB0, "prev": 0xB1}
        vk = vk_map.get(cmd, 0xB3)
        ps = (
            '$sig="[DllImport(\\"user32.dll\\")] public static extern void '
            'keybd_event(byte bVk,byte bScan,uint dwFlags,UIntPtr dwExtraInfo);"; '
            "$t=Add-Type -MemberDefinition $sig -Name 'MK' -PassThru; "
            f"$t::keybd_event({vk},0,0,[UIntPtr]::Zero); "
            f"$t::keybd_event({vk},0,2,[UIntPtr]::Zero)"
        )
        subprocess.Popen(["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps])

    def _trigger_mode(self, mode: str) -> None:
        if self.on_thermal_mode is not None:
            self.on_thermal_mode(mode)
        else:
            pc_actions.set_thermal_mode(mode)

    def _on_submit(self) -> None:
        text = self.prompt_input.text().strip()
        if text:
            self.prompt_input.clear()
            self.submit_prompt.emit(text)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta < 0 and not self._expanded:
            self.set_expanded(True)
        elif delta > 0 and self._expanded:
            self.set_expanded(False)

    def mousePressEvent(self, event: object) -> None:
        del event
        if not self._expanded:
            self.set_expanded(True)

    def _target_rect(self, expanded: bool) -> QRect:
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        w, h = self._expanded_size if expanded else self._collapsed_size
        x = geo.left() + (geo.width() - w) // 2
        y = geo.top() + 8
        return QRect(x, y, w, h)

    def _apply_geometry(self, expanded: bool, animate: bool) -> None:
        target = self._target_rect(expanded)
        if not animate:
            self.setGeometry(target)
            return
        self._anim.stop()
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(target)
        self._anim.start()

    def set_expanded(self, expanded: bool) -> None:
        """Expand or collapse the Dynamic Island."""
        self._expanded = expanded
        self.body.setVisible(expanded)
        self.hint_label.setText("Scroll ↑" if expanded else "Scroll ↓")
        if expanded:
            self.refresh_todos()
            self.activateWindow()
            self.prompt_input.setFocus()
        self._apply_geometry(expanded=expanded, animate=True)

    def set_busy(self, busy: bool, status: str) -> None:
        """Update the orb glow and status label."""
        self.orb.set_active(busy)
        self.status_label.setText(status)

    def show_response(self, text: str) -> None:
        """Display response text inside the expanded Island."""
        self.response_box.setText(text)
        if not self._expanded:
            self.set_expanded(True)

    def append_chunk(self, chunk: str) -> None:
        """Append streamed response tokens to the Island response box."""
        cur = self.response_box.text()
        if cur in {"Ready on isolated agy server.", "Thinking..."}:
            cur = ""
        self.response_box.setText(cur + chunk)

    def refresh_todos(self) -> None:
        """Reload to-do items from HiveMindStore into the Control Centre."""
        while self.todo_container.count():
            child = self.todo_container.takeAt(0)
            if child is not None:
                widget = child.widget()
                if widget is not None:
                    widget.setParent(None)
                    widget.deleteLater()

        all_items = self.store.list_todos(include_done=True)
        done_count = sum(1 for item in all_items if item.done)
        self.todo_header.setText(f"TO-DO LIST  {done_count} / {len(all_items)}")

        open_items = [item for item in all_items if not item.done][:4]
        if not open_items:
            empty = QLabel("No pending tasks.")
            empty.setStyleSheet(f"font-size: 11px; color: {MUTED_TEXT};")
            self.todo_container.addWidget(empty)
            return

        for item in open_items:
            cb = QCheckBox(item.title)
            cb.toggled.connect(lambda checked, tid=item.id: self._complete_todo(checked, tid))
            self.todo_container.addWidget(cb)

    def _complete_todo(self, checked: bool, todo_id: str) -> None:
        if checked:
            self.store.complete_todo(todo_id)
            self.refresh_todos()
