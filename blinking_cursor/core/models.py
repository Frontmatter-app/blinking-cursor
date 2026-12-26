"""Core domain models, practical book sizes, front/body matter numbering, and spine looks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

SpineStyle = Literal["serif", "bands", "foil", "label", "sans"]
BookSizeKey = Literal["pocket", "trade", "hardcover", "large"]
PageKind = Literal["endpaper", "front_matter", "body"]


@dataclass(frozen=True)
class BookSizeSpec:
    """Practical physical book trim size (inches + shelf height)."""

    key: BookSizeKey
    label: str
    trim: str
    spine_height: int
    page_aspect: float  # single page width / height
    width_in: float
    height_in: float


BOOK_SIZES: dict[BookSizeKey, BookSizeSpec] = {
    "pocket": BookSizeSpec("pocket", "Pocket", "4.25 × 7 in", 192, 0.61, 4.25, 7.0),
    "trade": BookSizeSpec("trade", "Trade", "5.5 × 8.5 in", 222, 0.65, 5.5, 8.5),
    "hardcover": BookSizeSpec("hardcover", "Hardcover", "6 × 9 in", 246, 0.67, 6.0, 9.0),
    "large": BookSizeSpec("large", "Large", "7 × 10 in", 268, 0.70, 7.0, 10.0),
}

DEFAULT_BOOK_SIZE: BookSizeKey = "trade"


def normalize_book_size(value: str | None) -> BookSizeKey:
    if value in BOOK_SIZES:
        return value  # type: ignore[return-value]
    return DEFAULT_BOOK_SIZE


def size_label(key: BookSizeKey | str) -> str:
    """Return the localized display label for a practical book trim size."""
    from blinking_cursor.core.i18n import tr

    norm = normalize_book_size(key)
    return tr(f"size.{norm}")


def to_roman(num: int) -> str:
    """Convert a positive integer into lowercase Roman numerals (i, ii, iii, iv, ...)."""
    if num <= 0:
        return ""
    table = (
        (1000, "m"),
        (900, "cm"),
        (500, "d"),
        (400, "cd"),
        (100, "c"),
        (90, "xc"),
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    )
    out: list[str] = []
    n = num
    for val, sym in table:
        while n >= val:
            out.append(sym)
            n -= val
    return "".join(out)


def spine_width_for_pages(page_count: int) -> int:
    """Compute physical spine width directly from page count (slim 24px -> chunky 78px)."""
    pages = max(1, int(page_count))
    return min(78, 24 + int(round((pages - 1) * 1.1)))


# Gloss-inspired bookbinding cloth palette: (bg_hex, fg_hex, is_light)
CLOTH_PALETTE: tuple[tuple[str, str, bool], ...] = (
    ("#b0502d", "#faf4ea", False),  # terracotta
    ("#2f4f8f", "#f5f1e8", False),  # navy
    ("#3a6b45", "#f5f1e8", False),  # forest
    ("#5b4a9e", "#f5f1e8", False),  # deep violet
    ("#8c5a2b", "#faf4ea", False),  # sepia
    ("#a43848", "#faf4ea", False),  # crimson
    ("#2c7a76", "#f5f1e8", False),  # deep teal
    ("#5e4b7a", "#f5f1e8", False),  # plum
    ("#7a5230", "#faf4ea", False),  # walnut
    ("#40705a", "#f5f1e8", False),  # jade
    ("#9a3a2e", "#faf4ea", False),  # brick
    ("#3d4a52", "#f5f1e8", False),  # slate
    ("#b0841f", "#241d14", True),  # mustard ochre
    ("#c9a585", "#2a2016", True),  # warm linen
    ("#8fc0d0", "#1a2a30", True),  # pale aqua
    ("#d9b48a", "#2a2016", True),  # parchment
)

SPINE_STYLES: tuple[SpineStyle, ...] = ("serif", "bands", "foil", "label", "sans")


def fnv1a_hash(text: str) -> int:
    """Deterministic 32-bit FNV-1a hash (same algorithm as Gloss)."""
    h = 2166136261
    for ch in text:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


@dataclass(frozen=True)
class BookLook:
    """Visual dimensions and cloth binding for a book on the shelf."""

    width: int
    height: int
    color: str
    fg: str
    light: bool
    style: SpineStyle


def look_of(
    book_id: str,
    page_count: int = 1,
    size: BookSizeKey | str = DEFAULT_BOOK_SIZE,
) -> BookLook:
    """Derive a stable cloth-spine appearance: width from page count, height from trim size."""
    h = fnv1a_hash(book_id)
    color, fg, light = CLOTH_PALETTE[h % len(CLOTH_PALETTE)]
    style = SPINE_STYLES[(h >> 8) % len(SPINE_STYLES)]
    spec = BOOK_SIZES[normalize_book_size(size)]
    return BookLook(
        width=spine_width_for_pages(page_count),
        height=spec.spine_height,
        color=color,
        fg=fg,
        light=light,
        style=style,
    )


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).isoformat(timespec="microseconds")


@dataclass
class Page:
    """A single plain-markdown page inside a book (front matter or body matter)."""

    index: int
    content: str = ""
    kind: PageKind = "body"
    section: str = ""
    numbered: bool = True

    @property
    def number(self) -> int:
        return self.index + 1


@dataclass
class Book:
    """A book stored as plain markdown pages on disk."""

    id: str
    title: str = "Untitled"
    size: BookSizeKey = DEFAULT_BOOK_SIZE
    pages: list[Page] = field(default_factory=lambda: [Page(index=0, content="")])
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def ensure_page(self, index: int) -> Page:
        """Return page at index, creating empty body pages up to index if needed."""
        while len(self.pages) <= index:
            self.pages.append(Page(index=len(self.pages), content="", kind="body"))
        return self.pages[index]

    def first_body_page_index(self) -> int:
        """Return index of the first body-matter page (Page 1), or 0 if all body."""
        for page in self.pages:
            if page.kind == "body":
                return page.index
        return 0

    def title_page_index(self) -> int:
        """Return index of the Title Page if present, else 0."""
        for page in self.pages:
            if page.section == "Title Page":
                return page.index
        return 0

    def display_page_number(
        self,
        page_index: int,
        *,
        roman_front_matter: bool = True,
    ) -> str:
        """Print-accurate page number: lowercase Roman for front matter, Arabic from 1 for body."""
        if page_index < 0 or page_index >= len(self.pages):
            return ""
        page = self.pages[page_index]
        if not page.numbered:
            return ""
        if page.kind == "endpaper":
            return ""
        if page.kind == "front_matter":
            if not roman_front_matter:
                return ""
            fm_num = sum(1 for p in self.pages[: page_index + 1] if p.kind == "front_matter")
            return to_roman(max(1, fm_num))

        # Body matter always resets numbering to Arabic 1, 2, 3...
        body_num = sum(1 for p in self.pages[: page_index + 1] if p.kind == "body")
        return str(max(1, body_num))

    def chapter_title_at(self, page_index: int) -> str:
        """Return the active chapter/section heading up through page_index (for recto headers)."""
        clamped = max(0, min(page_index, len(self.pages) - 1))
        for idx in range(clamped, -1, -1):
            pg = self.pages[idx]
            for line in pg.content.splitlines():
                s = line.strip()
                if s.startswith(("## ", "##! ", "# ", "#! ")):
                    heading = s.lstrip("#!").strip()
                    if heading:
                        return heading
            if pg.section:
                return pg.section
        return self.title
