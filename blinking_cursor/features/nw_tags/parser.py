"""Story @keyword tag parser and book-wide tag index."""

from __future__ import annotations

import re
from dataclasses import dataclass

from blinking_cursor.core.models import Book

# Supported manuscript metadata keywords + @type for optional card grouping
NW_TAG_KEY = "@tag"
NW_TYPE_KEY = "@type"
NW_KEYWORDS: tuple[str, ...] = (
    "@tag",
    "@type",
    "@pov",
    "@focus",
    "@char",
    "@plot",
    "@time",
    "@location",
    "@object",
    "@entity",
    "@custom",
    "@story",
    "@mention",
)
NW_VALID_KEYS: frozenset[str] = frozenset(NW_KEYWORDS)

RX_TAG_LINE = re.compile(r"^(@[a-zA-Z]+)\s*:\s*(.*)$")


@dataclass(frozen=True)
class TagOccurrence:
    """A single parsed @keyword: value occurrence on a page."""

    page_index: int
    line_number: int
    keyword: str
    value: str
    display_name: str | None = None


def parse_tag_line(line: str, page_index: int = 0, line_number: int = 0) -> list[TagOccurrence]:
    """Parse one line of markdown for story @keyword: value[, value2] tags."""
    m = RX_TAG_LINE.match(line.strip())
    if not m:
        return []
    keyword = m.group(1).lower()
    if keyword not in NW_VALID_KEYS:
        return []
    raw_values = m.group(2).strip()
    if not raw_values:
        return []

    if keyword == NW_TAG_KEY:
        # @tag syntax supports "@tag: TagKey | Display Name"
        parts = [p.strip() for p in raw_values.split("|", 1)]
        tag_val = parts[0]
        display = parts[1] if len(parts) > 1 and parts[1] else None
        if not tag_val:
            return []
        return [
            TagOccurrence(
                page_index=page_index,
                line_number=line_number,
                keyword=keyword,
                value=tag_val,
                display_name=display,
            )
        ]

    # Reference keywords support comma-separated values: "@char: Alice, Bob"
    results: list[TagOccurrence] = []
    for part in raw_values.split(","):
        val = part.strip()
        if val:
            results.append(
                TagOccurrence(
                    page_index=page_index,
                    line_number=line_number,
                    keyword=keyword,
                    value=val,
                )
            )
    return results


class TagIndex:
    """In-memory index of @tag definitions and @references for a book."""

    def __init__(self) -> None:
        self._by_book: dict[str, dict[int, list[TagOccurrence]]] = {}
        self._notes_by_book: dict[str, list[TagOccurrence]] = {}

    def index_book(self, book: Book) -> None:
        page_map: dict[int, list[TagOccurrence]] = {}
        for page in book.pages:
            page_map[page.index] = self._parse_text(page.content, page.index)
        self._by_book[book.id] = page_map

    def index_page(self, book_id: str, page_index: int, content: str) -> None:
        self._by_book.setdefault(book_id, {})[page_index] = self._parse_text(content, page_index)

    def index_note_texts(self, book_id: str, texts: list[str]) -> None:
        """Index off-manuscript Story Bible cards so their @tag definitions autocomplete."""
        items: list[TagOccurrence] = []
        for text in texts:
            items.extend(self._parse_text(text, page_index=-1))
        self._notes_by_book[book_id] = items

    def clear_book(self, book_id: str) -> None:
        self._by_book.pop(book_id, None)
        self._notes_by_book.pop(book_id, None)

    def get_occurrences(self, book_id: str) -> list[TagOccurrence]:
        page_map = self._by_book.get(book_id, {})
        out: list[TagOccurrence] = []
        for idx in sorted(page_map):
            out.extend(page_map[idx])
        return out

    def defined_tags(self, book_id: str) -> dict[str, TagOccurrence]:
        """Return map of lowercase tag key -> @tag definition (manuscript + Story Bible notes)."""
        defs: dict[str, TagOccurrence] = {}
        for occ in (*self._notes_by_book.get(book_id, ()), *self.get_occurrences(book_id)):
            if occ.keyword == NW_TAG_KEY:
                defs[occ.value.lower()] = occ
        return defs

    def known_values(self, book_id: str) -> list[str]:
        """Return sorted unique tag names (defined or referenced) for autocomplete."""
        seen: dict[str, str] = {}
        for occ in (*self._notes_by_book.get(book_id, ()), *self.get_occurrences(book_id)):
            if occ.keyword == NW_TYPE_KEY:
                continue
            key = occ.value.lower()
            if key not in seen:
                seen[key] = occ.value
        return sorted(seen.values(), key=str.lower)

    def reference_pages(
        self,
        book_id: str,
        tag_key: str,
        *,
        alt_title: str = "",
    ) -> list[int]:
        """Return sorted unique manuscript page indices referencing `tag_key` (back-references)."""
        targets = {re.sub(r"[\s_-]+", "", tag_key.strip().lower())}
        if alt_title.strip():
            targets.add(re.sub(r"[\s_-]+", "", alt_title.strip().lower()))
        targets.discard("")
        if not targets:
            return []

        pages: set[int] = set()
        for occ in self.get_occurrences(book_id):
            if occ.keyword in (NW_TAG_KEY, NW_TYPE_KEY) or occ.page_index < 0:
                continue
            norm = re.sub(r"[\s_-]+", "", occ.value.strip().lower())
            if norm in targets:
                pages.add(occ.page_index)
        return sorted(pages)

    @staticmethod
    def _parse_text(text: str, page_index: int) -> list[TagOccurrence]:
        items: list[TagOccurrence] = []
        for line_no, line in enumerate(text.splitlines()):
            if line.lstrip().startswith("@"):
                items.extend(parse_tag_line(line, page_index=page_index, line_number=line_no))
        return items
