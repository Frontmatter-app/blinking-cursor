"""Pluggable story @tag / @char / @location / ... feature plugin."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtGui import QColor, QFont, QTextCharFormat

from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.nw_tags.completer import attach_tag_completer
from blinking_cursor.features.nw_tags.hovercard import attach_tag_hover_card
from blinking_cursor.features.nw_tags.parser import (
    NW_KEYWORDS,
    NW_TAG_KEY,
    NW_VALID_KEYS,
    RX_TAG_LINE,
    TagIndex,
    TagOccurrence,
    parse_tag_line,
)
from blinking_cursor.ui.theme import current_palette

__all__ = [
    "NW_KEYWORDS",
    "NW_TAG_KEY",
    "NW_VALID_KEYS",
    "StoryTagsPlugin",
    "TagIndex",
    "TagOccurrence",
    "create_plugin",
    "parse_tag_line",
]


class StoryTagsPlugin:
    """Adds story @keyword highlighting, live book-wide TagIndex, and @ autocomplete."""

    name = "nw_tags"

    def __init__(self) -> None:
        self.index = TagIndex()
        self._format_cache: dict[str, tuple[QTextCharFormat, QTextCharFormat, QTextCharFormat]] = {}

    def _formats(self) -> tuple[QTextCharFormat, QTextCharFormat, QTextCharFormat]:
        pal = current_palette()
        cached = self._format_cache.get(pal.mode)
        if cached is not None:
            return cached
        kw_fmt = QTextCharFormat()
        kw_fmt.setForeground(QColor(pal.tag_keyword))
        kw_fmt.setFontWeight(QFont.Weight.DemiBold)

        val_fmt = QTextCharFormat()
        val_fmt.setForeground(QColor(pal.tag_value))
        val_fmt.setFontUnderline(True)

        colon_fmt = QTextCharFormat()
        colon_fmt.setForeground(QColor(pal.tag_colon))

        pair = (kw_fmt, val_fmt, colon_fmt)
        self._format_cache[pal.mode] = pair
        return pair

    def highlight_block(
        self,
        text: str,
        set_format: Callable[[int, int, QTextCharFormat], None],
    ) -> None:
        stripped = text.lstrip()
        if not stripped.startswith("@"):
            return
        m = RX_TAG_LINE.match(stripped)
        if not m:
            return
        keyword = m.group(1).lower()
        if keyword not in NW_VALID_KEYS:
            return

        kw_fmt, val_fmt, colon_fmt = self._formats()
        leading = len(text) - len(stripped)
        kw_start = leading + m.start(1)
        kw_len = len(m.group(1))
        set_format(kw_start, kw_len, kw_fmt)

        val_start = leading + m.start(2)
        colon_len = val_start - (kw_start + kw_len)
        if colon_len > 0:
            set_format(kw_start + kw_len, colon_len, colon_fmt)

        val_text = m.group(2)
        if val_text:
            set_format(val_start, len(val_text), val_fmt)

    def register(self, manager: PluginManager) -> None:
        manager.add_highlight_rules(self.name, [self.highlight_block])

        def _enhance(editor: Any, book: Book) -> Callable[[], None]:
            detach_completer = attach_tag_completer(editor, book, self.index)
            detach_hover = attach_tag_hover_card(editor, book, self.index, manager)

            def _cleanup() -> None:
                detach_completer()
                detach_hover()

            return _cleanup

        manager.add_editor_enhancer(self.name, _enhance)
        manager.state.services[self.name] = self.index

        manager.subscribe_for(self.name, "book.opened", self._on_book_opened)
        manager.subscribe_for(self.name, "page.saved", self._on_page_saved)
        manager.subscribe_for(self.name, "page.inserted", self._on_book_opened)
        manager.subscribe_for(self.name, "page.deleted", self._on_book_opened)
        manager.subscribe_for(self.name, "book.deleted", self._on_book_deleted)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.highlight_rules.pop(self.name, None)
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)

    def _on_book_opened(self, book: Book, **_: Any) -> None:
        self.index.index_book(book)

    def _on_page_saved(self, book: Book, page_index: int, content: str, **_: Any) -> None:
        self.index.index_page(book.id, page_index, content)

    def _on_book_deleted(self, book_id: str, **_: Any) -> None:
        self.index.clear_book(book_id)


def create_plugin() -> StoryTagsPlugin:
    return StoryTagsPlugin()
