"""Pluggable session-memory feature: remembers the exact page and cursor where you stopped."""

from __future__ import annotations

from typing import Any

from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager


class SessionMemoryPlugin:
    """Persists and restores (last_page, last_cursor) in book.metadata."""

    name = "session_memory"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def get_last_position(self, book: Book) -> tuple[int, int]:
        raw_page = book.metadata.get("last_page", 0)
        raw_cursor = book.metadata.get("last_cursor", 0)
        page_index = max(0, min(int(raw_page), max(0, book.page_count - 1)))
        cursor_pos = max(0, int(raw_cursor))
        return page_index, cursor_pos

    def save_position(self, book: Book, page_index: int, cursor_pos: int) -> None:
        book.metadata["last_page"] = max(0, page_index)
        book.metadata["last_cursor"] = max(0, cursor_pos)
        if self._manager is not None:
            self._manager.repository.save_metadata(book)

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.session_memory = self
        manager.subscribe_for(self.name, "page.changed", self._on_position_event)
        manager.subscribe_for(self.name, "book.closed", self._on_position_event)

    def unregister(self, manager: PluginManager) -> None:
        if manager.state.session_memory is self:
            manager.state.session_memory = None
        self._manager = None

    def _on_position_event(
        self,
        book: Book,
        page_index: int = 0,
        cursor_pos: int = 0,
        **_: Any,
    ) -> None:
        self.save_position(book, page_index, cursor_pos)


def create_plugin() -> SessionMemoryPlugin:
    return SessionMemoryPlugin()
