"""Pluggable auto-updating Table of Contents feature: keeps the Contents page synced live."""

from __future__ import annotations

from typing import Any

from blinking_cursor.core.design import design_of
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager


def build_toc_markdown(book: Book) -> str:
    """Generate clean Table of Contents markdown from book headings."""
    roman = design_of(book).interior.front_matter_roman
    toc_idx = find_toc_page_index(book)
    start_idx = (toc_idx + 1) if toc_idx is not None else 0

    lines: list[str] = ["##! Contents", ""]
    entries_found = False

    for pg in book.pages[start_idx:]:
        if pg.kind == "endpaper":
            continue
        pnum = book.display_page_number(pg.index, roman_front_matter=roman)
        page_headings: list[tuple[int, str]] = []
        for raw in pg.content.splitlines():
            s = raw.strip()
            if s.startswith(("# ", "#! ")):
                title = s.lstrip("#!").strip()
                if title:
                    page_headings.append((1, title))
            elif s.startswith(("## ", "##! ")):
                title = s.lstrip("#!").strip()
                if title:
                    page_headings.append((2, title))

        for level, title in page_headings:
            indent = "" if level == 1 else "  "
            suffix = f"  ·  {pnum}" if pnum else ""
            lines.append(f"{indent}{title}{suffix}")
            entries_found = True

    if not entries_found:
        lines.append("_Chapters will appear here automatically._")

    return "\n".join(lines) + "\n"


def find_toc_page_index(book: Book) -> int | None:
    """Locate the book's Table of Contents page index if present."""
    for pg in book.pages:
        if pg.section == "Table of Contents":
            return pg.index
    return None


class AutoTocPlugin:
    """Automatically updates the Table of Contents page whenever chapters or pages change."""

    name = "auto_toc"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None
        self._updating = False

    def sync_book(self, book: Book, *, edited_page_index: int | None = None) -> bool:
        """Rebuild the Table of Contents page if it changed. Returns True if updated."""
        if self._updating or self._manager is None:
            return False
        toc_idx = find_toc_page_index(book)
        if toc_idx is None or edited_page_index == toc_idx:
            return False

        new_content = build_toc_markdown(book)
        if book.pages[toc_idx].content == new_content:
            return False

        self._updating = True
        try:
            self._manager.repository.save_page(book, toc_idx, new_content)
            self._manager.events.emit("toc.updated", book=book, page_index=toc_idx)
        finally:
            self._updating = False
        return True

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.subscribe_for(self.name, "book.opened", self._on_book_event)
        manager.subscribe_for(self.name, "page.saved", self._on_page_saved)
        manager.subscribe_for(self.name, "page.created", self._on_book_event)
        manager.subscribe_for(self.name, "page.inserted", self._on_book_event)
        manager.subscribe_for(self.name, "page.deleted", self._on_book_event)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.services.pop(self.name, None)
        self._manager = None

    def _on_book_event(self, book: Book, **_: Any) -> None:
        self.sync_book(book)

    def _on_page_saved(self, book: Book, page_index: int, **_: Any) -> None:
        self.sync_book(book, edited_page_index=page_index)


def create_plugin() -> AutoTocPlugin:
    return AutoTocPlugin()
