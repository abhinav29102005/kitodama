"""Pure-black Kitodama palette, shared widget helpers, and persistent settings."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QScrollArea, QWidget

PURE_BLACK = "#000000"
TILE_BG = "#141414"
TILE_SUB_BG = "#0B0B0B"
TILE_HOVER = "#1E1E1E"
BORDER_SUBTLE = "#242424"
BORDER_STRONG = "#333333"
TEXT_PRIMARY = "#F4F5F8"
TEXT_MUTED = "#8A92A3"
GOLD_ACCENT = "#CEAD60"
GOLD_BG = "rgba(206, 173, 96, 0.16)"
GOLD_INK = "#2A1D00"
GREEN_DONE = "#A3C97D"
MEDIA_BLUE = "#A4CCF2"
GPU_LAVENDER = "#D3A6ED"
SOUL_CYAN = "#8CD8FF"
COOL_CYAN = "#5CE1E6"
COOL_BG = "rgba(92, 225, 230, 0.15)"
DANGER_RED = "#E06C75"


def make_transparent_scroll(widget: QWidget) -> QScrollArea:
    """Wrap *widget* in a borderless transparent QScrollArea (no white corner artifacts)."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setStyleSheet(
        """
        QScrollArea {
            background: transparent;
            border: none;
        }
        QScrollBar:vertical {
            background: transparent;
            width: 6px;
            margin: 2px 0px;
        }
        QScrollBar::handle:vertical {
            background: #2C2C2C;
            border-radius: 3px;
            min-height: 20px;
        }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
            height: 0px;
        }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
            background: none;
        }
        """
    )
    scroll.viewport().setStyleSheet("background: transparent;")
    scroll.setWidget(widget)
    return scroll


def make_vector_icon(name: str, color: str = TEXT_PRIMARY, size: int = 16) -> QIcon:
    """Render a crisp monochrome UI vector icon (zero colored system emojis)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QColor(color)
    pen = QPen(
        c,
        max(1.4, size * 0.1),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    if name == "wifi":
        cx, cy = s * 0.5, s * 0.78
        for r_fac in (0.58, 0.36):
            r = s * r_fac
            p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 45 * 16, 90 * 16)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), s * 0.08, s * 0.08)
    elif name == "bluetooth":
        path = QPainterPath()
        path.moveTo(s * 0.36, s * 0.32)
        path.lineTo(s * 0.68, s * 0.65)
        path.lineTo(s * 0.5, s * 0.84)
        path.lineTo(s * 0.5, s * 0.16)
        path.lineTo(s * 0.68, s * 0.35)
        path.lineTo(s * 0.36, s * 0.68)
        p.drawPath(path)
    elif name in ("speaker", "volume"):
        poly = QPainterPath()
        poly.moveTo(s * 0.18, s * 0.4)
        poly.lineTo(s * 0.35, s * 0.4)
        poly.lineTo(s * 0.54, s * 0.24)
        poly.lineTo(s * 0.54, s * 0.76)
        poly.lineTo(s * 0.35, s * 0.6)
        poly.lineTo(s * 0.18, s * 0.6)
        poly.closeSubpath()
        p.drawPath(poly)
        p.drawArc(QRectF(s * 0.52, s * 0.33, s * 0.24, s * 0.34), -55 * 16, 110 * 16)
        p.drawArc(QRectF(s * 0.54, s * 0.2, s * 0.36, s * 0.6), -55 * 16, 110 * 16)
    elif name in ("dnd", "sleep"):
        path = QPainterPath()
        path.addEllipse(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        cut = QPainterPath()
        cut.addEllipse(QRectF(s * 0.38, s * 0.14, s * 0.52, s * 0.52))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(path.subtracted(cut))
    elif name in ("night", "sun"):
        p.drawEllipse(QRectF(s * 0.34, s * 0.34, s * 0.32, s * 0.32))
        for ang_x, ang_y in [
            (0, -1),
            (0, 1),
            (-1, 0),
            (1, 0),
            (0.7, 0.7),
            (-0.7, -0.7),
            (0.7, -0.7),
            (-0.7, 0.7),
        ]:
            p.drawLine(
                QPointF(s * 0.5 + ang_x * s * 0.26, s * 0.5 + ang_y * s * 0.26),
                QPointF(s * 0.5 + ang_x * s * 0.38, s * 0.5 + ang_y * s * 0.38),
            )
    elif name == "theme":
        p.drawEllipse(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        p.setBrush(c)
        p.drawPie(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6), 90 * 16, 180 * 16)
    elif name == "music":
        p.drawLine(QPointF(s * 0.38, s * 0.68), QPointF(s * 0.38, s * 0.25))
        p.drawLine(QPointF(s * 0.72, s * 0.62), QPointF(s * 0.72, s * 0.2))
        p.drawLine(QPointF(s * 0.38, s * 0.25), QPointF(s * 0.72, s * 0.2))
        p.setBrush(c)
        p.drawEllipse(QPointF(s * 0.31, s * 0.71), s * 0.09, s * 0.07)
        p.drawEllipse(QPointF(s * 0.65, s * 0.65), s * 0.09, s * 0.07)
    elif name == "mic":
        p.drawRoundedRect(QRectF(s * 0.38, s * 0.16, s * 0.24, s * 0.42), s * 0.12, s * 0.12)
        p.drawArc(QRectF(s * 0.26, s * 0.34, s * 0.48, s * 0.36), 180 * 16, 180 * 16)
        p.drawLine(QPointF(s * 0.5, s * 0.7), QPointF(s * 0.5, s * 0.85))
    elif name == "circle":
        p.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64))
        p.drawEllipse(QRectF(s * 0.38, s * 0.38, s * 0.24, s * 0.24))
    elif name == "pen":
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.72, s * 0.22))
        p.drawLine(QPointF(s * 0.62, s * 0.18), QPointF(s * 0.82, s * 0.34))
    elif name == "lock":
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.46, s * 0.52, s * 0.36), s * 0.08, s * 0.08)
        p.drawArc(QRectF(s * 0.34, s * 0.18, s * 0.32, s * 0.36), 0, 180 * 16)
    elif name == "unlock":
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.46, s * 0.52, s * 0.36), s * 0.08, s * 0.08)
        p.drawArc(QRectF(s * 0.34, s * 0.18, s * 0.32, s * 0.36), 25 * 16, 155 * 16)
    elif name == "restart":
        p.drawArc(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6), 40 * 16, 285 * 16)
        p.drawLine(QPointF(s * 0.72, s * 0.18), QPointF(s * 0.78, s * 0.34))
        p.drawLine(QPointF(s * 0.78, s * 0.34), QPointF(s * 0.62, s * 0.34))
    elif name == "power":
        p.drawArc(QRectF(s * 0.22, s * 0.24, s * 0.56, s * 0.56), 125 * 16, 290 * 16)
        p.drawLine(QPointF(s * 0.5, s * 0.16), QPointF(s * 0.5, s * 0.48))
    elif name == "file":
        path = QPainterPath()
        path.moveTo(s * 0.26, s * 0.18)
        path.lineTo(s * 0.58, s * 0.18)
        path.lineTo(s * 0.74, s * 0.34)
        path.lineTo(s * 0.74, s * 0.82)
        path.lineTo(s * 0.26, s * 0.82)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "chevron_up":
        p.drawLine(QPointF(s * 0.24, s * 0.62), QPointF(s * 0.5, s * 0.36))
        p.drawLine(QPointF(s * 0.5, s * 0.36), QPointF(s * 0.76, s * 0.62))
    elif name == "cool":
        # Crisp 6-point crystal / snowflake glyph
        cx, cy, r = s * 0.5, s * 0.5, s * 0.34
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
        dx, dy = r * 0.866, r * 0.5
        p.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
        p.drawLine(QPointF(cx - dx, cy + dy), QPointF(cx + dx, cy - dy))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), s * 0.08, s * 0.08)

    p.end()
    return QIcon(pix)


@dataclass
class KitodamaSettings:
    """Persisted user preferences for the Kitodama island and loadout."""

    pinned: bool = False
    island_x: int | None = None
    island_y: int = 0
    model: str = "gemini-4-hydrogen-medium"
    personality: str = "Direct"
    whisper_model: str = "base.en"
    pomodoro_minutes: int = 5
    dnd_enabled: bool = False
    cool_mode: bool = False
    active_mode: str = "balanced"
    starred_apps: list[str] = field(
        default_factory=lambda: ["chrome", "vscode", "terminal", "notepad"]
    )
    recent_apps: list[str] = field(default_factory=list)
    shelf_items: list[str] = field(default_factory=list)
    wallpaper_folder: str = r"C:\Windows\Web\Wallpaper"

    @classmethod
    def default_path(cls) -> Path:
        return Path.home() / ".gemini" / "antigravity" / "hivemind" / "kitodama_settings.json"

    @classmethod
    def load(cls, path: Path | None = None) -> KitodamaSettings:
        target = path or cls.default_path()
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return cls()
            known = {f for f in cls.__dataclass_fields__}
            filtered = {k: v for k, v in raw.items() if k in known}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self, path: Path | None = None) -> None:
        target = path or self.default_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
