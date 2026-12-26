"""Pluggable Export feature: Markdown, HTML, EPUB 3, DOCX, print PDF, and wraparound cover PDF."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.book_export.exporters import (
    export_cover_pdf,
    export_docx,
    export_epub,
    export_html,
    export_markdown,
    export_pdf,
)

__all__ = [
    "BookExportPlugin",
    "create_plugin",
    "export_cover_pdf",
    "export_docx",
    "export_epub",
    "export_html",
    "export_markdown",
    "export_pdf",
]


class BookExportPlugin:
    """Adds 'Export…' to the book context menu and Ctrl+E inside open books."""

    name = "book_export"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def export_dialog(self, parent: Any, book: Book) -> Path | None:
        if self._manager is None:
            return None
        fresh = self._manager.repository.load_book(book.id) or book
        safe_name = (
            "".join(c if c.isalnum() or c in " -_" else "_" for c in fresh.title).strip() or "book"
        )
        cover_filter = tr("export.filter_cover_pdf")
        filters = ";;".join(
            (
                tr("export.filter_epub"),
                tr("export.filter_pdf"),
                tr("export.filter_docx"),
                cover_filter,
                tr("export.filter_html"),
                tr("export.filter_md"),
            )
        )
        file_path, selected = QFileDialog.getSaveFileName(
            parent,
            tr("export.dialog_title", title=fresh.title),
            f"{safe_name}.epub",
            filters,
        )
        if not file_path:
            return None

        dest = Path(file_path)
        ext = dest.suffix.lower()
        is_cover = selected == cover_filter
        if not ext:
            if is_cover or "PDF" in selected:
                dest = dest.with_suffix(".pdf")
            elif "DOCX" in selected or "Word" in selected:
                dest = dest.with_suffix(".docx")
            elif "HTML" in selected:
                dest = dest.with_suffix(".html")
            elif "Markdown" in selected:
                dest = dest.with_suffix(".md")
            else:
                dest = dest.with_suffix(".epub")
            ext = dest.suffix.lower()

        try:
            if is_cover:
                result = export_cover_pdf(fresh, dest, self._manager.repository)
            elif ext == ".docx":
                result = export_docx(fresh, dest)
            elif ext == ".md":
                result = export_markdown(fresh, dest)
            elif ext == ".html":
                result = export_html(fresh, dest)
            elif ext == ".pdf":
                result = export_pdf(fresh, dest, self._manager.repository)
            else:
                result = export_epub(fresh, dest, self._manager.repository)
            self._manager.events.emit("book.exported", book=fresh, path=str(result))
            return result
        except Exception as exc:
            QMessageBox.warning(parent, tr("export.failed_title"), str(exc))
            return None

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        sc = QShortcut(QKeySequence("Ctrl+E"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.export_dialog(editor.window(), book))

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_book_context_action(self.name, lambda: tr("export.menu"), self.export_dialog)
        manager.add_editor_enhancer(self.name, self._attach_editor)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.book_context_actions.pop(self.name, None)
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> BookExportPlugin:
    return BookExportPlugin()
