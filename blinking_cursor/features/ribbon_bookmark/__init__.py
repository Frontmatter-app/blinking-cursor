"""Pluggable fabric ribbon bookmark feature: pin your place on any page in a book."""

from __future__ import annotations

from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager


class RibbonBookmarkPlugin:
    """Persists a pinned ribbon bookmark page in book.metadata['ribbon_page']."""

    name = "ribbon_bookmark"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def get_pinned_page(self, book: Book) -> int | None:
        raw = book.metadata.get("ribbon_page")
        if raw is None:
            return None
        try:
            idx = int(raw)
        except (TypeError, ValueError):
            return None
        if idx < 0 or idx >= book.page_count:
            return max(0, min(idx, book.page_count - 1))
        return idx

    def pin_page(self, book: Book, page_index: int) -> None:
        clamped = max(0, min(int(page_index), max(0, book.page_count - 1)))
        book.metadata["ribbon_page"] = clamped
        if self._manager is not None:
            self._manager.repository.save_metadata(book)
            self._manager.events.emit("ribbon.changed", book=book, page_index=clamped)

    def unpin(self, book: Book) -> None:
        if "ribbon_page" in book.metadata:
            book.metadata.pop("ribbon_page", None)
            if self._manager is not None:
                self._manager.repository.save_metadata(book)
                self._manager.events.emit("ribbon.changed", book=book, page_index=None)

    def toggle_pin(self, book: Book, page_index: int) -> int | None:
        """If already pinned to page_index, unpin it; otherwise move/pin it to page_index."""
        current = self.get_pinned_page(book)
        if current == page_index:
            self.unpin(book)
            return None
        self.pin_page(book, page_index)
        return self.get_pinned_page(book)

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.ribbon_bookmark = self

    def unregister(self, manager: PluginManager) -> None:
        if manager.state.ribbon_bookmark is self:
            manager.state.ribbon_bookmark = None
        self._manager = None


def create_plugin() -> RibbonBookmarkPlugin:
    return RibbonBookmarkPlugin()
