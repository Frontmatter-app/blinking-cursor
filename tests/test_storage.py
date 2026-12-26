"""Tests for plain-markdown BookRepository and deterministic Gloss-style spine looks."""

from __future__ import annotations

from pathlib import Path

from blinking_cursor.core.models import BOOK_SIZES, look_of, spine_width_for_pages, to_roman
from blinking_cursor.core.storage import BookRepository


def test_empty_library_creates_untitled_book_with_print_front_matter(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    books = repo.list_books(ensure_default=True)
    assert len(books) == 1
    book = books[0]
    assert book.title == "Untitled"
    # Spread 0..4: Endpaper (0), Half-Title (1), Also By (2), Title (3), Copyright (4),
    # Dedication (5), Contents (6), Preface (7), Intro (8), Body Page 1 (9) — zero blank fillers!
    assert book.page_count == 10
    assert book.pages[0].kind == "endpaper"
    assert book.pages[1].section == "Half-Title Page"
    assert book.pages[2].section == "Also By"
    assert book.pages[3].section == "Title Page"
    assert "#! Untitled" in book.pages[3].content
    assert book.pages[4].section == "Copyright Page"
    assert book.pages[5].section == "Dedication & Epigraph"
    assert book.pages[6].section == "Table of Contents"
    assert book.pages[7].section == "Preface"
    assert book.pages[8].section == "Introduction"
    assert book.first_body_page_index() == 9
    assert book.first_body_page_index() % 2 == 1  # Body starts on a Right-hand (recto) page!
    # Every non-endpaper page has real starter content (no accidental empty filler pages)
    for pg in book.pages[1:]:
        assert pg.content.strip() != ""
    assert book.display_page_number(0) == ""
    assert book.display_page_number(5) == to_roman(5)
    assert book.display_page_number(6) == to_roman(6)
    assert book.display_page_number(9) == "1"
    assert (tmp_path / book.id / "pages" / "0001.md").is_file()
    assert (tmp_path / book.id / "pages" / "0010.md").is_file()


def test_plain_markdown_pages_persist_and_reload(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("The Quiet Sea", include_front_matter=False)
    repo.save_page(book, 0, "# Chapter One\n\n@pov: Clara\n\nThe tide went out.")
    repo.add_page(book, "Second page with **bold** and _italic_.")

    assert (
        (tmp_path / book.id / "pages" / "0001.md")
        .read_text(encoding="utf-8")
        .startswith("# Chapter One")
    )
    assert (tmp_path / book.id / "pages" / "0002.md").read_text(encoding="utf-8") == (
        "Second page with **bold** and _italic_."
    )

    reloaded = repo.load_book(book.id)
    assert reloaded is not None
    assert reloaded.title == "The Quiet Sea"
    assert reloaded.page_count == 2
    assert reloaded.pages[1].content == "Second page with **bold** and _italic_."

    # Edit an earlier page and verify persistence
    repo.save_page(reloaded, 0, "# Chapter One (Revised)")
    reloaded_again = repo.load_book(book.id)
    assert reloaded_again is not None
    assert reloaded_again.pages[0].content == "# Chapter One (Revised)"
    assert reloaded_again.pages[1].content == "Second page with **bold** and _italic_."


def test_rename_and_delete_book(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Draft")
    repo.rename_book(book, "Final Draft")
    loaded = repo.load_book(book.id)
    assert loaded is not None
    assert loaded.title == "Final Draft"

    repo.delete_book(book.id)
    assert repo.load_book(book.id) is None


def test_look_of_width_tracks_pages_and_height_tracks_practical_size() -> None:
    thin_a = look_of("book-a", page_count=1, size="pocket")
    thin_b = look_of("book-b", page_count=1, size="pocket")
    medium = look_of("book-a", page_count=12, size="trade")
    thick = look_of("book-a", page_count=35, size="large")

    # Width depends purely on page count
    assert thin_a.width == thin_b.width == spine_width_for_pages(1)
    assert medium.width > thin_a.width
    assert thick.width > medium.width

    # Height depends purely on chosen practical trim size
    assert thin_a.height == BOOK_SIZES["pocket"].spine_height
    assert medium.height == BOOK_SIZES["trade"].spine_height
    assert thick.height == BOOK_SIZES["large"].spine_height
    assert thin_a.height < medium.height < thick.height


def test_book_size_and_shelf_order_persist(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    b1 = repo.create_book("Pocket Notes", size="pocket")
    b2 = repo.create_book("Grand Atlas", size="large")
    b3 = repo.create_book("Novel", size="hardcover")

    assert repo.load_book(b1.id).size == "pocket"
    assert repo.load_book(b2.id).size == "large"
    assert repo.load_book(b3.id).size == "hardcover"

    repo.set_shelf_order([b3.id, b1.id, b2.id])
    reordered = [b.id for b in repo.list_books()]
    assert reordered == [b3.id, b1.id, b2.id]
