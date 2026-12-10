"""Kitodama top-anchored movable pure-black Dynamic Island & 8-tab Control Centre."""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QEnterEvent,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy import pc_actions
from hitodama_agy.hivemind import HiveMindStore
from hitodama_agy.ui.tabs import (
    AppsTab,
    ClipboardTab,
    ControlsTab,
    PowerTab,
    SettingsTab,
    ShelfTab,
    StatsTab,
    TodayTab,
    WallpaperTab,
)
from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    COOL_BG,
    COOL_CYAN,
    GOLD_ACCENT,
    GOLD_BG,
    GOLD_INK,
    PURE_BLACK,
    SOUL_CYAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
    TILE_SUB_BG,
    KitodamaSettings,
    make_vector_icon,
)

TAB_NAMES = [
    "Controls",
    "Today",
    "Stats",
    "Clipboard",
    "Shelf",
    "Apps",
    "Wallpaper",
    "Power",
]


class SoulOrb(QWidget):
    """Minimal glowing Kitodama soul orb indicator with optional breathing pulse."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._active = False
        self._mode = "balanced"
        self._phase = 0

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def step_pulse(self) -> None:
        self._phase = (self._phase + 1) % 20
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mode_colors = {
            "cool": COOL_CYAN,
            "focus": "#A3C97D",
            "game": "#E06C75",
        }
        accent = mode_colors.get(self._mode, SOUL_CYAN)
        is_special = self._mode != "balanced"
        core = QColor(accent if (self._active or is_special) else "#62C9ED")
        halo = QColor(accent)
        pulse = abs(10 - self._phase) / 10.0 if is_special else 0.5
        alpha = int(120 if self._active else (60 + 95 * pulse if is_special else 48))
        halo.setAlpha(alpha)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(1, 1, 14, 14)
        painter.setBrush(core)
        painter.drawEllipse(4, 4, 8, 8)
        painter.end()


class KitodamaIsland(QWidget):
    """Movable pure-black top notch & 8-tab Control Centre for Kitodama."""

    submit_prompt = Signal(str)
    request_circle = Signal()
    request_dictate = Signal()
    request_voice_command = Signal()
    settings_changed = Signal(object)

    def __init__(
        self,
        store: HiveMindStore,
        on_thermal_mode: Callable[[str], object] | None = None,
        settings: KitodamaSettings | None = None,
    ) -> None:
        super().__init__()
        self.store = store
        self.on_thermal_mode = on_thermal_mode
        self.settings = settings or KitodamaSettings.load()
        self._expanded = False
        self._collapsed_size = (232, 32)
        self._expanded_size = (700, 448)
        self._drag_offset: QPoint | None = None
        self._drag_moved = False
        self._current_tab_idx = 0
        self._busy = False
        self._voice_mode_active = False
        self._edge_hidden = False

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(350)
        self._leave_timer.timeout.connect(self._maybe_minimize_on_leave)

        self._edge_hide_timer = QTimer(self)
        self._edge_hide_timer.setSingleShot(True)
        self._edge_hide_timer.setInterval(900)
        self._edge_hide_timer.timeout.connect(self._hide_to_edge)

        self._proximity_timer = QTimer(self)
        self._proximity_timer.setInterval(120)
        self._proximity_timer.timeout.connect(self._check_edge_proximity)
        self._proximity_timer.start()

        self._cool_pulse_timer = QTimer(self)
        self._cool_pulse_timer.setInterval(90)
        self._cool_pulse_timer.timeout.connect(self._step_cool_pulse)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 4)
        root.setSpacing(0)

        self.shell = QFrame()
        self.shell.setObjectName("KitodamaShell")
        self._apply_shell_style(self.settings.active_mode)
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(14, 6, 14, 10)
        shell_layout.setSpacing(8)

        # ── Collapsed Notch Pill Row ──────────────────────────────────────
        self.pill_bar = QWidget()
        self.pill_bar.setFixedHeight(22)
        pill_row = QHBoxLayout(self.pill_bar)
        pill_row.setContentsMargins(2, 0, 2, 0)
        pill_row.setSpacing(8)

        self.orb = SoulOrb()
        self.pill_title = QLabel("Kitodama")
        self.pill_title.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {TEXT_PRIMARY};")
        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet(f"font-size: 11px; color: {TEXT_MUTED};")
        self.scroll_hint = QLabel("Scroll ↓")
        self.scroll_hint.setStyleSheet(f"font-size: 10px; font-weight: 600; color: {GOLD_ACCENT};")

        pill_row.addWidget(self.orb)
        pill_row.addWidget(self.pill_title)
        pill_row.addWidget(self.status_label, 1)
        pill_row.addWidget(self.scroll_hint)
        shell_layout.addWidget(self.pill_bar)

        # ── Expanded Control Centre Container ─────────────────────────────
        self.panel = QWidget()
        self.panel.setStyleSheet("background: transparent;")
        panel_lay = QVBoxLayout(self.panel)
        panel_lay.setContentsMargins(0, 0, 0, 0)
        panel_lay.setSpacing(8)

        # Top Bar: Settings Pencil | 8 Tabs | Pin + Collapse
        nav_row = QHBoxLayout()
        nav_row.setSpacing(4)

        self.btn_settings = QPushButton()
        self.btn_settings.setToolTip("Kitodama Loadout & Settings")
        self.btn_settings.setFixedSize(28, 28)
        self.btn_settings.setIcon(make_vector_icon("pen", TEXT_MUTED, 14))
        self.btn_settings.setIconSize(QSize(14, 14))
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.setStyleSheet(self._circle_btn_style(False))
        self.btn_settings.clicked.connect(lambda: self.select_tab(8))
        nav_row.addWidget(self.btn_settings)

        self.orb_expanded = SoulOrb()
        nav_row.addWidget(self.orb_expanded)
        nav_row.addStretch(1)

        self._tab_btns: list[QPushButton] = []
        for idx, name in enumerate(TAB_NAMES):
            btn = QPushButton(name)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda _c, i=idx: self.select_tab(i))
            self._tab_btns.append(btn)
            nav_row.addWidget(btn)

        nav_row.addStretch(1)

        self.btn_cool = QPushButton()
        self.btn_cool.setToolTip("Cool PC (Max Fans + 75% CPU Cap)")
        self.btn_cool.setFixedSize(28, 28)
        self.btn_cool.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cool.clicked.connect(self._toggle_cool_mode)
        nav_row.addWidget(self.btn_cool)

        self.btn_pin = QPushButton()
        self.btn_pin.setToolTip("Pin Control Centre open")
        self.btn_pin.setFixedSize(28, 28)
        self.btn_pin.setIcon(
            make_vector_icon(
                "lock" if self.settings.pinned else "unlock",
                GOLD_ACCENT if self.settings.pinned else TEXT_MUTED,
                14,
            )
        )
        self.btn_pin.setIconSize(QSize(14, 14))
        self.btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pin.setStyleSheet(self._circle_btn_style(self.settings.pinned))
        self.btn_pin.clicked.connect(self._toggle_pin)
        nav_row.addWidget(self.btn_pin)

        self.btn_collapse = QPushButton()
        self.btn_collapse.setToolTip("Collapse notch")
        self.btn_collapse.setFixedSize(28, 28)
        self.btn_collapse.setIcon(make_vector_icon("chevron_up", TEXT_MUTED, 14))
        self.btn_collapse.setIconSize(QSize(14, 14))
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.setStyleSheet(self._circle_btn_style(False))
        self.btn_collapse.clicked.connect(lambda: self.set_expanded(False))
        nav_row.addWidget(self.btn_collapse)

        panel_lay.addLayout(nav_row)

        # Stacked Tabs (0..7 = Control Centre tabs, 8 = Settings)
        self.tabs_stack = QStackedWidget()
        self.tabs_stack.setStyleSheet("background: transparent;")

        self.controls_tab = ControlsTab(
            on_thermal_mode=self.on_thermal_mode,
            on_toggle_dnd=self._on_dnd_changed,
            on_kitodama_mode=lambda m: self.set_mode(m, trigger_system=True),
            dnd_enabled=self.settings.dnd_enabled,
            active_mode=self.settings.active_mode,
        )
        self.today_tab = TodayTab(
            store=self.store,
            default_pomodoro_min=self.settings.pomodoro_minutes,
        )
        self.stats_tab = StatsTab()
        self.clipboard_tab = ClipboardTab(store=self.store)
        self.shelf_tab = ShelfTab(
            initial_items=self.settings.shelf_items,
            on_change=self._on_shelf_changed,
        )
        self.apps_tab = AppsTab(starred=self.settings.starred_apps)
        self.wallpaper_tab = WallpaperTab(initial_folder=self.settings.wallpaper_folder)
        self.power_tab = PowerTab()
        self.settings_tab = SettingsTab(
            store=self.store,
            settings=self.settings,
            on_settings_saved=self._on_settings_saved,
            on_reset_position=self.recenter_top,
            on_back=lambda: self.select_tab(self._current_tab_idx),
        )

        for tab_widget in (
            self.controls_tab,
            self.today_tab,
            self.stats_tab,
            self.clipboard_tab,
            self.shelf_tab,
            self.apps_tab,
            self.wallpaper_tab,
            self.power_tab,
            self.settings_tab,
        ):
            self.tabs_stack.addWidget(tab_widget)

        panel_lay.addWidget(self.tabs_stack, 1)

        # Collapsible AI Response Strip (hidden until used)
        self.response_view = QTextEdit()
        self.response_view.setReadOnly(True)
        self.response_view.setFixedHeight(64)
        self.response_view.setStyleSheet(
            f"QTextEdit {{ background: {TILE_SUB_BG}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; "
            f"padding: 6px 8px; font-size: 11px; }}"
        )
        self.response_view.hide()
        panel_lay.addWidget(self.response_view)

        # Bottom Integrated Kitodama Ask & Voice Bar
        ask_bar = QFrame()
        ask_bar.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 14px;"
        )
        ask_lay = QHBoxLayout(ask_bar)
        ask_lay.setContentsMargins(8, 5, 8, 5)
        ask_lay.setSpacing(6)

        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Ask Kitodama (Antigravity) or say a command...")
        self.prompt_input.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {TEXT_PRIMARY}; "
            f"border: none; font-size: 11px; padding: 2px 4px; }}"
        )
        self.prompt_input.returnPressed.connect(self._on_submit)
        ask_lay.addWidget(self.prompt_input, 1)

        pill_btn_css = f"""
            QPushButton {{
                background: #202020;
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 10px;
                padding: 4px 8px;
                font-size: 10px;
                font-weight: 600;
            }}
            QPushButton:hover {{ border-color: {GOLD_ACCENT}; color: {GOLD_ACCENT}; }}
        """
        btn_circle = QPushButton(" Circle")
        btn_circle.setIcon(make_vector_icon("circle", TEXT_PRIMARY, 13))
        btn_circle.setIconSize(QSize(13, 13))
        btn_circle.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_circle.setStyleSheet(pill_btn_css)
        btn_circle.clicked.connect(self.request_circle.emit)

        btn_voice = QPushButton(" Voice Mode")
        btn_voice.setIcon(make_vector_icon("mic", TEXT_PRIMARY, 13))
        btn_voice.setIconSize(QSize(13, 13))
        btn_voice.setCheckable(True)
        btn_voice.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_voice.setStyleSheet(
            f"""
            QPushButton {{
                background: #202020;
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 10px;
                padding: 4px 8px;
                font-size: 10px;
                font-weight: 600;
            }}
            QPushButton:checked {{
                background: {GOLD_ACCENT};
                color: {GOLD_INK};
                border-color: {GOLD_ACCENT};
                font-weight: 700;
            }}
            QPushButton:hover {{ border-color: {GOLD_ACCENT}; }}
            """
        )
        btn_voice.clicked.connect(self._on_voice_btn_clicked)
        self.btn_voice_mode = btn_voice

        btn_dictate = QPushButton(" Dictate")
        btn_dictate.setIcon(make_vector_icon("pen", TEXT_PRIMARY, 13))
        btn_dictate.setIconSize(QSize(13, 13))
        btn_dictate.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_dictate.setStyleSheet(pill_btn_css)
        btn_dictate.clicked.connect(self.request_dictate.emit)

        btn_send = QPushButton("→")
        btn_send.setFixedSize(26, 24)
        btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_send.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 8px; font-weight: 800; }}"
        )
        btn_send.clicked.connect(self._on_submit)

        ask_lay.addWidget(btn_circle)
        ask_lay.addWidget(btn_voice)
        ask_lay.addWidget(btn_dictate)
        ask_lay.addWidget(btn_send)
        panel_lay.addWidget(ask_bar)

        self.panel.hide()
        self._panel_opacity = QGraphicsOpacityEffect(self.panel)
        self._panel_opacity.setOpacity(1.0)
        self.panel.setGraphicsEffect(self._panel_opacity)
        shell_layout.addWidget(self.panel, 1)
        root.addWidget(self.shell)

        self._anim = QPropertyAnimation(self, b"geometry")
        self._anim.setDuration(320)
        self._anim.setEasingCurve(QEasingCurve.Type.OutExpo)

        self._panel_fade = QPropertyAnimation(self._panel_opacity, b"opacity")
        self._panel_fade.setDuration(240)
        self._panel_fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_anim.setDuration(220)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

        self.select_tab(0)
        self.setGeometry(self._target_geometry(expanded=False))
        initial_mode = "cool" if self.settings.cool_mode else self.settings.active_mode
        self.set_mode(initial_mode, trigger_system=False)

    def _apply_shell_style(self, mode: str) -> None:
        borders = {
            "cool": ("#18464D", COOL_CYAN),
            "focus": ("#274222", "#A3C97D"),
            "game": ("#4A1C21", "#E06C75"),
        }
        side, bottom = borders.get(mode, ("#1E1E1E", "#222222"))
        self.shell.setStyleSheet(
            f"""
            #KitodamaShell {{
                background-color: {PURE_BLACK};
                border-left: 1px solid {side};
                border-right: 1px solid {side};
                border-bottom: 1px solid {bottom};
                border-top: none;
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
                border-bottom-left-radius: 22px;
                border-bottom-right-radius: 22px;
            }}
            QLabel {{
                color: {TEXT_PRIMARY};
                background: transparent;
                font-family: "Segoe UI", system-ui, sans-serif;
            }}
            """
        )

    def _step_cool_pulse(self) -> None:
        self.orb.step_pulse()
        self.orb_expanded.step_pulse()

    def _toggle_cool_mode(self) -> None:
        next_mode = "balanced" if self.settings.active_mode == "cool" else "cool"
        self.set_mode(next_mode, trigger_system=True)

    def set_cool_mode(self, enabled: bool, trigger_system: bool = True) -> None:
        """Toggle Kitodama Cool Mode."""
        self.set_mode("cool" if enabled else "balanced", trigger_system=trigger_system)

    def set_mode(self, mode: str, trigger_system: bool = True) -> None:
        """Switch between Kitodama modes: balanced, cool, focus, game."""
        norm = mode.strip().lower()
        if norm not in {"balanced", "cool", "focus", "game"}:
            norm = "balanced"
        self.settings.active_mode = norm
        self.settings.cool_mode = norm == "cool"
        self.settings.save()

        self._apply_shell_style(norm)
        self.orb.set_mode(norm)
        self.orb_expanded.set_mode(norm)
        self.controls_tab.set_active_mode_pill(norm)

        if norm != "balanced":
            self._cool_pulse_timer.start()
        else:
            self._cool_pulse_timer.stop()

        if norm == "cool":
            self.btn_cool.setIcon(make_vector_icon("cool", COOL_CYAN, 14))
            self.btn_cool.setStyleSheet(
                f"QPushButton {{ background: {COOL_BG}; border: 1px solid {COOL_CYAN}; "
                "border-radius: 14px; }}"
            )
            self.set_status("Cool PC")
            if trigger_system:
                threading.Thread(
                    target=lambda: pc_actions.set_cool_pc_mode(True), daemon=True
                ).start()
                if "gmode" in getattr(self.controls_tab, "_thermal_btns", {}):
                    for k, b in self.controls_tab._thermal_btns.items():
                        b.setChecked(k == "gmode")
                        b.setStyleSheet(self.controls_tab._thermal_btn_style(k == "gmode"))
        elif norm == "focus":
            self.btn_cool.setIcon(make_vector_icon("cool", TEXT_MUTED, 14))
            self.btn_cool.setStyleSheet(self._circle_btn_style(False))
            self.set_status("Focus Mode")
            if trigger_system:
                self.controls_tab.tile_dnd.setChecked(True)
                if "balanced" in getattr(self.controls_tab, "_thermal_btns", {}):
                    self.controls_tab._select_thermal("balanced")
                self.today_tab._set_pomodoro(20)
                self.select_tab(1)
        elif norm == "game":
            self.btn_cool.setIcon(make_vector_icon("cool", TEXT_MUTED, 14))
            self.btn_cool.setStyleSheet(self._circle_btn_style(False))
            self.set_status("Game Mode")
            if trigger_system:
                self.controls_tab.tile_dnd.setChecked(True)
                if "gmode" in getattr(self.controls_tab, "_thermal_btns", {}):
                    self.controls_tab._select_thermal("gmode")
        else:
            self.btn_cool.setIcon(make_vector_icon("cool", TEXT_MUTED, 14))
            self.btn_cool.setStyleSheet(self._circle_btn_style(False))
            self.set_status("Ready")
            if trigger_system:
                self.controls_tab.tile_dnd.setChecked(False)
                threading.Thread(
                    target=lambda: pc_actions.set_cool_pc_mode(False), daemon=True
                ).start()
                if "balanced" in getattr(self.controls_tab, "_thermal_btns", {}):
                    for k, b in self.controls_tab._thermal_btns.items():
                        b.setChecked(k == "balanced")
                        b.setStyleSheet(self.controls_tab._thermal_btn_style(k == "balanced"))

    @staticmethod
    def _circle_btn_style(active: bool) -> str:
        if active:
            return (
                f"QPushButton {{ background: {GOLD_BG}; color: {GOLD_ACCENT}; "
                f"border: 1px solid {GOLD_ACCENT}; border-radius: 14px; font-size: 12px; }}"
            )
        return (
            f"QPushButton {{ background: #161616; color: {TEXT_MUTED}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 14px; font-size: 12px; }}"
            f"QPushButton:hover {{ color: {TEXT_PRIMARY}; border-color: #3A3A3A; }}"
        )

    def select_tab(self, index: int) -> None:
        """Switch active Control Centre tab (0..7) or Settings (8)."""
        if 0 <= index < len(TAB_NAMES):
            self._current_tab_idx = index
        self.tabs_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._tab_btns):
            active = i == index
            if active:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {GOLD_BG}; color: {GOLD_ACCENT}; "
                    f"border: none; border-radius: 11px; padding: 3px 9px; "
                    f"font-size: 11px; font-weight: 700; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {TEXT_MUTED}; "
                    f"border: none; border-radius: 11px; padding: 3px 9px; "
                    f"font-size: 11px; font-weight: 600; }}"
                    f"QPushButton:hover {{ color: {TEXT_PRIMARY}; }}"
                )
        self.btn_settings.setStyleSheet(self._circle_btn_style(index == 8))
        self.btn_settings.setIcon(
            make_vector_icon("pen", GOLD_ACCENT if index == 8 else TEXT_MUTED, 14)
        )
        if index == 0:
            self.controls_tab.refresh_async()
        elif index == 1:
            self.today_tab.refresh_data()
        elif index == 2:
            self.stats_tab.refresh_async()

    def _screen_rect(self) -> QRect:
        screen = QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

    def _current_anchor_center_x(self, geom: QRect) -> int:
        if self.settings.island_x is not None:
            return self.settings.island_x
        return geom.center().x()

    def _target_geometry(self, expanded: bool) -> QRect:
        geom = self._screen_rect()
        w, h = self._expanded_size if expanded else self._collapsed_size
        cx = self._current_anchor_center_x(geom)
        x = max(geom.left() + 8, min(cx - w // 2, geom.right() - w - 8))
        y = max(geom.top(), min(self.settings.island_y, geom.bottom() - h - 8))
        return QRect(x, y, w, h)

    def recenter_top(self) -> None:
        """Reset notch back to top-center (y = 0) of primary screen."""
        self.settings.island_x = None
        self.settings.island_y = 0
        self.settings.save()
        self.setGeometry(self._target_geometry(self._expanded))

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        if expanded and self._edge_hidden:
            self._reveal_from_edge()
        self._expanded = expanded
        if expanded:
            self._edge_hide_timer.stop()
            self._fade_anim.stop()
            self.setWindowOpacity(1.0)
            self.pill_bar.hide()
            self._panel_opacity.setOpacity(0.0)
            self.panel.show()
            self.today_tab.refresh_data()
            self.raise_()
            self.activateWindow()
            self._anim.setDuration(320)
            self._anim.setEasingCurve(QEasingCurve.Type.OutExpo)
            self._panel_fade.stop()
            self._panel_fade.setStartValue(0.0)
            self._panel_fade.setEndValue(1.0)
            self._panel_fade.start()
        else:
            self._panel_fade.stop()
            self.panel.hide()
            self.pill_bar.show()
            self._anim.setDuration(250)
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            if not self._cursor_near_edge(QCursor.pos()):
                self._edge_hide_timer.start()

        target = self._target_geometry(expanded)
        self._anim.stop()
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(target)
        self._anim.start()

    def _cursor_near_edge(self, pos: QPoint) -> bool:
        geom = self._screen_rect()
        cx = self._current_anchor_center_x(geom)
        w, h = self._collapsed_size
        top_y = max(geom.top(), self.settings.island_y)
        if self._edge_hidden:
            return abs(pos.x() - cx) <= (w // 2) and (top_y - 2) <= pos.y() <= (top_y + 6)
        return abs(pos.x() - cx) <= (w // 2 + 4) and (top_y - 2) <= pos.y() <= (top_y + h + 2)

    def _hide_to_edge(self) -> None:
        if self._expanded or self.settings.pinned or self._busy or self._voice_mode_active:
            return
        if self._cursor_near_edge(QCursor.pos()):
            return
        self._edge_hidden = True
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _reveal_from_edge(self) -> None:
        if not self._edge_hidden:
            return
        self._edge_hidden = False
        self.raise_()
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    def _check_edge_proximity(self) -> None:
        if self._expanded:
            return
        near = self._cursor_near_edge(QCursor.pos())
        if near:
            self._edge_hide_timer.stop()
            if self._edge_hidden:
                self._reveal_from_edge()
        elif (
            not self._edge_hidden
            and not self._edge_hide_timer.isActive()
            and not self.settings.pinned
            and not self._busy
            and not self._voice_mode_active
        ):
            self._edge_hide_timer.start()

    def _toggle_pin(self) -> None:
        self.settings.pinned = not self.settings.pinned
        self.settings.save()
        self.btn_pin.setIcon(
            make_vector_icon(
                "lock" if self.settings.pinned else "unlock",
                GOLD_ACCENT if self.settings.pinned else TEXT_MUTED,
                14,
            )
        )
        self.btn_pin.setStyleSheet(self._circle_btn_style(self.settings.pinned))

    def _on_dnd_changed(self, enabled: bool) -> None:
        self.settings.dnd_enabled = enabled
        self.settings.save()

    def _on_shelf_changed(self, items: list[str]) -> None:
        self.settings.shelf_items = items
        self.settings.save()

    def _on_settings_saved(self, new_settings: KitodamaSettings) -> None:
        self.settings = new_settings
        self.settings_changed.emit(new_settings)
        self.set_status("Loadout saved")

    def _on_voice_btn_clicked(self) -> None:
        self.request_voice_command.emit()

    def set_voice_listening(self, listening: bool) -> None:
        """Update Voice Mode button and orb state."""
        self._voice_mode_active = listening
        self.btn_voice_mode.setChecked(listening)
        self.btn_voice_mode.setText(" Stop Voice" if listening else " Voice Mode")
        self.btn_voice_mode.setIcon(
            make_vector_icon("mic", GOLD_INK if listening else TEXT_PRIMARY, 13)
        )
        self.orb.set_active(listening or self._busy)
        self.orb_expanded.set_active(listening or self._busy)

    def _cursor_inside_kitodama(self) -> bool:
        return self.geometry().contains(QCursor.pos())

    def _maybe_minimize_on_leave(self) -> None:
        if not self._expanded or self.settings.pinned or self._busy or self._voice_mode_active:
            return
        if self._cursor_inside_kitodama():
            return
        if (
            QApplication.activePopupWidget() is not None
            or QApplication.activeModalWidget() is not None
        ):
            return
        fw = self.focusWidget()
        if isinstance(fw, (QLineEdit, QComboBox)):
            return
        self.set_expanded(False)

    def enterEvent(self, event: QEnterEvent) -> None:
        self._leave_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if self._expanded and not self.settings.pinned:
            self._leave_timer.start()
        super().leaveEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        """Minimize only if focus leaves AND cursor is outside the Kitodama area."""
        if (
            event.type() == QEvent.Type.ActivationChange
            and not self.isActiveWindow()
            and self._expanded
            and not self.settings.pinned
            and not self._busy
            and not self._voice_mode_active
            and not self._cursor_inside_kitodama()
            and QApplication.activePopupWidget() is None
            and QApplication.activeModalWidget() is None
        ):
            self.set_expanded(False)
        super().changeEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta < 0 and not self._expanded:
            self.set_expanded(True)
        elif (
            delta > 0
            and self._expanded
            and not self.settings.pinned
            and not self._cursor_inside_kitodama()
        ):
            self.set_expanded(False)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos_y = int(event.position().y())
            if not self._expanded or pos_y <= 44:
                self._drag_offset = (
                    event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                )
                self._drag_moved = False
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            geom = self._screen_rect()
            clamped_x = max(geom.left(), min(target.x(), geom.right() - self.width()))
            clamped_y = max(geom.top(), min(target.y(), geom.bottom() - self.height()))
            self.move(clamped_x, clamped_y)
            self._drag_moved = True
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            if self._drag_moved:
                self.settings.island_x = self.x() + self.width() // 2
                self.settings.island_y = max(0, self.y())
                self.settings.save()
            elif not self._expanded:
                self.set_expanded(True)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _on_submit(self) -> None:
        text = self.prompt_input.text().strip()
        if not text:
            return
        self.prompt_input.clear()
        self.submit_prompt.emit(text)

    def set_status(self, status: str) -> None:
        self.status_label.setText(status[:28])

    def set_busy(self, busy: bool, status: str = "") -> None:
        self._busy = busy
        self.orb.set_active(busy or self._voice_mode_active)
        self.orb_expanded.set_active(busy or self._voice_mode_active)
        if status:
            self.set_status(status)
        if busy:
            self._reveal_from_edge()
            self.response_view.clear()
            self.response_view.show()
            if not self._expanded:
                self.set_expanded(True)

    def append_chunk(self, chunk: str) -> None:
        self.response_view.show()
        cursor = self.response_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(chunk)
        self.response_view.setTextCursor(cursor)
        self.response_view.ensureCursorVisible()

    def refresh_todos(self) -> None:
        self.today_tab.refresh_data()

    def show_response(self, text: str) -> None:
        self._busy = False
        self.orb.set_active(self._voice_mode_active)
        self.orb_expanded.set_active(self._voice_mode_active)
        self.set_status("Ready")
        self.response_view.setPlainText(text)
        self.response_view.show()
        self.today_tab.refresh_data()
        if not self._expanded:
            self.set_expanded(True)


# Backward-compatible alias
HitodamaIsland = KitodamaIsland
