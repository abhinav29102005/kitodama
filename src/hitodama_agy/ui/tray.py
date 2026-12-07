"""System tray menu for Hitodama-AGY."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def _make_orb_icon() -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#0B0D14"))
    painter.setPen(QColor("#232836"))
    painter.drawEllipse(2, 2, 28, 28)
    painter.setBrush(QColor("#8CD8FF"))
    painter.setPen(QColor("#8CD8FF"))
    painter.drawEllipse(10, 10, 12, 12)
    painter.end()
    return QIcon(pix)


class HitodamaTray(QSystemTrayIcon):
    """Tray icon exposing Hitodama-AGY actions."""

    def __init__(
        self,
        on_toggle_island: Callable[[], None],
        on_circle: Callable[[], None],
        on_dictate: Callable[[], None],
        on_command: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        super().__init__(_make_orb_icon())
        self.setToolTip("Kitodama · Antigravity Companion")

        menu = QMenu()
        act_island = QAction("Toggle Kitodama Control Centre", menu)
        act_island.triggered.connect(on_toggle_island)
        menu.addAction(act_island)

        act_circle = QAction("Circle to Ask (Ctrl+Shift+Space)", menu)
        act_circle.triggered.connect(on_circle)
        menu.addAction(act_circle)

        act_dict = QAction("Hold-to-Dictate (Ctrl+Alt+Space)", menu)
        act_dict.triggered.connect(on_dictate)
        menu.addAction(act_dict)

        act_cmd = QAction("Voice Command (Alt+Shift+Space)", menu)
        act_cmd.triggered.connect(on_command)
        menu.addAction(act_cmd)

        menu.addSeparator()
        act_quit = QAction("Quit", menu)
        act_quit.triggered.connect(on_quit)
        menu.addAction(act_quit)

        self.setContextMenu(menu)
