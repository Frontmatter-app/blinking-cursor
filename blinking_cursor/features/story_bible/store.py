"""Off-manuscript plain-markdown storage for book Notes & Cards with optional @type grouping."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from blinking_cursor.core.models import Book
from blinking_cursor.core.storage import BookRepository

ALL_NOTES_KEY = "notes"

_RX_SLUG = re.compile(r"[^\w]+", re.UNICODE)
_RX_NON_WORD = re.compile(r"[^\w]", re.UNICODE)
_RX_TAG_LINE = re.compile(r"^@tag\s*:\s*(.+)$", re.IGNORECASE)
_RX_TYPE_LINE = re.compile(r"^@type\s*:\s*(.+)$", re.IGNORECASE)


def slugify(text: str) -> str:
    slug = _RX_SLUG.sub("-", text.strip().lower()).strip("-_")
    return slug or "note"


def normalize_group_key(group: str | None) -> str:
    """Normalize an optional card group name into a stable key ('' means ungrouped)."""
    if not group:
        return ""
    cleaned = group.strip()
    if not cleaned or cleaned.lower() in (ALL_NOTES_KEY, "all"):
        return ""
    return slugify(cleaned)


def format_group_label(group: str) -> str:
    """Turn a raw group string or legacy folder slug into a clean display label."""
    cleaned = group.strip()
    if not cleaned:
        return ""
    if cleaned == cleaned.lower() and ("-" in cleaned or "_" in cleaned or cleaned.isascii()):
        return cleaned.replace("-", " ").replace("_", " ").title()
    return cleaned


def default_tag_key(name: str) -> str:
    """Turn 'Ada Vance' (or Unicode names like 'さくら' / 'ليلى') into a clean @tag key."""
    parts = [_RX_NON_WORD.sub("", w).replace("_", "") for w in name.strip().split()]
    parts = [p for p in parts if p]
    if not parts:
        return "Tag"
    return "".join(p[0].upper() + p[1:] for p in parts)


def extract_card_metadata(
    content: str,
    fallback_stem: str,
    fallback_group: str = "",
) -> tuple[str, str, str]:
    """Read (# title, @tag key, optional @type group) from a plain-markdown card."""
    title = ""
    tag_key = ""
    group = ""
    for raw in content.splitlines():
        s = raw.strip()
        if not title and s.startswith("#"):
            cand = s.lstrip("#!").strip()
            if cand:
                title = cand
        if not tag_key:
            m = _RX_TAG_LINE.match(s)
            if m:
                tag_part = m.group(1).split("|", 1)[0].strip()
                if tag_part:
                    tag_key = tag_part
        if not group:
            mt = _RX_TYPE_LINE.match(s)
            if mt:
                val = mt.group(1).strip()
                if val:
                    group = val
        if title and tag_key and group:
            break
    if not title:
        title = fallback_stem.replace("-", " ").title()
    if not tag_key:
        tag_key = default_tag_key(title)
    if not group and fallback_group:
        group = fallback_group
    return title, tag_key, group


def extract_card_title_and_tag(content: str, fallback_stem: str) -> tuple[str, str]:
    """Read the first # heading and @tag: definition from a card."""
    title, tag_key, _group = extract_card_metadata(content, fallback_stem)
    return title, tag_key


def _inject_type_line(content: str, group_label: str) -> str:
    """Insert an @type: line right after the leading # heading / @tag header if absent."""
    if any(_RX_TYPE_LINE.match(line.strip()) for line in content.splitlines()):
        return content
    lines = content.splitlines(keepends=True)
    insert_at = 0
    for idx, line in enumerate(lines):
        s = line.strip()
        if s.startswith("#") or _RX_TAG_LINE.match(s):
            insert_at = idx + 1
        elif s:
            break
    type_line = f"@type: {group_label}\n"
    if insert_at > 0 and not lines[insert_at - 1].endswith("\n"):
        lines[insert_at - 1] += "\n"
    lines.insert(insert_at, type_line)
    return "".join(lines)


def _set_type_line(content: str, group_label: str) -> str:
    """Replace any existing @type: line with `group_label`, or insert one if absent."""
    lines = content.splitlines(keepends=True)
    replaced = False
    out: list[str] = []
    for line in lines:
        if _RX_TYPE_LINE.match(line.strip()):
            if not replaced:
                ending = "\n" if line.endswith("\n") else ""
                out.append(f"@type: {group_label}{ending}")
                replaced = True
            continue
        out.append(line)
    if replaced:
        return "".join(out)
    return _inject_type_line(content, group_label)


def _strip_type_lines(content: str) -> str:
    """Remove all @type: metadata lines from a card's markdown."""
    return "".join(
        line for line in content.splitlines(keepends=True) if not _RX_TYPE_LINE.match(line.strip())
    )


@dataclass
class BibleCard:
    """One plain-markdown off-manuscript Note/Index card (excluded from book exports)."""

    id: str
    title: str
    tag_key: str
    group: str
    content: str
    path: Path

    @property
    def group_key(self) -> str:
        return normalize_group_key(self.group)

    @property
    def category(self) -> str:
        """Backwards-compatible normalized group key ('notes' when ungrouped)."""
        return self.group_key or ALL_NOTES_KEY


class StoryBibleStore:
    """Reads and writes flat per-book Note cards under books/<book_id>/notes/*.md.

    Cards live flat in ``notes/`` by default and may declare an optional ``@type: Group``
    line for dynamic grouping. Legacy subfolder cards (``notes/<folder>/*.md``) are also
    read and edited seamlessly without migration.
    """

    def __init__(self, repository: BookRepository) -> None:
        self._repo = repository

    def notes_root(self, book_id: str) -> Path:
        return self._repo.root / book_id / "notes"

    def _legacy_fallback_group(self, root: Path, md_file: Path) -> str:
        if md_file.parent == root:
            return ""
        folder = md_file.parent.name
        if folder.lower() == ALL_NOTES_KEY:
            return ""
        return format_group_label(folder)

    def _load_card(self, root: Path, md_file: Path) -> BibleCard:
        content = md_file.read_text(encoding="utf-8")
        fallback_group = self._legacy_fallback_group(root, md_file)
        title, tag_key, group = extract_card_metadata(content, md_file.stem, fallback_group)
        rel = md_file.relative_to(root).with_suffix("").as_posix()
        return BibleCard(
            id=rel,
            title=title,
            tag_key=tag_key,
            group=group,
            content=content,
            path=md_file,
        )

    def list_cards(self, book: Book, group: str | None = None) -> list[BibleCard]:
        """List all cards for a book, or filter to a specific @type group."""
        root = self.notes_root(book.id)
        if not root.is_dir():
            return []

        cards: list[BibleCard] = []
        # Flat cards in notes/*.md first, then any legacy subfolder cards
        for md_file in sorted(root.glob("*.md")):
            cards.append(self._load_card(root, md_file))
        for subdir in sorted(p for p in root.iterdir() if p.is_dir()):
            for md_file in sorted(subdir.glob("*.md")):
                cards.append(self._load_card(root, md_file))

        target_key = normalize_group_key(group)
        if not target_key:
            return cards
        return [c for c in cards if c.group_key == target_key]

    def list_groups(self, book: Book) -> list[tuple[str, str]]:
        """Return sorted unique (group_key, display_label) pairs present in this book's cards."""
        seen: dict[str, str] = {}
        for card in self.list_cards(book):
            gkey = card.group_key
            if gkey and gkey not in seen:
                seen[gkey] = card.group
        return sorted(seen.items(), key=lambda pair: pair[1].lower())

    def create_card(
        self,
        book: Book,
        group: str = "",
        name: str = "Untitled",
        *,
        content: str | None = None,
    ) -> BibleCard:
        """Create a new flat plain-markdown card under books/<book_id>/notes/*.md."""
        root = self.notes_root(book.id)
        root.mkdir(parents=True, exist_ok=True)

        clean_name = name.strip() or "Untitled"
        group_key = normalize_group_key(group)
        group_label = format_group_label(group) if group_key else ""

        base_slug = slugify(clean_name)
        slug = base_slug
        n = 2
        while (root / f"{slug}.md").exists():
            slug = f"{base_slug}-{n}"
            n += 1

        tag_key = default_tag_key(clean_name)
        if content is None:
            header = f"# {clean_name}\n@tag: {tag_key}\n"
            if group_label:
                header += f"@type: {group_label}\n"
            body = f"{header}\n"
        else:
            body = _inject_type_line(content, group_label) if group_label else content

        path = root / f"{slug}.md"
        path.write_text(body, encoding="utf-8")
        return self._load_card(root, path)

    def save_card(self, book: Book, card: BibleCard, content: str) -> BibleCard:
        """Persist updated markdown for a card and refresh its parsed title/@tag/@type."""
        card.path.parent.mkdir(parents=True, exist_ok=True)
        card.path.write_text(content, encoding="utf-8")
        card.content = content
        fallback_group = self._legacy_fallback_group(self.notes_root(book.id), card.path)
        card.title, card.tag_key, card.group = extract_card_metadata(
            content,
            card.path.stem,
            fallback_group,
        )
        return card

    def delete_card(self, book: Book, card: BibleCard) -> bool:
        """Delete a Note card from disk."""
        if card.path.is_file():
            parent = card.path.parent
            card.path.unlink()
            self._prune_empty_legacy_dir(book.id, parent)
            return True
        return False

    def _prune_empty_legacy_dir(self, book_id: str, directory: Path) -> None:
        root = self.notes_root(book_id)
        if directory != root and directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()

    def rename_group(self, book: Book, group_key: str, new_name: str) -> str:
        """Rename a @type group across all its cards; returns the new normalized group key."""
        new_key = normalize_group_key(new_name)
        if not new_key:
            return ""
        new_label = format_group_label(new_name)
        cards = self.list_cards(book, group_key)
        for card in cards:
            updated = _set_type_line(card.content, new_label)
            self.save_card(book, card, updated)
        return new_key

    def ungroup_cards(self, book: Book, group_key: str) -> int:
        """Remove a @type group from its cards, keeping them ungrouped in flat Notes."""
        root = self.notes_root(book.id)
        cards = self.list_cards(book, group_key)
        for card in cards:
            cleaned = _strip_type_lines(card.content)
            old_parent = card.path.parent
            if old_parent != root:
                root.mkdir(parents=True, exist_ok=True)
                stem = card.path.stem
                dest = root / f"{stem}.md"
                n = 2
                while dest.exists():
                    dest = root / f"{stem}-{n}.md"
                    n += 1
                dest.write_text(cleaned, encoding="utf-8")
                card.path.unlink()
                card.path = dest
                self._prune_empty_legacy_dir(book.id, old_parent)
            else:
                card.path.write_text(cleaned, encoding="utf-8")
        return len(cards)

    def delete_group(self, book: Book, group_key: str) -> int:
        """Delete all cards belonging to a @type group."""
        cards = self.list_cards(book, group_key)
        deleted = 0
        for card in cards:
            if self.delete_card(book, card):
                deleted += 1
        return deleted

    def find_by_tag(self, book: Book, tag_key: str) -> BibleCard | None:
        """Find a card by its @tag key or title (case/space/hyphen-insensitive)."""
        needle = tag_key.strip().lower()
        if not needle:
            return None
        norm_needle = re.sub(r"[\s_-]+", "", needle)
        for card in self.list_cards(book):
            if card.tag_key.lower() == needle or card.title.lower() == needle:
                return card
            if (
                re.sub(r"[\s_-]+", "", card.tag_key.lower()) == norm_needle
                or re.sub(r"[\s_-]+", "", card.title.lower()) == norm_needle
            ):
                return card
        return None
