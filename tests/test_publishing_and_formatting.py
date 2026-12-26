"""Tests for manuscript formatting, Focus Mode, Quick Jump, Designer tools, and Exporters."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

from PyQt6.QtWidgets import QMenu, QPlainTextEdit

from blinking_cursor.core.design import apply_cover_preset, design_of
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.book_designer.dialog import BookDesignerDialog
from blinking_cursor.features.book_export import (
    export_epub,
    export_html,
    export_markdown,
    export_pdf,
)
from blinking_cursor.features.nw_formatting import ACTION_MAP, build_format_menu
from blinking_cursor.features.quick_jump import collect_jump_entries
from blinking_cursor.ui.main_window import MainWindow


def test_manuscript_formatting_actions_and_hidden_menu(qtbot) -> None:
    ed = QPlainTextEdit()
    qtbot.addWidget(ed)

    # Inline markdown + hidden shortcodes
    ed.setPlainText("hello")
    ed.selectAll()
    ACTION_MAP["md_bold"](ed)
    assert ed.toPlainText() == "**hello**"
    ed.selectAll()
    ACTION_MAP["md_bold"](ed)  # toggles cleanly off
    assert ed.toPlainText() == "hello"

    ed.selectAll()
    ACTION_MAP["sc_uline"](ed)
    assert ed.toPlainText() == "[u]hello[/u]"

    ed.setPlainText("super")
    ed.selectAll()
    ACTION_MAP["sc_sup"](ed)
    assert ed.toPlainText() == "[sup]super[/sup]"

    # Block headings & alignment & comment
    ed.setPlainText("Chapter One")
    ACTION_MAP["h2"](ed)
    assert ed.toPlainText() == "## Chapter One"
    ACTION_MAP["align_c"](ed)
    assert ed.toPlainText() == ">> Chapter One <<"
    ACTION_MAP["comment"](ed)
    assert ed.toPlainText() == "% Chapter One"
    ACTION_MAP["clear_blk"](ed)
    assert ed.toPlainText() == "Chapter One"

    # Smart quotes replacement
    ed.setPlainText('"Hello," she said.')
    ACTION_MAP["repl_dbl"](ed)
    assert ed.toPlainText() == "“Hello,” she said."

    # Hidden Format menu builds with More Formats submenu
    parent_menu = QMenu()
    fmt = build_format_menu(ed, parent_menu)
    titles = [a.text() for a in fmt.actions() if a.text()]
    assert any("More Formats" in t for t in titles)
    assert any("Bold" in t for t in titles)


def test_book_designer_shapes_ornaments_presets_and_undo_redo(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Windward", size="hardcover")
    dlg = BookDesignerDialog(book, repo)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.waitExposed(dlg)

    # Add ornament & shape, verify undo/redo
    dlg.canvas.add_text_item(text="❦", role="ornament", start_editing=False)
    assert len(dlg.design.front.text_items) == 2

    dlg.canvas.add_shape_item("double_line")
    assert len(dlg.design.front.shape_items) == 1

    dlg.undo()
    assert len(dlg.design.front.shape_items) == 0
    dlg.redo()
    assert len(dlg.design.front.shape_items) == 1

    # Edit title first, then apply one-click Gold Foil preset -> must preserve the edited title!
    dlg.design.front.text_items[0].text = "Edited Before Preset"
    apply_cover_preset(dlg.design, "Gold Foil", book.title)
    assert dlg.design.front.text_items[0].text == "Edited Before Preset"
    assert dlg.design.front.material == "leather"
    assert dlg.design.spine.raised_bands is True
    assert dlg.design.interior.page_edge_color == "#d4af37"
    dlg.canvas.update()


def test_focus_mode_and_quick_jump_with_front_matter_and_tags(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("The Glass Harbour")
    # Write into Body Matter Page 1 (index 9) with story tags
    repo.save_page(
        book,
        9,
        "## Chapter One\n@pov: Clara\n@location: Lantern Quay\nFirst line.\nSecond line.",
    )

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    win.open_book(book)

    # Focus mode toggles paragraph dimming + word count badge
    focus = win.plugins.state.services["focus_mode"]
    assert focus.toggle() is True
    assert focus.enabled is True
    assert focus.toggle() is False

    # Quick jump lists Front Matter, Chapter One, and @pov / @location tags
    entries = collect_jump_entries(book, win.plugins)
    labels = [lbl for lbl, _ in entries]
    assert any("Title Page" in lbl or "The Glass Harbour" in lbl for lbl in labels)
    assert any("Chapter One" in lbl for lbl in labels)
    assert any("@pov: Clara" in lbl for lbl in labels)
    assert any("@location: Lantern Quay" in lbl for lbl in labels)

    # Jumping to Body Matter Page 1 (index 9) shows Arabic "1" on right page!
    win.book_view.go_to_page(9)
    assert win.book_view.active_page_index == 9
    assert win.book_view._right_num.text() == "1"

    # Going to Spread 0 shows Inside Front Hardcover (Endpaper) with NO title bar or left editor
    win.book_view.go_to_page(1)
    assert win.book_view.spread_left_index == 0
    assert not win.book_view._title_edit.isVisible()
    assert not win.book_view.left_editor.isVisible()
    assert "#! The Glass Harbour" in win.book_view.right_editor.toPlainText()


def test_title_syncs_and_persists_across_front_spine_shelf_and_pages(
    qtbot,
    tmp_path: Path,
) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Untitled")

    # 1) Edit the title on the Front Cover inside BookDesignerDialog
    dlg = BookDesignerDialog(book, repo)
    qtbot.addWidget(dlg)
    dlg.design.front.text_items[0].text = "The Glass Ship"
    from blinking_cursor.core.design import save_design_to_book
    from blinking_cursor.features.book_designer import BookDesignerPlugin

    new_t = BookDesignerPlugin._extract_updated_title(dlg.design, book.title)
    assert new_t == "The Glass Ship"
    save_design_to_book(book, dlg.design)
    repo.rename_book(book, new_t)

    # Reload from disk -> Front cover, Spine, Half-Title, and Title Page all have "The Glass Ship"!
    reloaded = repo.load_book(book.id)
    assert reloaded is not None
    assert reloaded.title == "The Glass Ship"
    d = design_of(reloaded)
    assert d.front.text_items[0].text == "The Glass Ship"
    assert d.spine.text_items[0].text == "The Glass Ship"
    assert "#! The Glass Ship" in reloaded.pages[1].content
    assert "#! The Glass Ship" in reloaded.pages[3].content

    # 2) Rename again inside the book -> Front & Spine stay synced after reload!
    repo.rename_book(reloaded, "Lanterns at Dawn")
    reloaded2 = repo.load_book(book.id)
    assert reloaded2 is not None
    assert reloaded2.title == "Lanterns at Dawn"
    d2 = design_of(reloaded2)
    assert d2.front.text_items[0].text == "Lanterns at Dawn"
    assert d2.spine.text_items[0].text == "Lanterns at Dawn"
    assert "#! Lanterns at Dawn" in reloaded2.pages[1].content
    assert "#! Lanterns at Dawn" in reloaded2.pages[3].content


def test_auto_toc_updates_live_with_roman_and_arabic_page_numbers(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Harbor Lights")
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.open_book(book)

    # Add Chapter Two on a new body page (index 10 -> Body Page 2)
    win.book_view.go_to_page(9)
    win.book_view.next_spread()  # creates index 10
    win.book_view.left_editor.setPlainText("## Chapter Two\n\nThe storm broke at midnight.")

    toc_page = repo.load_book(book.id).pages[6]
    assert toc_page.section == "Table of Contents"
    assert "Preface  ·  vii" in toc_page.content
    assert "Introduction  ·  viii" in toc_page.content
    assert "Chapter One  ·  1" in toc_page.content
    assert "Chapter Two  ·  2" in toc_page.content


def test_exporters_produce_valid_markdown_html_epub_and_pdf(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Salt & Lanterns", size="trade")
    repo.save_page(
        book,
        9,
        (
            "## Chapter One\n@char: Clara\n% private note\n\n"
            "**Bold** and _italic_ with [u]underline[/u].\n\nSecond paragraph."
        ),
    )
    d = design_of(book)
    assert d.interior.paragraph_style == "novel"

    md_path = export_markdown(book, tmp_path / "book.md")
    md_txt = md_path.read_text(encoding="utf-8")
    assert "Salt & Lanterns" in md_txt
    assert "## Chapter One" in md_txt
    assert "private note" not in md_txt
    assert "@char" not in md_txt

    html_path = export_html(book, tmp_path / "book.html")
    html_txt = html_path.read_text(encoding="utf-8")
    assert "<strong>Bold</strong>" in html_txt
    assert "<u>underline</u>" in html_txt
    assert "text-indent: 1.6em" in html_txt  # Novel paragraph indent CSS

    epub_path = export_epub(book, tmp_path / "book.epub", repository=repo)
    assert epub_path.is_file()
    with ZipFile(epub_path, "r") as zf:
        names = zf.namelist()
        assert names[0] == "mimetype"
        assert zf.read("mimetype") == b"application/epub+zip"
        assert "META-INF/container.xml" in names
        assert "OEBPS/content.opf" in names
        assert "OEBPS/nav.xhtml" in names
        assert "OEBPS/cover.png" in names

    pdf_path = export_pdf(book, tmp_path / "book.pdf", repository=repo)
    assert pdf_path.is_file()
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000
