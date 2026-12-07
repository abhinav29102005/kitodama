"""Pure-black Kitodama palette, shared widget helpers, and persistent settings."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt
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
        """
    )
    scroll.viewport().setStyleSheet("background: transparent;")
    scroll.setWidget(widget)
    return scroll


@dataclass
class KitodamaSettings:
    """Persisted user preferences for the Kitodama island and loadout."""

    pinned: bool = False
    island_x: int | None = None
    island_y: int = 0
    model: str = "gemini-4-hydrogen-high"
    personality: str = "Direct"
    whisper_model: str = "base.en"
    pomodoro_minutes: int = 5
    dnd_enabled: bool = False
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
