"""Clipboard & Shelf tabs for Kitodama Control Centre."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from hitodama_agy.hivemind import HiveMindStore
from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    GOLD_ACCENT,
    GOLD_INK,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
    TILE_SUB_BG,
    make_vector_icon,
)


class ClipboardTab(QWidget):
    """Live clipboard history watcher with search, filter pills, preview, and Hive Mind save."""

    def __init__(self, store: HiveMindStore) -> None:
        super().__init__()
        self.store = store
        self._history: list[str] = []
        self._filter = "All"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Search + Filter row
        top = QHBoxLayout()
        top.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search clipboard history...")
        self.search_input.setStyleSheet(
            f"QLineEdit {{ background: {TILE_BG}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; padding: 6px 10px; "
            f"font-size: 11px; }}"
        )
        self.search_input.textChanged.connect(self._render_list)
        top.addWidget(self.search_input, 1)

        self._filter_btns: dict[str, QPushButton] = {}
        for name in ("All", "Text", "Links"):
            btn = QPushButton(name)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c, n=name: self._set_filter(n))
            self._filter_btns[name] = btn
            top.addWidget(btn)
        root.addLayout(top)

        # Split body: history list + preview
        body = QHBoxLayout()
        body.setSpacing(8)

        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(
            f"""
            QListWidget {{
                background: {TILE_BG};
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 14px;
                padding: 4px;
                font-size: 11px;
            }}
            QListWidget::item {{
                padding: 6px 8px;
                border-radius: 8px;
            }}
            QListWidget::item:selected {{
                background: rgba(206, 173, 96, 0.22);
                color: {GOLD_ACCENT};
            }}
            """
        )
        self.list_widget.currentRowChanged.connect(self._on_select)
        body.addWidget(self.list_widget, 2)

        preview_card = QFrame()
        preview_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 14px;"
        )
        p_lay = QVBoxLayout(preview_card)
        p_lay.setContentsMargins(10, 10, 10, 10)
        p_lay.setSpacing(6)

        self.preview_text = QTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setPlaceholderText("Select an item to preview...")
        self.preview_text.setStyleSheet(
            f"QTextEdit {{ background: {TILE_SUB_BG}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; "
            f"font-size: 11px; padding: 6px; }}"
        )
        p_lay.addWidget(self.preview_text, 1)

        self.meta_lbl = QLabel("0 chars")
        self.meta_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none;")
        p_lay.addWidget(self.meta_lbl)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        btn_copy = QPushButton("Copy")
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 9px; padding: 4px 12px; font-size: 11px; font-weight: 700; }}"
        )
        btn_copy.clicked.connect(self._copy_selected)

        btn_save = QPushButton("Save Hive")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setStyleSheet(
            f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
            f"border-radius: 9px; padding: 4px 10px; font-size: 11px; }}"
        )
        btn_save.clicked.connect(self._save_selected)

        btn_clear = QPushButton("Clear")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setStyleSheet(
            f"QPushButton {{ background: #202020; color: {TEXT_MUTED}; border: none; "
            f"border-radius: 9px; padding: 4px 10px; font-size: 11px; }}"
        )
        btn_clear.clicked.connect(self._clear_history)

        btns.addWidget(btn_copy)
        btns.addWidget(btn_save)
        btns.addWidget(btn_clear)
        p_lay.addLayout(btns)
        body.addWidget(preview_card, 3)
        root.addLayout(body, 1)

        self._set_filter("All")
        cb = QApplication.clipboard()
        if cb is not None:
            cb.dataChanged.connect(self.capture_clipboard)
            self.capture_clipboard()

    def _set_filter(self, name: str) -> None:
        self._filter = name
        for k, btn in self._filter_btns.items():
            active = k == name
            btn.setStyleSheet(
                f"QPushButton {{ background: {GOLD_ACCENT if active else TILE_BG}; "
                f"color: {GOLD_INK if active else TEXT_MUTED}; "
                f"border: 1px solid {GOLD_ACCENT if active else BORDER_SUBTLE}; "
                f"border-radius: 11px; padding: 4px 10px; font-size: 11px; font-weight: 600; }}"
            )
        self._render_list()

    def capture_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is None:
            return
        text = cb.text().strip()
        if not text:
            return
        if text in self._history:
            self._history.remove(text)
        self._history.insert(0, text)
        self._history = self._history[:50]
        self._render_list()

    def _filtered_items(self) -> list[str]:
        q = self.search_input.text().strip().lower()
        out: list[str] = []
        for item in self._history:
            is_link = item.startswith(("http://", "https://"))
            if self._filter == "Links" and not is_link:
                continue
            if self._filter == "Text" and is_link:
                continue
            if q and q not in item.lower():
                continue
            out.append(item)
        return out

    def _render_list(self) -> None:
        self.list_widget.clear()
        items = self._filtered_items()
        if not items:
            empty = QListWidgetItem("Clipboard empty · copy text or links")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_widget.addItem(empty)
            return
        for entry in items:
            one_line = entry.replace("\n", " ")[:48]
            self.list_widget.addItem(QListWidgetItem(one_line))
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _on_select(self, row: int) -> None:
        items = self._filtered_items()
        if 0 <= row < len(items):
            txt = items[row]
            self.preview_text.setPlainText(txt)
            self.meta_lbl.setText(f"{len(txt)} chars · {len(txt.splitlines())} lines")
        else:
            self.preview_text.clear()
            self.meta_lbl.setText("0 chars")

    def _copy_selected(self) -> None:
        txt = self.preview_text.toPlainText()
        cb = QApplication.clipboard()
        if txt and cb is not None:
            cb.setText(txt)

    def _save_selected(self) -> None:
        txt = self.preview_text.toPlainText().strip()
        if txt:
            title = txt.splitlines()[0][:40] or "Clipboard Note"
            self.store.save_memory(kind="note", title=title, content=txt, tags=["clipboard"])
            self.meta_lbl.setText("Saved to Hive Mind ✓")

    def _clear_history(self) -> None:
        self._history.clear()
        self._render_list()


class ShelfTab(QWidget):
    """Drag-and-drop quick file shelf for Kitodama."""

    def __init__(self, initial_items: list[str] | None = None, on_change: object = None) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self._items: list[str] = list(initial_items or [])
        self._on_change = on_change
        self._category = "All"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Top search + filter bar
        top = QHBoxLayout()
        top.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search the shelf or drop files here...")
        self.search_input.setStyleSheet(
            f"QLineEdit {{ background: {TILE_BG}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; padding: 6px 10px; "
            f"font-size: 11px; }}"
        )
        self.search_input.textChanged.connect(self._render)
        top.addWidget(self.search_input, 1)

        self._cat_btns: dict[str, QPushButton] = {}
        for cat in ("All", "Images", "Docs"):
            btn = QPushButton(cat)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c, c=cat: self._set_category(c))
            self._cat_btns[cat] = btn
            top.addWidget(btn)
        root.addLayout(top)

        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(
            f"""
            QListWidget {{
                background: {TILE_BG};
                color: {TEXT_PRIMARY};
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 14px;
                padding: 6px;
                font-size: 11px;
            }}
            QListWidget::item {{ padding: 6px 8px; border-radius: 8px; }}
            QListWidget::item:selected {{
                background: rgba(206, 173, 96, 0.22);
                color: {GOLD_ACCENT};
            }}
            """
        )
        self.list_widget.itemDoubleClicked.connect(self._open_selected)
        root.addWidget(self.list_widget, 1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        btn_add = QPushButton("+ Add File")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.setStyleSheet(
            f"QPushButton {{ background: {GOLD_ACCENT}; color: {GOLD_INK}; border: none; "
            f"border-radius: 9px; padding: 5px 12px; font-size: 11px; font-weight: 700; }}"
        )
        btn_add.clicked.connect(self._pick_file)

        btn_open = QPushButton("Open")
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.setStyleSheet(
            f"QPushButton {{ background: #202020; color: {TEXT_PRIMARY}; border: none; "
            f"border-radius: 9px; padding: 5px 12px; font-size: 11px; }}"
        )
        btn_open.clicked.connect(self._open_selected)

        btn_rm = QPushButton("Remove")
        btn_rm.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_rm.setStyleSheet(
            f"QPushButton {{ background: #202020; color: {TEXT_MUTED}; border: none; "
            f"border-radius: 9px; padding: 5px 12px; font-size: 11px; }}"
        )
        btn_rm.clicked.connect(self._remove_selected)

        hint = QLabel("Drag files onto Shelf")
        hint.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px;")

        footer.addWidget(btn_add)
        footer.addWidget(btn_open)
        footer.addWidget(btn_rm)
        footer.addStretch(1)
        footer.addWidget(hint)
        root.addLayout(footer)

        self._set_category("All")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and local not in self._items:
                self._items.insert(0, local)
        self._notify_change()
        self._render()

    def _set_category(self, cat: str) -> None:
        self._category = cat
        for k, btn in self._cat_btns.items():
            active = k == cat
            btn.setStyleSheet(
                f"QPushButton {{ background: {GOLD_ACCENT if active else TILE_BG}; "
                f"color: {GOLD_INK if active else TEXT_MUTED}; "
                f"border: 1px solid {GOLD_ACCENT if active else BORDER_SUBTLE}; "
                f"border-radius: 11px; padding: 4px 10px; font-size: 11px; font-weight: 600; }}"
            )
        self._render()

    def _filtered(self) -> list[str]:
        q = self.search_input.text().strip().lower()
        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        doc_exts = {".pdf", ".md", ".txt", ".docx", ".xlsx", ".csv", ".py"}
        out: list[str] = []
        for p_str in self._items:
            p = Path(p_str)
            ext = p.suffix.lower()
            if self._category == "Images" and ext not in img_exts:
                continue
            if self._category == "Docs" and ext not in doc_exts:
                continue
            if q and q not in p.name.lower() and q not in p_str.lower():
                continue
            out.append(p_str)
        return out

    def _render(self) -> None:
        self.list_widget.clear()
        items = self._filtered()
        if not items:
            empty = QListWidgetItem("Drop files here or click + Add File to pin")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_widget.addItem(empty)
            return
        file_icon = make_vector_icon("file", GOLD_ACCENT, 14)
        for p_str in items:
            p = Path(p_str)
            item = QListWidgetItem(file_icon, f"  {p.name}   ·   {p_str}")
            item.setData(Qt.ItemDataRole.UserRole, p_str)
            self.list_widget.addItem(item)

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add file to Kitodama Shelf")
        if path and path not in self._items:
            self._items.insert(0, path)
            self._notify_change()
            self._render()

    def _open_selected(self) -> None:
        cur = self.list_widget.currentItem()
        if cur is None:
            return
        p_str = str(cur.data(Qt.ItemDataRole.UserRole) or "")
        if p_str and os.path.exists(p_str):
            os.startfile(p_str)

    def _remove_selected(self) -> None:
        cur = self.list_widget.currentItem()
        if cur is None:
            return
        p_str = str(cur.data(Qt.ItemDataRole.UserRole) or "")
        if p_str in self._items:
            self._items.remove(p_str)
            self._notify_change()
            self._render()

    def _notify_change(self) -> None:
        if callable(self._on_change):
            self._on_change(list(self._items))
