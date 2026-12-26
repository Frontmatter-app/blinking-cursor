"""Pluggable Corkboard / Chapter Outliner & Page Sorter (F5)."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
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

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book, Page
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.nw_tags.parser import parse_tag_line
from blinking_cursor.features.quick_jump import extract_page_synopsis
from blinking_cursor.ui.theme import current_palette, sans_font, serif_font

_RX_SYNOPSIS_LINE = re.compile(r"^\s*%(?:synopsis|short)\s*:.*$", re.IGNORECASE)


def set_page_synopsis(content: str, synopsis: str) -> str:
    """Update or insert the %Synopsis: line on a page cleanly."""
    clean = " ".join(synopsis.strip().splitlines()).strip()
    lines = content.splitlines()
    out: list[str] = []
    replaced = False

    for line in lines:
        if _RX_SYNOPSIS_LINE.match(line):
            if not replaced and clean:
                out.append(f"%Synopsis: {clean}")
                replaced = True
            continue
        out.append(line)

    if not replaced and clean:
        insert_at = 0
        for idx, line in enumerate(out):
            s = line.strip()
            if s.startswith("#"):
                insert_at = idx + 1
                break
        out.insert(insert_at, f"%Synopsis: {clean}")

    return "\n".join(out) + ("\n" if out else "")


def _page_card_summary(book: Book, page: Page) -> tuple[str, str, str]:
    """Return (title, meta_line, synopsis) for a page card."""
    title = ""
    tags: list[str] = []
    words = 0
    for raw in page.content.splitlines():
        s = raw.strip()
        if not s:
            continue
        if not title and s.startswith("#"):
            title = s.lstrip("#!").strip()
        if s.startswith("@"):
            for occ in parse_tag_line(s, page_index=page.index):
                if occ.keyword != "@type":
                    tags.append(f"{occ.keyword}: {occ.value}")
            continue
        if s.startswith("%"):
            continue
        words += len(s.split())

    pnum = book.display_page_number(page.index) or f"#{page.index + 1}"
    display_title = title or page.section or tr("quick_jump.page_prefix", num=pnum)
    synopsis = extract_page_synopsis(page.content)
    tag_part = f"  ·  {', '.join(tags[:3])}" if tags else ""
    page_lbl = tr("quick_jump.page_prefix", num=pnum)
    words_lbl = tr("focus.word_count", count=f"{words:,}")
    meta = f"{page_lbl}  ·  {words_lbl}{tag_part}"
    return display_title, meta, synopsis


class CorkboardDialog(QDialog):
    """Tactile index-card outliner and drag-and-drop page sorter."""

    def __init__(
        self,
        book: Book,
        manager: PluginManager,
        book_view: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._book = book
        self._manager = manager
        self._book_view = book_view
        self._filter_mode = "all"
        self._loading_synopsis = False
        self.jumped_page: int | None = None

        self.setWindowTitle(tr("corkboard.window_title", title=book.title))
        self.setModal(True)
        self.resize(780, 560)

        pal = current_palette()
        self.setStyleSheet(
            f"""
            QDialog {{ background: {pal.studio_bg}; color: {pal.ink}; }}
            QLineEdit, QTextEdit, QListWidget {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 6px 8px;
            }}
            QListWidget::item {{
                background: {pal.paper_bg};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 8px 10px;
                margin: 3px 2px;
            }}
            QListWidget::item:selected {{
                background: {pal.selection_bg};
                color: {pal.ink};
                border-color: {pal.ink_muted};
            }}
            QPushButton {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 5px;
                padding: 5px 10px;
            }}
            QPushButton:hover {{ background: {pal.surface_elevated}; }}
            QPushButton[active="true"] {{
                background: {pal.ink};
                color: {pal.paper_bg};
                border-color: {pal.ink};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Filter + search row
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText(tr("corkboard.search_placeholder"))
        self.search_input.setFont(sans_font(12))
        self.search_input.textChanged.connect(lambda _: self._populate())
        top_row.addWidget(self.search_input, 1)

        self._filter_btns: dict[str, QPushButton] = {}
        for key, label_key in (
            ("all", "corkboard.filter_all"),
            ("body", "corkboard.filter_body"),
            ("front_matter", "corkboard.filter_front"),
        ):
            btn = QPushButton(tr(label_key), self)
            btn.setFont(sans_font(11))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._set_filter(k))
            self._filter_btns[key] = btn
            top_row.addWidget(btn)
        root.addLayout(top_row)

        # Main split: draggable page cards on left, synopsis & actions on right
        body_row = QHBoxLayout()
        body_row.setSpacing(12)

        self.card_list = QListWidget(self)
        self.card_list.setFont(sans_font(11))
        self.card_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.card_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.card_list.model().rowsMoved.connect(self._on_rows_moved)
        self.card_list.currentRowChanged.connect(self._on_selection_changed)
        self.card_list.itemDoubleClicked.connect(self._on_jump_clicked)
        body_row.addWidget(self.card_list, 3)

        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        self._detail_title = QLabel("", self)
        self._detail_title.setFont(serif_font(15, bold=True))
        self._detail_title.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        self._detail_title.setWordWrap(True)
        right_col.addWidget(self._detail_title)

        syn_lbl = QLabel(tr("corkboard.synopsis_label"), self)
        syn_lbl.setFont(sans_font(10, bold=True))
        syn_lbl.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        right_col.addWidget(syn_lbl)

        self.synopsis_edit = QTextEdit(self)
        self.synopsis_edit.setFont(sans_font(12))
        self.synopsis_edit.setPlaceholderText(tr("corkboard.synopsis_placeholder"))
        self.synopsis_edit.textChanged.connect(self._on_synopsis_edited)
        right_col.addWidget(self.synopsis_edit, 1)

        order_row = QHBoxLayout()
        order_row.setSpacing(6)
        self.move_up_btn = QPushButton(tr("corkboard.move_up"), self)
        self.move_up_btn.setFont(sans_font(11))
        self.move_up_btn.clicked.connect(lambda: self._move_selected(-1))
        order_row.addWidget(self.move_up_btn)

        self.move_down_btn = QPushButton(tr("corkboard.move_down"), self)
        self.move_down_btn.setFont(sans_font(11))
        self.move_down_btn.clicked.connect(lambda: self._move_selected(+1))
        order_row.addWidget(self.move_down_btn)
        right_col.addLayout(order_row)

        self.jump_btn = QPushButton(tr("corkboard.jump"), self)
        self.jump_btn.setFont(sans_font(11, bold=True))
        self.jump_btn.clicked.connect(self._on_jump_clicked)
        right_col.addWidget(self.jump_btn)

        body_row.addLayout(right_col, 2)
        root.addLayout(body_row, 1)

        self._set_filter("all")

    def _set_filter(self, mode: str) -> None:
        self._filter_mode = mode
        for key, btn in self._filter_btns.items():
            btn.setProperty("active", "true" if key == mode else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        can_reorder = mode == "all" and not self.search_input.text().strip()
        self.card_list.setDragEnabled(can_reorder)
        self.move_up_btn.setEnabled(can_reorder)
        self.move_down_btn.setEnabled(can_reorder)
        self._populate()

    def _populate(self, *, select_page_index: int | None = None) -> None:
        needle = self.search_input.text().strip().lower()
        can_reorder = self._filter_mode == "all" and not needle
        self.card_list.setDragEnabled(can_reorder)
        self.move_up_btn.setEnabled(can_reorder)
        self.move_down_btn.setEnabled(can_reorder)

        self.card_list.blockSignals(True)
        self.card_list.clear()
        select_row = 0
        for pg in self._book.pages:
            if pg.kind == "endpaper":
                continue
            if self._filter_mode != "all" and pg.kind != self._filter_mode:
                continue
            title, meta, syn = _page_card_summary(self._book, pg)
            hay = f"{title} {meta} {syn}".lower()
            if needle and needle not in hay:
                continue
            lines = [title, meta]
            if syn:
                lines.append(syn[:110])
            item = QListWidgetItem("\n".join(lines))
            item.setData(Qt.ItemDataRole.UserRole, pg.index)
            self.card_list.addItem(item)
            if select_page_index is not None and pg.index == select_page_index:
                select_row = self.card_list.count() - 1
        self.card_list.blockSignals(False)

        if self.card_list.count() > 0:
            self.card_list.setCurrentRow(select_row)
            self._on_selection_changed(select_row)
        else:
            self._detail_title.setText("")
            self._loading_synopsis = True
            self.synopsis_edit.clear()
            self._loading_synopsis = False

    def _selected_page_index(self) -> int | None:
        item = self.card_list.currentItem()
        if item is None:
            return None
        val = item.data(Qt.ItemDataRole.UserRole)
        return int(val) if val is not None else None

    def _on_selection_changed(self, _row: int) -> None:
        p_idx = self._selected_page_index()
        if p_idx is None or not (0 <= p_idx < self._book.page_count):
            return
        pg = self._book.pages[p_idx]
        title, _, syn = _page_card_summary(self._book, pg)
        self._detail_title.setText(title)
        self._loading_synopsis = True
        self.synopsis_edit.setPlainText(syn)
        self._loading_synopsis = False

    def _on_synopsis_edited(self) -> None:
        if self._loading_synopsis:
            return
        p_idx = self._selected_page_index()
        if p_idx is None or not (0 <= p_idx < self._book.page_count):
            return
        pg = self._book.pages[p_idx]
        updated = set_page_synopsis(pg.content, self.synopsis_edit.toPlainText())
        if updated != pg.content:
            self._manager.repository.save_page(self._book, p_idx, updated)
            self._manager.events.emit(
                "page.saved", book=self._book, page_index=p_idx, content=updated
            )
            item = self.card_list.currentItem()
            if item is not None:
                title, meta, syn = _page_card_summary(self._book, pg)
                lines = [title, meta] + ([syn[:110]] if syn else [])
                item.setText("\n".join(lines))

    def _commit_list_order(self) -> None:
        if self._filter_mode != "all" or self.search_input.text().strip():
            return
        has_endpaper = bool(self._book.pages and self._book.pages[0].kind == "endpaper")
        new_order: list[int] = [0] if has_endpaper else []
        for row in range(self.card_list.count()):
            item = self.card_list.item(row)
            if item is not None:
                new_order.append(int(item.data(Qt.ItemDataRole.UserRole)))
        if len(new_order) != self._book.page_count:
            return
        cur_old = self._selected_page_index()
        if self._manager.repository.reorder_pages(self._book, new_order):
            self._manager.events.emit("pages.reordered", book=self._book)
            self._manager.events.emit("page.inserted", book=self._book, page_index=0)
            new_sel = new_order.index(cur_old) if cur_old in new_order else None
            self._populate(select_page_index=new_sel)
            if self._book_view is not None and getattr(self._book_view, "book", None) is not None:
                self._book_view.open_book(self._book)

    def _on_rows_moved(self, *_args: Any) -> None:
        self._commit_list_order()

    def _move_selected(self, delta: int) -> None:
        p_idx = self._selected_page_index()
        if p_idx is None:
            return
        target = p_idx + delta
        min_idx = 1 if (self._book.pages and self._book.pages[0].kind == "endpaper") else 0
        if not (min_idx <= target < self._book.page_count):
            return
        if self._manager.repository.move_page(self._book, p_idx, target):
            self._manager.events.emit("pages.reordered", book=self._book)
            self._manager.events.emit("page.inserted", book=self._book, page_index=target)
            self._populate(select_page_index=target)
            if self._book_view is not None and getattr(self._book_view, "book", None) is not None:
                self._book_view.open_book(self._book)

    def _on_jump_clicked(self, *_args: Any) -> None:
        p_idx = self._selected_page_index()
        if p_idx is not None:
            self.jumped_page = p_idx
            if self._book_view is not None and hasattr(self._book_view, "go_to_page"):
                self._book_view.go_to_page(p_idx)
            self.accept()


class CorkboardPlugin:
    """Adds F5 Outline & Page Sorter corkboard to open books and the Shelf context menu."""

    name = "corkboard"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def open_dialog(self, parent: Any, book: Book, *, book_view: Any = None) -> int | None:
        if self._manager is None:
            return None
        dlg = CorkboardDialog(book, self._manager, book_view=book_view, parent=parent)
        dlg.exec()
        return dlg.jumped_page

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        sc = QShortcut(QKeySequence("F5"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.open_dialog(book_view, book, book_view=book_view))

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> CorkboardPlugin:
    return CorkboardPlugin()
