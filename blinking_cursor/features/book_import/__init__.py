"""Pluggable Manuscript Importer: import .md, .txt, and .docx manuscripts onto the bookshelf."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from PyQt6.QtWidgets import QFileDialog, QMessageBox

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import DEFAULT_BOOK_SIZE, Book, BookSizeKey, Page
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.storage import BookRepository, build_default_book_pages

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_RX_HR = re.compile(r"^\s*[-*_]{3,}\s*$")


def _extract_docx_markdown(path: Path) -> str:
    """Parse a .docx OOXML document into clean plain markdown (zero external dependencies)."""
    with ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    lines: list[str] = []

    for para in root.iter(f"{W_NS}p"):
        style_val = ""
        ppr = para.find(f"{W_NS}pPr")
        if ppr is not None:
            pstyle = ppr.find(f"{W_NS}pStyle")
            if pstyle is not None:
                style_val = (pstyle.attrib.get(f"{W_NS}val") or "").lower()

        chunks: list[str] = []
        for run in para.findall(f"{W_NS}r"):
            rpr = run.find(f"{W_NS}rPr")
            bold = rpr is not None and rpr.find(f"{W_NS}b") is not None
            italic = rpr is not None and rpr.find(f"{W_NS}i") is not None
            text_parts = [t.text or "" for t in run.findall(f"{W_NS}t")]
            seg = "".join(text_parts)
            if not seg:
                continue
            if bold and italic:
                seg = f"**_{seg}_**"
            elif bold:
                seg = f"**{seg}**"
            elif italic:
                seg = f"_{seg}_"
            chunks.append(seg)

        line = "".join(chunks).strip()
        if not line:
            continue
        if "heading1" in style_val or style_val == "title":
            lines.append(f"# {line}")
        elif "heading2" in style_val:
            lines.append(f"## {line}")
        elif "heading3" in style_val:
            lines.append(f"### {line}")
        else:
            lines.append(line)

    return "\n\n".join(lines) + ("\n" if lines else "")


def paginate_markdown_text(text: str, *, words_per_page: int = 320) -> list[str]:
    """Split a raw manuscript into natural book pages on chapter headings & word budgets."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return [""]

    blocks = [b.strip() for b in re.split(r"\n{2,}", normalized) if b.strip()]
    pages: list[str] = []
    cur_blocks: list[str] = []
    cur_words = 0

    for block in blocks:
        if _RX_HR.match(block):
            if cur_blocks:
                pages.append("\n\n".join(cur_blocks) + "\n")
                cur_blocks = []
                cur_words = 0
            continue

        is_chapter_heading = block.startswith(("# ", "#! ", "## ", "##! "))
        block_words = len(block.split())

        if is_chapter_heading and cur_blocks:
            pages.append("\n\n".join(cur_blocks) + "\n")
            cur_blocks = [block]
            cur_words = block_words
            continue

        if cur_blocks and (cur_words + block_words) > words_per_page:
            pages.append("\n\n".join(cur_blocks) + "\n")
            cur_blocks = [block]
            cur_words = block_words
            continue

        cur_blocks.append(block)
        cur_words += block_words

    if cur_blocks:
        pages.append("\n\n".join(cur_blocks) + "\n")

    return pages or [""]


def import_manuscript_file(
    repository: BookRepository,
    source_path: Path,
    *,
    title: str | None = None,
    size: BookSizeKey = DEFAULT_BOOK_SIZE,
    include_front_matter: bool = True,
    words_per_page: int = 320,
) -> Book:
    """Import a .md, .txt, or .docx manuscript file as a new book in `repository`."""
    src = Path(source_path)
    ext = src.suffix.lower()
    if ext == ".docx":
        raw_md = _extract_docx_markdown(src)
    else:
        raw_md = src.read_text(encoding="utf-8", errors="replace")

    inferred_title = (
        title.strip() if title else src.stem.replace("_", " ").replace("-", " ").strip()
    )
    inferred_title = inferred_title or "Untitled"

    body_chunks = paginate_markdown_text(raw_md, words_per_page=words_per_page)
    book = repository.create_book(
        title=inferred_title,
        size=size,
        include_front_matter=include_front_matter,
    )

    if include_front_matter:
        # Replace default placeholder Chapter One (index 9) with imported body pages
        front_pages = [pg for pg in build_default_book_pages(inferred_title) if pg.kind != "body"]
        new_pages: list[Page] = list(front_pages)
        for chunk in body_chunks:
            new_pages.append(Page(index=len(new_pages), content=chunk, kind="body", numbered=True))
        book.pages = new_pages
    else:
        book.pages = [
            Page(index=i, content=chunk, kind="body", numbered=True)
            for i, chunk in enumerate(body_chunks)
        ]

    repository.save_book(book)
    return book


class BookImportPlugin:
    """Provides manuscript import (.md / .txt / .docx) from the Book menu."""

    name = "book_import"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def import_dialog(self, window: Any) -> Book | None:
        if self._manager is None:
            return None
        filters = ";;".join(
            (
                tr("import.filter_all"),
                tr("import.filter_md"),
                tr("import.filter_docx"),
                tr("import.filter_txt"),
            )
        )
        file_path, _ = QFileDialog.getOpenFileName(
            window,
            tr("import.dialog_title"),
            "",
            filters,
        )
        if not file_path:
            return None
        try:
            book = import_manuscript_file(self._manager.repository, Path(file_path))
            self._manager.events.emit("book.created", book=book)
            if hasattr(window, "refresh_shelf"):
                window.refresh_shelf()
            if hasattr(window, "open_book"):
                window.open_book(book)
            return book
        except Exception as exc:
            QMessageBox.warning(window, tr("import.failed_title"), str(exc))
            return None

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self

    def unregister(self, manager: PluginManager) -> None:
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> BookImportPlugin:
    return BookImportPlugin()
