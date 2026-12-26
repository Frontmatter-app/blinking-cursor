"""Pluggable Book Designer feature: design front cover, back cover, spine, and inside pages."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import QDialog

from blinking_cursor.core.design import save_design_to_book
from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.book_designer.dialog import BookDesignerDialog


class BookDesignerPlugin:
    """Adds 'Design Book…' to the book context menu and saves custom cover/interior designs."""

    name = "book_designer"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def open_designer(self, window: Any, book: Book) -> bool:
        if self._manager is None:
            return False
        fresh = self._manager.repository.load_book(book.id) or book
        old_title = fresh.title
        dialog = BookDesignerDialog(fresh, self._manager.repository, parent=window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Check if the user edited the title item on Front Cover or Spine
            new_title = self._extract_updated_title(dialog.design, old_title)
            save_design_to_book(fresh, dialog.design)
            if new_title and new_title != old_title:
                self._manager.repository.rename_book(fresh, new_title)
                self._manager.events.emit("book.renamed", book=fresh)
            else:
                self._manager.repository.save_metadata(fresh)
            self._manager.events.emit("book.designed", book=fresh)
            if hasattr(window, "refresh_shelf"):
                window.refresh_shelf()
            return True
        return False

    @staticmethod
    def _extract_updated_title(design: Any, old_title: str) -> str | None:
        """Detect if the user renamed the book's title item on either Front Cover or Spine."""
        front_title = next(
            (it.text.strip() for it in design.front.text_items if it.role == "title"), ""
        )
        spine_title = next(
            (it.text.strip() for it in design.spine.text_items if it.role == "title"), ""
        )
        if front_title and front_title != old_title:
            return front_title
        if spine_title and spine_title != old_title:
            return spine_title
        return None

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_book_context_action(self.name, lambda: tr("designer.menu"), self.open_designer)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.book_context_actions.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> BookDesignerPlugin:
    return BookDesignerPlugin()
