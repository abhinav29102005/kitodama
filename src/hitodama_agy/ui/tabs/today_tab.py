"""Today tab matching Hitodama UI: split clock, weather, week strip, Pomodoro, and Todos."""

from __future__ import annotations

import datetime as dt
import json
import threading
import urllib.request

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy.hivemind import HiveMindStore
from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    GOLD_ACCENT,
    GOLD_INK,
    GREEN_DONE,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
    TILE_SUB_BG,
    make_transparent_scroll,
    make_vector_icon,
)


class _WeatherBridge(QObject):
    loaded = Signal(str, str)


class PomodoroRing(QWidget):
    """Circular gold countdown ring matching Hitodama's Today tab timer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(78, 78)
        self._progress = 1.0
        self._label = "05:00"

    def set_state(self, progress: float, label: str) -> None:
        self._progress = max(0.0, min(1.0, progress))
        self._label = label
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(6, 6, -6, -6)
        track_pen = QPen(QColor("#242424"), 5)
        painter.setPen(track_pen)
        painter.drawEllipse(rect)

        arc_pen = QPen(QColor(GOLD_ACCENT), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        span = int(-360 * 16 * self._progress)
        painter.drawArc(rect, 90 * 16, span)

        painter.setPen(QColor(TEXT_PRIMARY))
        font = painter.font()
        font.setPointSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._label)
        painter.end()


class TodayTab(QWidget):
    """Hitodama Today tab: clock, weather, 7-day calendar + Next routine, Pomodoro, Today todos."""

    def __init__(self, store: HiveMindStore, default_pomodoro_min: int = 5) -> None:
        super().__init__()
        self.store = store
        self._pomo_total_sec = max(1, default_pomodoro_min) * 60
        self._pomo_rem_sec = self._pomo_total_sec
        self._pomo_running = False

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Column 1: Split Clock + Weather
        col1 = QVBoxLayout()
        col1.setSpacing(8)

        clock_card = QFrame()
        clock_card.setFixedWidth(122)
        clock_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        c_lay = QVBoxLayout(clock_card)
        c_lay.setContentsMargins(10, 12, 10, 12)
        c_lay.setSpacing(2)
        self.hour_lbl = QLabel("09")
        self.hour_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hour_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 32px; font-weight: 800; border: none;"
        )
        dots = QLabel("• • •")
        dots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dots.setStyleSheet(f"color: {GOLD_ACCENT}; font-size: 10px; border: none;")
        self.min_lbl = QLabel("41")
        self.min_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.min_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 32px; font-weight: 800; border: none;"
        )
        self.ampm_lbl = QLabel("AM · Tue")
        self.ampm_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ampm_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 10px; font-weight: 600; border: none;"
        )
        c_lay.addWidget(self.hour_lbl)
        c_lay.addWidget(dots)
        c_lay.addWidget(self.min_lbl)
        c_lay.addWidget(self.ampm_lbl)
        col1.addWidget(clock_card, 3)

        weather_card = QFrame()
        weather_card.setFixedWidth(122)
        weather_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        w_lay = QVBoxLayout(weather_card)
        w_lay.setContentsMargins(10, 8, 10, 8)
        w_lay.setSpacing(1)
        sun = QLabel()
        sun.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sun.setPixmap(make_vector_icon("sun", GOLD_ACCENT, 20).pixmap(20, 20))
        sun.setStyleSheet("border: none;")
        self.weather_temp = QLabel("—°C")
        self.weather_temp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.weather_temp.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 15px; font-weight: 700; border: none;"
        )
        self.weather_cond = QLabel("Local weather")
        self.weather_cond.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.weather_cond.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none;")
        w_lay.addWidget(sun)
        w_lay.addWidget(self.weather_temp)
        w_lay.addWidget(self.weather_cond)
        col1.addWidget(weather_card, 2)
        root.addLayout(col1)

        # Column 2: This week + Next routine (top) & Pomodoro (bottom)
        col2 = QVBoxLayout()
        col2.setSpacing(8)

        week_card = QFrame()
        week_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        wk_lay = QVBoxLayout(week_card)
        wk_lay.setContentsMargins(12, 10, 12, 10)
        wk_lay.setSpacing(6)

        wk_head = QHBoxLayout()
        wk_title = QLabel("This week")
        wk_title.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 700; border: none;"
        )
        self.wk_range_lbl = QLabel("")
        self.wk_range_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none;")
        wk_head.addWidget(wk_title)
        wk_head.addStretch(1)
        wk_head.addWidget(self.wk_range_lbl)
        wk_lay.addLayout(wk_head)

        self.days_row = QHBoxLayout()
        self.days_row.setSpacing(4)
        wk_lay.addLayout(self.days_row)

        next_box = QFrame()
        next_box.setStyleSheet(
            f"background: {TILE_SUB_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px;"
        )
        nx_lay = QHBoxLayout(next_box)
        nx_lay.setContentsMargins(10, 6, 10, 6)
        nx_lay.setSpacing(8)
        bar = QFrame()
        bar.setFixedSize(3, 22)
        bar.setStyleSheet("background: #E06C75; border: none; border-radius: 1px;")
        nx_lay.addWidget(bar)
        nx_text = QVBoxLayout()
        nx_text.setSpacing(0)
        self.next_time_lbl = QLabel("Next · No routine")
        self.next_time_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 11px; font-weight: 700; border: none;"
        )
        self.next_desc_lbl = QLabel("Say 'Every day at 9 AM...'")
        self.next_desc_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none;")
        nx_text.addWidget(self.next_time_lbl)
        nx_text.addWidget(self.next_desc_lbl)
        nx_lay.addLayout(nx_text, 1)
        wk_lay.addWidget(next_box)
        col2.addWidget(week_card)

        pomo_card = QFrame()
        pomo_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        pm_lay = QHBoxLayout(pomo_card)
        pm_lay.setContentsMargins(12, 10, 12, 10)
        pm_lay.setSpacing(10)

        self.pomo_ring = PomodoroRing()
        pm_lay.addWidget(self.pomo_ring)

        pm_right = QVBoxLayout()
        pm_right.setSpacing(6)
        self.pomo_readout = QLabel("0 h   05 min")
        self.pomo_readout.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 700; border: none;"
        )
        pm_right.addWidget(self.pomo_readout)

        presets = QHBoxLayout()
        presets.setSpacing(4)
        self._preset_btns: dict[int, QPushButton] = {}
        for mins in (1, 5, 10, 15, 20):
            pb = QPushButton(f"{mins}m")
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _c, m=mins: self._set_pomodoro(m))
            self._preset_btns[mins] = pb
            presets.addWidget(pb)
        pm_right.addLayout(presets)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.btn_pomo_start = QPushButton("Start")
        self.btn_pomo_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pomo_start.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 10px; padding: 5px 14px; font-size: 11px; font-weight: 700; }}"
        )
        self.btn_pomo_start.clicked.connect(self._toggle_pomodoro)

        btn_reset = QPushButton("Reset")
        btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset.setStyleSheet(
            f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
            f"border-radius: 10px; padding: 5px 12px; font-size: 11px; font-weight: 600; }}"
        )
        btn_reset.clicked.connect(self._reset_pomodoro)
        actions.addWidget(self.btn_pomo_start)
        actions.addWidget(btn_reset)
        pm_right.addLayout(actions)
        pm_lay.addLayout(pm_right, 1)
        col2.addWidget(pomo_card)
        root.addLayout(col2, 3)

        # Column 3: Today To-Dos
        todo_card = QFrame()
        todo_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        td_lay = QVBoxLayout(todo_card)
        td_lay.setContentsMargins(12, 10, 12, 10)
        td_lay.setSpacing(6)

        td_head = QHBoxLayout()
        td_title = QLabel("Today")
        td_title.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 700; border: none;"
        )
        self.td_count_lbl = QLabel("0/0")
        self.td_count_lbl.setStyleSheet(
            f"background: #202020; color: {TEXT_MUTED}; border-radius: 9px; "
            f"padding: 1px 7px; font-size: 10px; font-weight: 700; border: none;"
        )
        td_head.addWidget(td_title)
        td_head.addStretch(1)
        td_head.addWidget(self.td_count_lbl)
        td_lay.addLayout(td_head)

        self._todo_list_container = QWidget()
        self._todo_list_container.setStyleSheet("background: transparent;")
        self._todo_list_lay = QVBoxLayout(self._todo_list_container)
        self._todo_list_lay.setContentsMargins(0, 0, 0, 0)
        self._todo_list_lay.setSpacing(5)
        self._todo_list_lay.addStretch(1)
        td_lay.addWidget(make_transparent_scroll(self._todo_list_container), 1)

        add_row = QHBoxLayout()
        add_row.setSpacing(4)
        self.todo_input = QLineEdit()
        self.todo_input.setPlaceholderText("+ Add a to-do...")
        self.todo_input.setStyleSheet(
            f"""
            QLineEdit {{
                background: {TILE_SUB_BG};
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 10px;
                padding: 5px 8px;
                font-size: 11px;
            }}
            """
        )
        self.todo_input.returnPressed.connect(self._add_todo)
        add_btn = QPushButton("→")
        add_btn.setFixedSize(26, 26)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 8px; font-weight: 800; }}"
        )
        add_btn.clicked.connect(self._add_todo)
        add_row.addWidget(self.todo_input, 1)
        add_row.addWidget(add_btn)
        td_lay.addLayout(add_row)
        root.addWidget(todo_card, 2)

        self._weather_bridge = _WeatherBridge()
        self._weather_bridge.loaded.connect(self._apply_weather)
        self._fetch_weather_async()

        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._tick_second)
        self._clock_timer.start(1000)

        self._set_pomodoro(default_pomodoro_min)
        self.refresh_data()

    def _fetch_weather_async(self) -> None:
        def _worker() -> None:
            try:
                req = urllib.request.Request(
                    "https://wttr.in/?format=j1",
                    headers={"User-Agent": "Kitodama/1.0"},
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                cur = data["current_condition"][0]
                temp_c = f"{cur['temp_C']}°C"
                desc = str(cur["weatherDesc"][0]["value"])[:16]
                self._weather_bridge.loaded.emit(temp_c, desc)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_weather(self, temp_c: str, desc: str) -> None:
        self.weather_temp.setText(temp_c)
        self.weather_cond.setText(desc)

    def _tick_second(self) -> None:
        now = dt.datetime.now()
        hour_12 = now.strftime("%I")
        self.hour_lbl.setText(hour_12)
        self.min_lbl.setText(now.strftime("%M"))
        self.ampm_lbl.setText(f"{now.strftime('%p')} · {now.strftime('%a %d')}")

        if self._pomo_running:
            if self._pomo_rem_sec > 0:
                self._pomo_rem_sec -= 1
            else:
                self._pomo_running = False
                self.btn_pomo_start.setText("Start")
            self._render_pomo()

    def _set_pomodoro(self, minutes: int) -> None:
        self._pomo_running = False
        self.btn_pomo_start.setText("Start")
        self._pomo_total_sec = max(1, minutes) * 60
        self._pomo_rem_sec = self._pomo_total_sec
        for m, btn in self._preset_btns.items():
            active = m == minutes
            btn.setStyleSheet(
                f"QPushButton {{ background: {GOLD_ACCENT if active else '#202020'}; "
                f"color: {GOLD_INK if active else TEXT_MUTED}; border: none; "
                f"border-radius: 8px; padding: 2px 6px; font-size: 10px; font-weight: 700; }}"
            )
        self._render_pomo()

    def _toggle_pomodoro(self) -> None:
        self._pomo_running = not self._pomo_running
        self.btn_pomo_start.setText("Pause" if self._pomo_running else "Start")

    def _reset_pomodoro(self) -> None:
        self._pomo_running = False
        self._pomo_rem_sec = self._pomo_total_sec
        self.btn_pomo_start.setText("Start")
        self._render_pomo()

    def _render_pomo(self) -> None:
        mins, secs = divmod(self._pomo_rem_sec, 60)
        hrs, rem_mins = divmod(mins, 60)
        self.pomo_readout.setText(f"{hrs} h   {rem_mins:02d} min")
        prog = self._pomo_rem_sec / max(1, self._pomo_total_sec)
        self.pomo_ring.set_state(prog, f"{mins:02d}:{secs:02d}")

    def _add_todo(self) -> None:
        text = self.todo_input.text().strip()
        if not text:
            return
        self.todo_input.clear()
        self.store.add_todo(text)
        self.refresh_data()

    def _complete_todo(self, todo_id: str) -> None:
        self.store.complete_todo(todo_id)
        self.refresh_data()

    def refresh_data(self) -> None:
        """Refresh clock, week strip, next routine, and Hive Mind to-dos."""
        now = dt.datetime.now()
        self.hour_lbl.setText(now.strftime("%I"))
        self.min_lbl.setText(now.strftime("%M"))
        self.ampm_lbl.setText(f"{now.strftime('%p')} · {now.strftime('%a %d')}")

        # Week strip
        while self.days_row.count():
            item = self.days_row.takeAt(0)
            if item is not None and (w := item.widget()) is not None:
                w.setParent(None)
                w.deleteLater()
        monday = now.date() - dt.timedelta(days=now.weekday())
        sunday = monday + dt.timedelta(days=6)
        self.wk_range_lbl.setText(f"{monday.strftime('%b %d')} – {sunday.strftime('%b %d')}")
        for i in range(7):
            d = monday + dt.timedelta(days=i)
            is_today = d == now.date()
            pill = QFrame()
            pill.setStyleSheet(
                f"background: {GOLD_ACCENT if is_today else 'transparent'}; "
                f"border: none; border-radius: 9px;"
            )
            p_lay = QVBoxLayout(pill)
            p_lay.setContentsMargins(4, 3, 4, 3)
            p_lay.setSpacing(0)
            dn = QLabel(d.strftime("%a")[:3])
            dn.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dn.setStyleSheet(
                f"color: {GOLD_INK if is_today else TEXT_MUTED}; font-size: 9px; border: none;"
            )
            dd = QLabel(str(d.day))
            dd.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dd.setStyleSheet(
                f"color: {GOLD_INK if is_today else TEXT_PRIMARY}; font-size: 11px; "
                f"font-weight: 700; border: none;"
            )
            p_lay.addWidget(dn)
            p_lay.addWidget(dd)
            self.days_row.addWidget(pill)

        # Next routine
        routines = self.store.list_routines()
        if routines:
            first = routines[0]
            self.next_time_lbl.setText(f"Next · {first.schedule_spec}")
            self.next_desc_lbl.setText(first.name[:36])
        else:
            self.next_time_lbl.setText("Next · No routine")
            self.next_desc_lbl.setText("Say 'Every day at 9 AM...'")

        # Todos
        while self._todo_list_lay.count() > 1:
            item = self._todo_list_lay.takeAt(0)
            if item is not None and (w := item.widget()) is not None:
                w.setParent(None)
                w.deleteLater()

        all_todos = self.store.list_todos(include_done=True)
        open_todos = [t for t in all_todos if not t.done]
        done_todos = [t for t in all_todos if t.done]
        total = len(open_todos) + len(done_todos)
        self.td_count_lbl.setText(f"{len(done_todos)}/{total}")

        for todo in open_todos[:10]:
            btn = QPushButton(f"○  {todo.title}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: {TILE_SUB_BG};
                    color: {TEXT_PRIMARY};
                    border: 1px solid {BORDER_SUBTLE};
                    border-radius: 10px;
                    padding: 6px 8px;
                    text-align: left;
                    font-size: 11px;
                }}
                QPushButton:hover {{ border-color: {GOLD_ACCENT}; }}
                """
            )
            btn.clicked.connect(lambda _c, tid=todo.id: self._complete_todo(tid))
            self._todo_list_lay.insertWidget(self._todo_list_lay.count() - 1, btn)

        for todo in done_todos[:3]:
            lbl = QLabel(f"✓  {todo.title}")
            lbl.setStyleSheet(
                f"color: {GREEN_DONE}; font-size: 11px; padding: 2px 6px; border: none;"
            )
            self._todo_list_lay.insertWidget(self._todo_list_lay.count() - 1, lbl)
