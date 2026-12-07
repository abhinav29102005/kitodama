"""Hitodama-style Circle-to-Ask fullscreen screen freeze & region capture overlay."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from PIL import Image, ImageGrab
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget


def crop_screenshot(
    source_image: Image.Image,
    bbox: tuple[int, int, int, int],
    output_dir: Path | None = None,
) -> Path:
    """Crop a Pillow screenshot to (left, top, right, bottom) and save as PNG."""
    left, top, right, bottom = bbox
    width, height = source_image.size
    clamped = (
        max(0, min(left, width - 1)),
        max(0, min(top, height - 1)),
        max(1, min(right, width)),
        max(1, min(bottom, height)),
    )
    if clamped[2] <= clamped[0] or clamped[3] <= clamped[1]:
        raise ValueError(f"Invalid crop region: {bbox}")

    dest_dir = output_dir if output_dir is not None else Path(tempfile.gettempdir())
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"hitodama_circle_{uuid.uuid4().hex[:8]}.png"
    cropped = source_image.crop(clamped)
    cropped.save(out_path, format="PNG")
    return out_path


class CircleAskOverlay(QWidget):
    """Fullscreen overlay allowing freehand circling of screen regions + prompt input."""

    captured = Signal(str, str)  # (image_path, prompt)
    voice_requested = Signal(str)  # (image_path)

    def __init__(self, captures_dir: Path) -> None:
        super().__init__()
        self.captures_dir = captures_dir
        self._screenshot: Image.Image | None = None
        self._bg_pixmap: QPixmap | None = None
        self._points: list[QPoint] = []
        self._drawing = False
        self._cropped_path: Path | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._ask_bar = QWidget(self)
        self._ask_bar.setVisible(False)
        self._ask_bar.setStyleSheet(
            """
            QWidget {
                background-color: #0B0D14;
                border: 1px solid #232836;
                border-radius: 10px;
                color: #F3EDDF;
            }
            QLineEdit {
                background-color: #121622;
                border: 1px solid #232836;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                color: #F3EDDF;
            }
            QPushButton {
                background-color: #121622;
                border: 1px solid #232836;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 11px;
                color: #F3EDDF;
            }
            QPushButton:hover {
                border-color: #8CD8FF;
            }
            """
        )
        bar_layout = QHBoxLayout(self._ask_bar)
        bar_layout.setContentsMargins(8, 6, 8, 6)
        bar_layout.setSpacing(6)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask about circled area (Enter)...")
        self._input.returnPressed.connect(self._submit_text)
        btn_voice = QPushButton("Speak")
        btn_voice.clicked.connect(self._submit_voice)
        btn_cancel = QPushButton("Esc")
        btn_cancel.clicked.connect(self.close)
        bar_layout.addWidget(self._input, 1)
        bar_layout.addWidget(btn_voice)
        bar_layout.addWidget(btn_cancel)

    def start_capture(self) -> None:
        """Freeze current primary screen and open the circle-to-ask overlay."""
        self._points = []
        self._drawing = False
        self._cropped_path = None
        self._ask_bar.setVisible(False)
        self._input.clear()

        self._screenshot = ImageGrab.grab()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self._bg_pixmap = screen.grabWindow(0)
            self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.activateWindow()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._bg_pixmap is not None:
            painter.drawPixmap(self.rect(), self._bg_pixmap)
        painter.fillRect(self.rect(), QColor(11, 13, 20, 110))

        if len(self._points) >= 2:
            path = QPainterPath()
            path.moveTo(self._points[0])
            for pt in self._points[1:]:
                path.lineTo(pt)
            pen = QPen(QColor("#8CD8FF"), 3.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPath(path)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._ask_bar.setVisible(False)
            self._points = [event.position().toPoint()]
            self._drawing = True
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drawing:
            self._points.append(event.position().toPoint())
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drawing:
            self._drawing = False
            self._points.append(event.position().toPoint())
            self.update()
            self._finalize_selection()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()

    def _finalize_selection(self) -> None:
        if self._screenshot is None or len(self._points) < 2:
            return
        xs = [p.x() for p in self._points]
        ys = [p.y() for p in self._points]
        dpr = self.devicePixelRatioF()
        bbox = (
            int(min(xs) * dpr),
            int(min(ys) * dpr),
            int(max(xs) * dpr),
            int(max(ys) * dpr),
        )
        if (bbox[2] - bbox[0]) < 12 or (bbox[3] - bbox[1]) < 12:
            return

        self._cropped_path = crop_screenshot(self._screenshot, bbox, self.captures_dir)
        bar_w, bar_h = 360, 44
        bx = max(16, min(max(xs) - bar_w // 2, self.width() - bar_w - 16))
        by = min(max(ys) + 12, self.height() - bar_h - 16)
        self._ask_bar.setGeometry(QRect(bx, by, bar_w, bar_h))
        self._ask_bar.setVisible(True)
        self._input.setFocus()

    def _submit_text(self) -> None:
        if self._cropped_path is None:
            return
        prompt = self._input.text().strip() or "Explain what is in this circled screen region."
        path_str = str(self._cropped_path)
        self.close()
        self.captured.emit(path_str, prompt)

    def _submit_voice(self) -> None:
        if self._cropped_path is None:
            return
        path_str = str(self._cropped_path)
        self.close()
        self.voice_requested.emit(path_str)
