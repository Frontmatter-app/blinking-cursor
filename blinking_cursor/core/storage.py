"""Plain-markdown filesystem repository with standard book front matter and shelf ordering."""

from __future__ import annotations

import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from blinking_cursor.core.models import (
    DEFAULT_BOOK_SIZE,
    Book,
    BookSizeKey,
    Page,
    PageKind,
    normalize_book_size,
    utc_now_iso,
)
from blinking_cursor.core.settings import atomic_write_text, configured_library_dir

UNTITLED_TITLE_PAGE = (
    "#! Untitled\n\n>> **By Author** <<\n\n[vspace:2]\n\n>> Word Count: [field:textWords] <<\n"
)


def build_default_book_pages(title: str = "Untitled") -> list[Page]:
    """Build Endpaper + Front Matter (no blank fillers) + Body Matter on Right Page 1."""
    clean = title.strip() or "Untitled"
    year = datetime.now(UTC).year
    return [
        # Spread 0: Inside Front Hardcover (Left Endpaper) + Half-Title Page (Right)
        Page(
            index=0,
            content="",
            kind="endpaper",
            section="Endpaper",
            numbered=False,
        ),
        Page(
            index=1,
            content=f"[vspace:5]\n\n#! {clean}\n",
            kind="front_matter",
            section="Half-Title Page",
            numbered=False,
        ),
        # Spread 1: Frontispiece / Also By (Left) + Title Page (Right)
        Page(
            index=2,
            content="[vspace:3]\n\n>> _Also by the Author_ <<\n\n",
            kind="front_matter",
            section="Also By",
            numbered=False,
        ),
        Page(
            index=3,
            content=(
                f"[vspace:4]\n\n"
                f"#! {clean}\n\n"
                ">> **By Author** <<\n\n"
                "[vspace:3]\n\n"
                ">> _Publisher Imprint_ <<\n\n"
                ">> Word Count: [field:textWords] <<\n"
            ),
            kind="front_matter",
            section="Title Page",
            numbered=False,
        ),
        # Spread 2: Copyright Page (Left, back of Title Page) + Dedication & Epigraph (Right)
        Page(
            index=4,
            content=(
                f"[vspace:6]\n\n"
                f"Copyright © {year} by Author\n\n"
                "All rights reserved. No part of this book may be reproduced in any form "
                "without written permission from the publisher.\n\n"
                "First Edition\n"
                "ISBN 000-0-00-000000-0\n"
            ),
            kind="front_matter",
            section="Copyright Page",
            numbered=False,
        ),
        Page(
            index=5,
            content="[vspace:5]\n\n>> _For those who keep the lamp lit._ <<\n",
            kind="front_matter",
            section="Dedication & Epigraph",
            numbered=True,
        ),
        # Spread 3: Table of Contents (Left) + Foreword / Preface (Right)
        Page(
            index=6,
            content="##! Contents\n\nPreface\n\nIntroduction\n\nChapter One\n",
            kind="front_matter",
            section="Table of Contents",
            numbered=True,
        ),
        Page(
            index=7,
            content="##! Preface\n\n",
            kind="front_matter",
            section="Preface",
            numbered=True,
        ),
        # Spread 4: Introduction (Left) + Body Matter starting on Right-hand Page 1!
        Page(
            index=8,
            content="##! Introduction\n\n",
            kind="front_matter",
            section="Introduction",
            numbered=True,
        ),
        Page(
            index=9,
            content="## Chapter One\n\n",
            kind="body",
            section="Chapter One",
            numbered=True,
        ),
    ]


def default_library_dir() -> Path:
    """Return the default library directory (~/.blinking-cursor/books or configured/env path)."""
    return configured_library_dir()


class BookRepository:
    """Stores each book as a folder with book.json and pages/0001.md, 0002.md, ..."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root is not None else default_library_dir()
        self.root.mkdir(parents=True, exist_ok=True)

    def _order_path(self) -> Path:
        return self.root / "shelf_order.json"

    def _book_dir(self, book_id: str) -> Path:
        return self.root / book_id

    def _meta_path(self, book_id: str) -> Path:
        return self._book_dir(book_id) / "book.json"

    def _pages_dir(self, book_id: str) -> Path:
        return self._book_dir(book_id) / "pages"

    def _page_path(self, book_id: str, page_index: int) -> Path:
        return self._pages_dir(book_id) / f"{page_index + 1:04d}.md"

    def get_shelf_order(self) -> list[str]:
        path = self._order_path()
        if not path.is_file():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [str(item) for item in raw]
        except Exception:
            return []
        return []

    def set_shelf_order(self, book_ids: list[str]) -> None:
        seen: set[str] = set()
        deduped: list[str] = []
        for bid in book_ids:
            if bid not in seen:
                seen.add(bid)
                deduped.append(bid)
        atomic_write_text(
            self._order_path(),
            json.dumps(deduped, indent=2) + "\n",
        )

    def reorder_book(self, book_id: str, target_index: int) -> list[str]:
        """Move book_id to target_index in the persisted shelf order."""
        books = self.list_books(ensure_default=False)
        ids = [b.id for b in books]
        if book_id not in ids:
            return ids
        ids.remove(book_id)
        clamped = max(0, min(int(target_index), len(ids)))
        ids.insert(clamped, book_id)
        self.set_shelf_order(ids)
        return ids

    def list_books(self, *, ensure_default: bool = True) -> list[Book]:
        """Load all books ordered by custom shelf order (falling back to creation time)."""
        books: list[Book] = []
        if self.root.exists():
            for entry in sorted(self.root.iterdir()):
                if entry.is_dir() and (entry / "book.json").is_file():
                    book = self.load_book(entry.name)
                    if book is not None:
                        books.append(book)
        if not books and ensure_default:
            books.append(self.create_book(title="Untitled"))

        order = self.get_shelf_order()
        rank = {bid: i for i, bid in enumerate(order)}
        books.sort(key=lambda b: (rank.get(b.id, len(rank)), b.created_at))
        return books

    def load_book(self, book_id: str) -> Book | None:
        """Load a single book and all its plain-markdown pages."""
        meta_path = self._meta_path(book_id)
        if not meta_path.is_file():
            return None
        raw: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        page_meta: list[dict[str, Any]] = raw.get("page_meta", [])
        pages_dir = self._pages_dir(book_id)
        pages: list[Page] = []
        if pages_dir.is_dir():
            md_files = sorted(pages_dir.glob("*.md"))
            for idx, md_file in enumerate(md_files):
                pm = (
                    page_meta[idx]
                    if idx < len(page_meta) and isinstance(page_meta[idx], dict)
                    else {}
                )
                raw_kind = pm.get("kind")
                if raw_kind == "endpaper":
                    kind_val: PageKind = "endpaper"
                elif raw_kind == "front_matter":
                    kind_val = "front_matter"
                else:
                    kind_val = "body"
                pages.append(
                    Page(
                        index=idx,
                        content=md_file.read_text(encoding="utf-8"),
                        kind=kind_val,
                        section=str(pm.get("section", "")),
                        numbered=bool(pm.get("numbered", True)),
                    )
                )
        if not pages:
            pages = [Page(index=0, content="")]
        return Book(
            id=raw.get("id", book_id),
            title=raw.get("title", "Untitled"),
            size=normalize_book_size(raw.get("size")),
            pages=pages,
            created_at=raw.get("created_at", utc_now_iso()),
            updated_at=raw.get("updated_at", utc_now_iso()),
            metadata=dict(raw.get("metadata", {})),
        )

    def create_book(
        self,
        title: str = "Untitled",
        *,
        size: BookSizeKey | str = DEFAULT_BOOK_SIZE,
        include_front_matter: bool = True,
    ) -> Book:
        """Create a new book with standard print Front Matter + Body Matter starting on Page 1."""
        clean_title = title.strip() or "Untitled"
        pages = (
            build_default_book_pages(clean_title)
            if include_front_matter
            else [Page(index=0, content="", kind="body")]
        )

        book_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        book = Book(
            id=book_id,
            title=clean_title,
            size=normalize_book_size(size),
            pages=pages,
            created_at=now,
            updated_at=now,
            metadata={},
        )
        self.save_book(book)

        order = self.get_shelf_order()
        if order:
            order.append(book.id)
            self.set_shelf_order(order)

        return book

    def save_book(self, book: Book) -> None:
        """Persist book metadata and all markdown pages atomically."""
        pages_dir = self._pages_dir(book.id)
        pages_dir.mkdir(parents=True, exist_ok=True)
        book.updated_at = utc_now_iso()

        if not book.pages:
            book.pages.append(Page(index=0, content=""))

        for idx, page in enumerate(book.pages):
            page.index = idx
            atomic_write_text(self._page_path(book.id, idx), page.content)

        expected = {f"{i + 1:04d}.md" for i in range(len(book.pages))}
        for existing in pages_dir.glob("*.md"):
            if existing.name not in expected:
                existing.unlink()

        self._write_meta(book)

    def save_page(self, book: Book, page_index: int, content: str) -> Page:
        """Persist a single page's markdown content and update book timestamp."""
        page = book.ensure_page(page_index)
        page.content = content
        pages_dir = self._pages_dir(book.id)
        pages_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self._page_path(book.id, page_index), content)
        book.updated_at = utc_now_iso()
        self._write_meta(book)
        return page

    def add_page(self, book: Book, content: str = "", *, kind: PageKind = "body") -> Page:
        """Append a new blank markdown page to the end of a book and persist it."""
        new_index = len(book.pages)
        page = book.ensure_page(new_index)
        page.kind = kind
        return self.save_page(book, new_index, content)

    def insert_page(
        self,
        book: Book,
        index: int,
        content: str = "",
        *,
        kind: PageKind | None = None,
        section: str = "",
        numbered: bool | None = None,
    ) -> Page:
        """Insert a page at `index`, inheriting section kind and shifting ribbon/session indices."""
        min_idx = 1 if (book.pages and book.pages[0].kind == "endpaper") else 0
        pos = max(min_idx, min(int(index), len(book.pages)))

        # Infer front_matter vs body from adjacent non-endpaper page when not explicitly specified
        neighbor: Page | None = None
        if pos > 0 and book.pages[pos - 1].kind != "endpaper":
            neighbor = book.pages[pos - 1]
        elif pos < len(book.pages) and book.pages[pos].kind != "endpaper":
            neighbor = book.pages[pos]

        resolved_kind: PageKind = (
            kind if kind is not None else (neighbor.kind if neighbor is not None else "body")
        )
        resolved_numbered: bool = (
            numbered
            if numbered is not None
            else (True if resolved_kind == "body" else (neighbor.numbered if neighbor else True))
        )

        new_page = Page(
            index=pos,
            content=content,
            kind=resolved_kind,
            section=section,
            numbered=resolved_numbered,
        )
        book.pages.insert(pos, new_page)
        for i, pg in enumerate(book.pages):
            pg.index = i

        # Shift saved page pointers so ribbon bookmark & last reading spot stay on the same page
        for key in ("ribbon_page", "last_page"):
            val = book.metadata.get(key)
            if isinstance(val, int) and val >= pos:
                book.metadata[key] = val + 1

        self.save_book(book)
        return new_page

    def delete_page(self, book: Book, page_index: int) -> bool:
        """Delete a page at `page_index` (never endpaper or last writable page) and shift refs."""
        if page_index < 0 or page_index >= len(book.pages):
            return False
        target = book.pages[page_index]
        if target.kind == "endpaper":
            return False
        writable_count = sum(1 for pg in book.pages if pg.kind != "endpaper")
        if writable_count <= 1:
            return False

        book.pages.pop(page_index)
        for i, pg in enumerate(book.pages):
            pg.index = i

        ribbon = book.metadata.get("ribbon_page")
        if isinstance(ribbon, int):
            if ribbon == page_index:
                book.metadata.pop("ribbon_page", None)
            elif ribbon > page_index:
                book.metadata["ribbon_page"] = ribbon - 1

        last_p = book.metadata.get("last_page")
        if isinstance(last_p, int):
            if last_p > page_index:
                book.metadata["last_page"] = last_p - 1
            elif last_p >= len(book.pages):
                book.metadata["last_page"] = max(0, len(book.pages) - 1)

        self.save_book(book)
        return True

    def save_metadata(self, book: Book) -> None:
        """Persist only book.json (title, size, page_meta, and plugin metadata)."""
        book.updated_at = utc_now_iso()
        self._write_meta(book)

    def import_book_asset(self, book: Book, source_path: Path, stem: str) -> str:
        """Copy an image asset into books/<id>/assets/<stem><ext> and return relative path."""
        src = Path(source_path)
        ext = src.suffix.lower() or ".png"
        assets_dir = self._book_dir(book.id) / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        for old in assets_dir.glob(f"{stem}.*"):
            old.unlink()
        dest = assets_dir / f"{stem}{ext}"
        shutil.copy2(src, dest)
        return f"assets/{dest.name}"

    def resolve_book_asset(self, book: Book, rel_path: str) -> Path | None:
        """Resolve a relative or absolute asset path for a book."""
        if not rel_path:
            return None
        candidate = Path(rel_path)
        if candidate.is_absolute():
            return candidate if candidate.is_file() else None
        full = self._book_dir(book.id) / rel_path
        return full if full.is_file() else None

    def resize_book(self, book: Book, new_size: BookSizeKey | str) -> Book:
        """Change a book's practical trim size and persist."""
        book.size = normalize_book_size(new_size)
        self.save_metadata(book)
        return book

    def rename_book(
        self,
        book: Book,
        new_title: str,
        *,
        skip_page_index: int | None = None,
    ) -> Book:
        """Rename a book and keep Front Cover, Spine, Half-Title, and Title Page in sync."""
        clean = new_title.strip() or "Untitled"
        book.title = clean

        # 1) Sync saved BookDesign front & spine title text items so shelf/cover always reflect it
        design_raw = book.metadata.get("design")
        if isinstance(design_raw, dict):
            for side_key in ("front", "spine"):
                side = design_raw.get(side_key)
                if isinstance(side, dict):
                    items = side.get("text_items")
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict) and item.get("role") == "title":
                                item["text"] = clean
                    if side_key == "front" and side.get("title_text"):
                        side["title_text"] = clean
                    if side_key == "spine" and side.get("title_override"):
                        side["title_override"] = clean

        # 2) Sync #! heading on Half-Title Page and Title Page
        pages_changed = False
        for pg in book.pages:
            if pg.index == skip_page_index:
                continue
            if pg.section in ("Half-Title Page", "Title Page") and "#! " in pg.content:
                new_lines: list[str] = []
                replaced = False
                for line in pg.content.splitlines():
                    if not replaced and line.lstrip().startswith("#! "):
                        lead = line[: len(line) - len(line.lstrip())]
                        new_lines.append(f"{lead}#! {clean}")
                        replaced = True
                    else:
                        new_lines.append(line)
                if replaced:
                    updated = "\n".join(new_lines) + ("\n" if pg.content.endswith("\n") else "")
                    if updated != pg.content:
                        pg.content = updated
                        pages_changed = True

        if pages_changed:
            self.save_book(book)
        else:
            self.save_metadata(book)
        return book

    def reorder_pages(self, book: Book, new_order: list[int]) -> bool:
        """Reorder book pages by index permutation while keeping endpaper pinned at index 0."""
        n = len(book.pages)
        if len(new_order) != n or set(new_order) != set(range(n)):
            return False
        if book.pages and book.pages[0].kind == "endpaper" and new_order[0] != 0:
            return False

        old_to_new = {old_idx: new_idx for new_idx, old_idx in enumerate(new_order)}
        book.pages = [book.pages[old_idx] for old_idx in new_order]
        for idx, pg in enumerate(book.pages):
            pg.index = idx

        for key in ("ribbon_page", "last_page"):
            val = book.metadata.get(key)
            if isinstance(val, int) and val in old_to_new:
                book.metadata[key] = old_to_new[val]

        self.save_book(book)
        return True

    def move_page(self, book: Book, from_index: int, to_index: int) -> bool:
        """Move a single writable page from `from_index` to `to_index`."""
        n = len(book.pages)
        min_idx = 1 if (book.pages and book.pages[0].kind == "endpaper") else 0
        if not (min_idx <= from_index < n) or not (min_idx <= to_index < n):
            return False
        if from_index == to_index:
            return True
        order = list(range(n))
        moved = order.pop(from_index)
        order.insert(to_index, moved)
        return self.reorder_pages(book, order)

    def duplicate_book(self, book_id: str, *, new_title: str | None = None) -> Book | None:
        """Create an independent full copy of a book (pages, notes, assets, design, metadata)."""
        src_book = self.load_book(book_id)
        src_dir = self._book_dir(book_id)
        if src_book is None or not src_dir.is_dir():
            return None

        new_id = uuid.uuid4().hex[:12]
        dst_dir = self._book_dir(new_id)
        shutil.copytree(src_dir, dst_dir)

        copied = self.load_book(new_id)
        if copied is None:
            return None
        copied.id = new_id
        now = utc_now_iso()
        copied.created_at = now
        copied.updated_at = now
        title = (new_title.strip() if new_title else "") or f"{src_book.title} (Copy)"
        self.rename_book(copied, title)

        order = self.get_shelf_order()
        if order:
            if book_id in order:
                order.insert(order.index(book_id) + 1, new_id)
            else:
                order.append(new_id)
            self.set_shelf_order(order)
        return copied

    def set_book_shelf(self, book: Book, shelf_name: str) -> Book:
        """Assign a book to a named shelf/collection (empty string returns to main shelf)."""
        cleaned = shelf_name.strip()
        if cleaned:
            book.metadata["shelf"] = cleaned
        else:
            book.metadata.pop("shelf", None)
        self.save_metadata(book)
        return book

    def list_shelves(self, books: list[Book] | None = None) -> list[str]:
        """Return sorted distinct custom shelf/collection names across books."""
        items = books if books is not None else self.list_books(ensure_default=False)
        names: set[str] = set()
        for b in items:
            raw = b.metadata.get("shelf")
            if isinstance(raw, str) and raw.strip():
                names.add(raw.strip())
        return sorted(names, key=str.lower)

    def delete_book(self, book_id: str) -> None:
        """Delete a book directory from disk and remove it from shelf order."""
        book_dir = self._book_dir(book_id)
        if book_dir.exists():
            shutil.rmtree(book_dir)
        order = self.get_shelf_order()
        if book_id in order:
            order = [bid for bid in order if bid != book_id]
            self.set_shelf_order(order)

    def _write_meta(self, book: Book) -> None:
        self._book_dir(book.id).mkdir(parents=True, exist_ok=True)
        payload = {
            "id": book.id,
            "title": book.title,
            "size": book.size,
            "created_at": book.created_at,
            "updated_at": book.updated_at,
            "page_meta": [
                {
                    "kind": pg.kind,
                    "section": pg.section,
                    "numbered": pg.numbered,
                }
                for pg in book.pages
            ],
            "metadata": book.metadata,
        }
        atomic_write_text(
            self._meta_path(book.id),
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        )
