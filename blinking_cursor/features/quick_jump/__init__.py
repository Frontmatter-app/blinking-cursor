"""Pluggable Quick Jump overlay (Ctrl+G): jump to any chapter, front-matter section, or @tag."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.ui.theme import current_palette, sans_font


def extract_page_synopsis(content: str) -> str:
    """Return the first %Synopsis: or %Short: summary on a page, if present."""
    for raw in content.splitlines():
        s = raw.strip()
        low = s.lower()
        if low.startswith("%synopsis:") or low.startswith("%short:"):
            summary = s.split(":", 1)[1].strip()
            if summary:
                return summary
    return ""


def collect_jump_entries(
    book: Book,
    plugins: PluginManager,
) -> list[tuple[str, int]]:
    """Build searchable list of (display_label, page_index) from headings, synopses, and @tags."""
    entries: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()

    for page in book.pages:
        pnum = book.display_page_number(page.index) or f"#{page.index + 1}"
        page_tag = tr("quick_jump.page_prefix", num=pnum)
        synopsis = extract_page_synopsis(page.content)
        syn_suffix = f"  —  {synopsis[:64]}" if synopsis else ""
        # Headings on this page
        found_heading = False
        for line in page.content.splitlines():
            s = line.strip()
            if s.startswith("#"):
                heading = s.lstrip("#!").strip()
                if heading:
                    label = f"{heading}   ·   {page_tag}{syn_suffix}"
                    if (label, page.index) not in seen:
                        entries.append((label, page.index))
                        seen.add((label, page.index))
                    found_heading = True
                    syn_suffix = ""
        if not found_heading and page.section:
            label = f"{page.section}   ·   {page_tag}{syn_suffix}"
            if (label, page.index) not in seen:
                entries.append((label, page.index))
                seen.add((label, page.index))
        elif not found_heading and synopsis:
            label = f"{synopsis[:72]}   ·   {page_tag}"
            if (label, page.index) not in seen:
                entries.append((label, page.index))
                seen.add((label, page.index))

    # Include live story @tags if nw_tags plugin is active
    tag_index = plugins.state.services.get("nw_tags")
    if tag_index is not None:
        for occ in tag_index.get_occurrences(book.id):
            pnum = book.display_page_number(occ.page_index) or f"#{occ.page_index + 1}"
            page_tag = tr("quick_jump.page_prefix", num=pnum)
            label = f"{occ.keyword}: {occ.value}   ·   {page_tag}"
            if (label, occ.page_index) not in seen:
                entries.append((label, occ.page_index))
                seen.add((label, occ.page_index))

    return entries


def collect_bible_entries(
    book: Book,
    plugins: PluginManager,
) -> list[tuple[str, Any]]:
    """Return optional Note card jump targets as (label, BibleCard)."""
    bible = plugins.state.services.get("story_bible")
    if bible is None or not hasattr(bible, "list_cards"):
        return []
    out: list[tuple[str, Any]] = []
    for card in bible.list_cards(book):
        badge = card.group or tr("bible.tab.notes")
        out.append((f"{card.title}   ·   {badge}", card))
    return out


class QuickJumpDialog(QDialog):
    """Minimalistic, dismissible chapter/section/@tag/Story Bible jumper."""

    def __init__(
        self,
        book: Book,
        plugins: PluginManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("quick_jump.title"))
        self.setModal(True)
        self.resize(420, 340)
        self.selected_page: int | None = None
        self.selected_card: Any | None = None
        self._entries: list[tuple[str, int | None, Any | None]] = [
            (label, idx, None) for label, idx in collect_jump_entries(book, plugins)
        ] + [(label, None, card) for label, card in collect_bible_entries(book, plugins)]

        pal = current_palette()
        self.setStyleSheet(
            f"""
            QDialog {{ background: {pal.studio_bg}; color: {pal.ink}; }}
            QLineEdit {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 8px 10px;
            }}
            QListWidget {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 4px;
            }}
            QListWidget::item {{
                padding: 6px 8px;
                border-radius: 4px;
            }}
            QListWidget::item:selected {{
                background: {pal.ink};
                color: {pal.paper_bg};
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.query = QLineEdit(self)
        self.query.setPlaceholderText(tr("quick_jump.placeholder"))
        self.query.setFont(sans_font(13))
        self.query.textChanged.connect(self._filter)
        self.query.returnPressed.connect(self._accept_current)
        layout.addWidget(self.query)

        self.list_widget = QListWidget(self)
        self.list_widget.setFont(sans_font(12))
        self.list_widget.itemActivated.connect(self._accept_item)
        layout.addWidget(self.list_widget, 1)

        self._filter("")
        self.query.setFocus()

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        self.list_widget.clear()
        for label, page_idx, card in self._entries:
            if not needle or needle in label.lower():
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, (page_idx, card))
                self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _accept_item(self, item: QListWidgetItem) -> None:
        page_idx, card = item.data(Qt.ItemDataRole.UserRole)
        self.selected_page = int(page_idx) if page_idx is not None else None
        self.selected_card = card
        self.accept()

    def _accept_current(self) -> None:
        item = self.list_widget.currentItem()
        if item is not None:
            self._accept_item(item)


class QuickJumpPlugin:
    """Binds Ctrl+G inside open books to jump cleanly to chapters, front matter, or @tags."""

    name = "quick_jump"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def open_jumper(self, book_view: Any, book: Book) -> int | None:
        if self._manager is None:
            return None
        dlg = QuickJumpDialog(book, self._manager, parent=book_view)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.selected_page is not None:
                if hasattr(book_view, "go_to_page"):
                    book_view.go_to_page(dlg.selected_page)
                return dlg.selected_page
            if dlg.selected_card is not None:
                bible = self._manager.state.services.get("story_bible")
                if bible is not None and hasattr(bible, "open_for_book_view"):
                    bible.open_for_book_view(book_view, book, card=dlg.selected_card)
        return None

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        sc = QShortcut(QKeySequence("Ctrl+G"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.open_jumper(book_view, book))

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.add_editor_enhancer(self.name, self._attach_editor)
        manager.state.services[self.name] = self

    def unregister(self, manager: PluginManager) -> None:
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> QuickJumpPlugin:
    return QuickJumpPlugin()
