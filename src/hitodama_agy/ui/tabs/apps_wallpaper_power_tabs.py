"""Apps, Wallpaper, and Power tabs matching Hitodama Control Centre."""

from __future__ import annotations

import ctypes
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy import pc_actions
from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    DANGER_RED,
    GOLD_ACCENT,
    GOLD_INK,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
    TILE_HOVER,
    TILE_SUB_BG,
    make_transparent_scroll,
    make_vector_icon,
)

_SPI_SETDESKWALLPAPER = 20
_SPIF_UPDATEINIFILE = 0x01
_SPIF_SENDCHANGE = 0x02


def apply_wallpaper(image_path: str) -> bool:
    """Apply desktop wallpaper on Windows using SystemParametersInfoW."""
    try:
        res = ctypes.windll.user32.SystemParametersInfoW(
            _SPI_SETDESKWALLPAPER,
            0,
            str(Path(image_path).resolve()),
            _SPIF_UPDATEINIFILE | _SPIF_SENDCHANGE,
        )
        return bool(res)
    except Exception:
        return False


def resolve_app_icon(app_name: str, provider: QFileIconProvider) -> QIcon:
    """Resolve the real Windows executable/shortcut icon for *app_name*."""
    key = app_name.strip().lower()
    special_paths: dict[str, list[Path]] = {
        "steam": [Path(r"C:\Program Files (x86)\Steam\steam.exe")],
        "edge": [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        ],
        "chrome": [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")],
        "discord": sorted(
            (Path.home() / "AppData" / "Local" / "Discord").glob("app-*/Discord.exe"),
            reverse=True,
        ),
        "youtube": [pc_actions.BRAVE_EXE],
        "calculator": [Path(r"C:\Windows\System32\calc.exe")],
        "powershell": [Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")],
        "settings": [Path(r"C:\Windows\ImmersiveControlPanel\SystemSettings.exe")],
        "files": [Path(r"C:\Windows\explorer.exe")],
    }
    for cand in special_paths.get(key, []):
        if cand.exists():
            icon = provider.icon(QFileInfo(str(cand)))
            if not icon.isNull():
                return icon

    if key in pc_actions.KNOWN_APPS:
        exe = pc_actions.KNOWN_APPS[key][0]
        p = Path(exe)
        if p.exists():
            return provider.icon(QFileInfo(str(p)))
        found = shutil.which(exe)
        if found:
            return provider.icon(QFileInfo(found))

    return provider.icon(QFileIconProvider.IconType.File)


class AppsTab(QWidget):
    """App launcher tab with real Windows app icons, search, Starred, Recent, and Applications."""

    def __init__(self, starred: list[str] | None = None) -> None:
        super().__init__()
        self._starred = list(starred or ["chrome", "vscode", "terminal", "notepad"])
        self._recent: list[str] = []
        self._icon_provider = QFileIconProvider()
        self._icon_cache: dict[str, QIcon] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search apps (Chrome, VS Code, Terminal...)")
        self.search_input.setStyleSheet(
            f"QLineEdit {{ background: {TILE_BG}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; padding: 7px 10px; "
            f"font-size: 11px; }}"
        )
        self.search_input.textChanged.connect(self._render)
        self.search_input.returnPressed.connect(self._launch_first_match)
        root.addWidget(self.search_input)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet(f"color: {GOLD_ACCENT}; font-size: 10px;")
        self.status_lbl.hide()
        root.addWidget(self.status_lbl)

        self._body = QWidget()
        self._body.setStyleSheet("background: transparent;")
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(0, 0, 0, 0)
        self._body_lay.setSpacing(8)
        root.addWidget(make_transparent_scroll(self._body), 1)

        self._render()

    def _all_apps(self) -> list[str]:
        names = sorted(pc_actions.KNOWN_APPS.keys())
        q = self.search_input.text().strip().lower()
        if not q:
            return names
        return [n for n in names if q in n.lower()]

    def _launch(self, app_name: str) -> None:
        res = pc_actions.launch_app(app_name)
        if app_name in self._recent:
            self._recent.remove(app_name)
        self._recent.insert(0, app_name)
        self._recent = self._recent[:6]
        self.status_lbl.setText(res)
        self.status_lbl.show()
        self._render()

    def _launch_first_match(self) -> None:
        matches = self._all_apps()
        if matches:
            self._launch(matches[0])
        elif self.search_input.text().strip():
            self._launch(self.search_input.text().strip())

    def _render(self) -> None:
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            if item is not None and (w := item.widget()) is not None:
                w.setParent(None)
                w.deleteLater()

        matches = self._all_apps()
        q = self.search_input.text().strip()

        if not q:
            self._add_section("STARRED", [a for a in self._starred if a in matches])
            if self._recent:
                self._add_section("RECENT", self._recent)
        self._add_section("APPLICATIONS", matches)
        self._body_lay.addStretch(1)

    def _add_section(self, title: str, names: list[str]) -> None:
        if not names:
            return
        hdr = QLabel(title)
        hdr.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 0.6px;"
        )
        self._body_lay.addWidget(hdr)

        grid_host = QWidget()
        grid_host.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)

        for idx, name in enumerate(names):
            display = name.replace("_", " ").title()
            btn = QPushButton(f"  {display}")
            icon = self._icon_cache.get(name)
            if icon is None:
                icon = resolve_app_icon(name, self._icon_provider)
                self._icon_cache[name] = icon
            btn.setIcon(icon)
            btn.setIconSize(QSize(20, 20))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: {TILE_BG};
                    color: {TEXT_PRIMARY};
                    border: 1px solid {BORDER_SUBTLE};
                    border-radius: 12px;
                    padding: 8px 10px;
                    text-align: left;
                    font-size: 11px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: {TILE_HOVER};
                    border-color: {GOLD_ACCENT};
                }}
                """
            )
            btn.clicked.connect(lambda _c, a=name: self._launch(a))
            grid.addWidget(btn, idx // 3, idx % 3)
        self._body_lay.addWidget(grid_host)


class WallpaperTab(QWidget):
    """Wallpaper browser & one-click Windows desktop background switcher."""

    def __init__(self, initial_folder: str = r"C:\Windows\Web\Wallpaper") -> None:
        super().__init__()
        self._folder = initial_folder
        self._images: list[Path] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(6)
        btn_recent = QPushButton("Windows Wallpapers")
        btn_recent.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_recent.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 11px; padding: 4px 10px; font-size: 11px; font-weight: 700; }}"
        )
        btn_recent.clicked.connect(lambda: self._load_folder(r"C:\Windows\Web\Wallpaper"))

        btn_pics = QPushButton("Pictures")
        btn_pics.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pics.setStyleSheet(
            f"QPushButton {{ background: {TILE_BG}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 11px; padding: 4px 10px; "
            f"font-size: 11px; font-weight: 600; }}"
        )
        btn_pics.clicked.connect(lambda: self._load_folder(str(Path.home() / "Pictures")))

        btn_pick = QPushButton("Folder...")
        btn_pick.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pick.setStyleSheet(
            f"QPushButton {{ background: {TILE_BG}; color: {TEXT_MUTED}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 11px; padding: 4px 10px; "
            f"font-size: 11px; }}"
        )
        btn_pick.clicked.connect(self._choose_folder)

        self.count_lbl = QLabel("0 pictures")
        self.count_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px;")

        top.addWidget(btn_recent)
        top.addWidget(btn_pics)
        top.addWidget(btn_pick)
        top.addWidget(self.count_lbl)
        top.addStretch(1)
        root.addLayout(top)

        self._grid_host = QWidget()
        self._grid_host.setStyleSheet("background: transparent;")
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        root.addWidget(make_transparent_scroll(self._grid_host), 1)

        self._load_folder(self._folder)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Wallpaper Folder", self._folder)
        if folder:
            self._load_folder(folder)

    def _load_folder(self, folder: str) -> None:
        self._folder = folder
        root_p = Path(folder)
        exts = {".jpg", ".jpeg", ".png", ".bmp"}
        found: list[Path] = []
        if root_p.exists():
            for p in root_p.rglob("*"):
                if p.is_file() and p.suffix.lower() in exts:
                    found.append(p)
                    if len(found) >= 12:
                        break
        self._images = found
        self.count_lbl.setText(f"{len(found)} pictures")
        self._render()

    def _render(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item is not None and (w := item.widget()) is not None:
                w.setParent(None)
                w.deleteLater()

        if not self._images:
            empty = QLabel("No wallpapers found in this folder.")
            empty.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px;")
            self._grid.addWidget(empty, 0, 0)
            return

        for idx, img_path in enumerate(self._images):
            card = QFrame()
            card.setStyleSheet(
                f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 12px;"
            )
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(6, 6, 6, 6)
            c_lay.setSpacing(4)

            thumb = QLabel()
            thumb.setFixedHeight(78)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setStyleSheet(f"background: {TILE_SUB_BG}; border-radius: 8px; border: none;")
            pix = QPixmap(str(img_path))
            if not pix.isNull():
                thumb.setPixmap(
                    pix.scaled(
                        150,
                        78,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            c_lay.addWidget(thumb)

            btn = QPushButton(f"Apply · {img_path.stem[:14]}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
                f"border-radius: 8px; padding: 4px 6px; font-size: 10px; font-weight: 600; }}"
                f"QPushButton:hover {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; }}"
            )
            btn.clicked.connect(lambda _c, p=str(img_path): self._apply(p))
            c_lay.addWidget(btn)
            self._grid.addWidget(card, idx // 3, idx % 3)

    def _apply(self, path: str) -> None:
        ok = apply_wallpaper(path)
        self.count_lbl.setText("Applied ✓" if ok else "Failed to apply")


class PowerTab(QWidget):
    """4-tile Power Control Centre tab matching Hitodama UI."""

    def __init__(self) -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)

        actions = [
            ("lock", "Lock", "Lock session immediately", False, self._lock),
            ("sleep", "Sleep", "Suspend PC to sleep", True, self._sleep),
            ("restart", "Restart", "Reboot Windows", True, self._restart),
            ("power", "Shut down", "Power off Windows", True, self._shutdown),
        ]
        for idx, (icon_name, title, sub, confirm, fn) in enumerate(actions):
            btn = QPushButton()
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(110)
            is_danger = title == "Shut down"
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: {TILE_BG};
                    border: 1px solid {BORDER_SUBTLE};
                    border-radius: 18px;
                    text-align: left;
                }}
                QPushButton:hover {{
                    background: {TILE_HOVER};
                    border-color: {DANGER_RED if is_danger else GOLD_ACCENT};
                }}
                """
            )
            lay = QVBoxLayout(btn)
            lay.setContentsMargins(18, 16, 18, 16)
            lay.setSpacing(4)
            ic = QLabel()
            ic.setPixmap(
                make_vector_icon(icon_name, DANGER_RED if is_danger else GOLD_ACCENT, 22).pixmap(
                    22, 22
                )
            )
            ic.setStyleSheet("background: transparent; border: none;")
            tl = QLabel(title)
            tl.setStyleSheet(
                f"font-size: 14px; font-weight: 700; color: {TEXT_PRIMARY}; "
                f"background: transparent;"
            )
            sl = QLabel(sub)
            sl.setStyleSheet(f"font-size: 11px; color: {TEXT_MUTED}; background: transparent;")
            lay.addWidget(ic)
            lay.addStretch(1)
            lay.addWidget(tl)
            lay.addWidget(sl)
            btn.clicked.connect(lambda _c, t=title, c=confirm, f=fn: self._trigger(t, c, f))
            grid.addWidget(btn, idx // 2, idx % 2)

    def _trigger(self, title: str, confirm: bool, fn: object) -> None:
        if confirm:
            ans = QMessageBox.question(
                self,
                f"Kitodama · {title}",
                f"Are you sure you want to {title.lower()} this PC?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        if callable(fn):
            fn()

    @staticmethod
    def _lock() -> None:
        ctypes.windll.user32.LockWorkStation()

    @staticmethod
    def _sleep() -> None:
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])

    @staticmethod
    def _restart() -> None:
        subprocess.Popen(["shutdown", "/r", "/t", "3"])

    @staticmethod
    def _shutdown() -> None:
        subprocess.Popen(["shutdown", "/s", "/t", "3"])
