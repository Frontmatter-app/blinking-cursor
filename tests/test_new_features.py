"""Comprehensive tests for all new features, exporters, importers, plugins, and polish fixes."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from zipfile import ZipFile

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QMessageBox

from blinking_cursor.core.i18n import set_language
from blinking_cursor.core.settings import get_setting, set_setting
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.book_export import (
    export_cover_pdf,
    export_docx,
    export_epub,
    export_html,
    export_pdf,
)
from blinking_cursor.features.book_import import import_manuscript_file
from blinking_cursor.features.corkboard import CorkboardDialog, set_page_synopsis
from blinking_cursor.features.find_replace import find_matches, find_note_matches
from blinking_cursor.features.nw_formatting import NW_FORMAT_ACTIONS
from blinking_cursor.features.nw_tags.hovercard import resolve_tag_card
from blinking_cursor.features.snapshots import SnapshotsDialog
from blinking_cursor.features.sound_effects.synth import (
    EXTRA_SOUND_GENERATORS,
    ensure_extra_sound_file,
)
from blinking_cursor.features.spellcheck import SpellcheckPlugin
from blinking_cursor.features.story_matrix import (
    StoryMatrixDialog,
    build_story_matrix,
    extract_relations,
)
from blinking_cursor.features.writing_stats import (
    compute_book_stats,
    compute_streak,
    get_book_goals,
    set_book_goals,
)
from blinking_cursor.ui.main_window import MainWindow


@pytest.fixture(autouse=True)
def _isolate_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("BLINKING_CURSOR_HOME", str(tmp_path / "home"))
    set_language("en", persist=False)
    yield
    set_language("en", persist=False)


def test_no_keyboard_shortcut_collisions() -> None:
    fmt_shortcuts = {aid: sc for aid, _, _, sc, _ in NW_FORMAT_ACTIONS if sc}
    assert fmt_shortcuts["md_bold"] == "Ctrl+B"
    assert fmt_shortcuts["ignore"] == "Ctrl+Shift+I"
    # Story Bible moved to Ctrl+Shift+B and Dialogue Highlight stays on Ctrl+Shift+D
    assert "Ctrl+Shift+B" not in fmt_shortcuts.values()
    assert "Ctrl+Shift+D" not in fmt_shortcuts.values()


def test_settings_persistence_and_restore_preferences(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    repo.create_book("Prefs Book")
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    # Toggle preferences via services -> persisted to settings.json
    win.plugins.state.services["sound_effects"].set_muted(True)
    win.plugins.state.services["sound_effects"].set_keystroke_enabled(True)
    win.plugins.state.services["sound_effects"].set_ambient_mode("rain")
    win.plugins.state.services["smart_typography"].set_enabled(False)
    win.plugins.state.services["dialogue_highlight"].toggle()  # True -> False
    win.plugins.state.services["spellcheck"].set_enabled(False)
    win.plugins.state.services["focus_mode"].toggle()  # False -> True
    win.plugins.state.services["focus_mode"].toggle_typewriter()  # False -> True
    win.resize(980, 680)
    win.save_window_geometry()

    assert get_setting("sound_muted") is True
    assert get_setting("ambient_sound") == "rain"
    assert get_setting("typewriter_mode") is True

    # Fresh window restores every preference cleanly
    win2 = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win2)
    win2.restore_preferences()

    assert win2.plugins.state.services["sound_effects"].muted is True
    assert win2.plugins.state.services["sound_effects"].keystroke_enabled is True
    assert win2.plugins.state.services["sound_effects"].ambient_mode == "rain"
    assert win2.plugins.state.services["smart_typography"].enabled is False
    assert win2.plugins.state.services["dialogue_highlight"].enabled is False
    assert win2.plugins.state.services["spellcheck"].enabled is False
    assert win2.plugins.state.services["focus_mode"].enabled is True
    assert win2.plugins.state.services["focus_mode"].typewriter_enabled is True
    assert win2.width() == 980


def test_duplicate_book_multi_shelf_search_library_switch_and_delete_confirm(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = BookRepository(tmp_path / "lib1")
    b1 = repo.create_book("Alpha Novel", include_front_matter=False)
    repo.save_page(b1, 0, "# Chapter 1\n\nOriginal prose.")
    b2 = repo.create_book("Beta Essays", include_front_matter=False)

    # Duplicate book creates independent copy
    copy = repo.duplicate_book(b1.id)
    assert copy is not None
    assert copy.id != b1.id
    assert "Alpha Novel" in copy.title
    assert copy.pages[0].content == "# Chapter 1\n\nOriginal prose."

    # Multi-shelf organization & search filter
    repo.set_book_shelf(b1, "Fiction")
    repo.set_book_shelf(b2, "Nonfiction")
    assert repo.list_shelves() == ["Fiction", "Nonfiction"]

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    assert win.shelf_view.available_shelves() == ["Fiction", "Nonfiction"]

    win.shelf_view.set_active_shelf("Fiction")
    assert [b.id for b in win.shelf_view.filtered_books()] == [b1.id]

    win.shelf_view.set_active_shelf("")
    win.shelf_view.open_search()
    win.shelf_view.set_search_query("Beta")
    assert [b.id for b in win.shelf_view.filtered_books()] == [b2.id]
    win.shelf_view.close_search()
    # Closing shelf search must keep the inset shelf switcher pill visible when shelves exist
    assert not win.shelf_view._switcher_pill.isHidden()

    # Switching shelves via the pill plays foley sound
    sfx = win.plugins.state.services["sound_effects"]
    sfx.played_log.clear()
    win.shelf_view._on_pill_shelf_selected("Fiction")
    assert "book_hit" in sfx.played_log
    win.shelf_view._on_pill_shelf_selected("")

    # Delete confirmation respects Cancel (No) and deletes on Yes
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.No)
    )
    win.shelf_view._canvas._confirm_delete(b2)
    assert repo.load_book(b2.id) is not None

    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    )
    win.shelf_view._canvas._confirm_delete(b2)
    assert repo.load_book(b2.id) is None

    # Switch library folder to a sync directory
    lib2 = tmp_path / "icloud_sync"
    books_lib2 = win.switch_library_dir(lib2, persist=True)
    assert win.repository.root == lib2
    assert len(books_lib2) == 1
    assert get_setting("library_dir") == str(lib2)


def test_docx_cover_pdf_rich_pdf_rtl_epub_and_manuscript_import(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Voyage", size="trade", include_front_matter=False)
    long_prose = "\n\n".join(
        f"Paragraph {i}: **Bold** and _italic_ and [u]underlined[/u] "
        "words filling a long print page."
        for i in range(1, 55)
    )
    repo.save_page(
        book,
        0,
        "## Chapter One\n\n- First bullet\n- Second bullet\n\n"
        f"1. Step one\n2. Step two\n\n{long_prose}",
    )

    # 1) DOCX Standard Manuscript Format export
    docx_path = export_docx(book, tmp_path / "voyage.docx")
    assert docx_path.is_file()
    with ZipFile(docx_path, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "<w:b/>" in doc_xml
        assert "<w:i/>" in doc_xml
        assert '<w:u w:val="single"/>' in doc_xml
        assert "Chapter One" in doc_xml
        assert "word/header1.xml" in zf.namelist()

    # 2) Rich PDF export auto-paginates long pages without truncation
    pdf_path = export_pdf(book, tmp_path / "voyage.pdf", repository=repo)
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert pdf_bytes.count(b"/Type /Page\n") + pdf_bytes.count(b"/Type /Page ") >= 3

    # 3) Wraparound print cover PDF (Back + Spine + Front)
    cover_path = export_cover_pdf(book, tmp_path / "voyage_cover.pdf", repository=repo)
    assert cover_path.is_file()
    assert cover_path.read_bytes().startswith(b"%PDF-")

    # 4) HTML & EPUB list rendering + Arabic RTL support
    book.metadata["language"] = "ar"
    html_txt = export_html(book, tmp_path / "voyage.html").read_text(encoding="utf-8")
    assert 'lang="ar" dir="rtl"' in html_txt
    assert "<ul>" in html_txt and "<ol>" in html_txt

    epub_path = export_epub(book, tmp_path / "voyage.epub", repository=repo)
    with ZipFile(epub_path, "r") as zf:
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        assert "<dc:language>ar</dc:language>" in opf
        assert 'page-progression-direction="rtl"' in opf

    # 5) Import .docx and .md back onto the bookshelf
    imported_docx = import_manuscript_file(repo, docx_path, include_front_matter=False)
    assert imported_docx.page_count >= 2
    assert "Chapter One" in imported_docx.pages[0].content

    md_src = tmp_path / "sample_story.md"
    md_src.write_text(
        "# Chapter Alpha\n\nOpening line.\n\n## Chapter Beta\n\nSecond line.\n", encoding="utf-8"
    )
    imported_md = import_manuscript_file(repo, md_src, include_front_matter=True)
    assert imported_md.title == "sample story"
    assert any("Chapter Alpha" in p.content for p in imported_md.pages)
    assert any("Chapter Beta" in p.content for p in imported_md.pages)


def test_split_page_at_cursor_and_side_by_side_reference_mode(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Split & Ref", include_front_matter=False)
    repo.save_page(book, 0, "First paragraph.\n\nSecond paragraph.")
    repo.add_page(book, "Chapter Two page.")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.open_book(book)

    # Split page 0 right before "Second paragraph."
    ed = win.book_view.left_editor
    c = ed.textCursor()
    c.setPosition(len("First paragraph.\n\n"))
    ed.setTextCursor(c)
    created = win.book_view.split_page_at_cursor(ed)
    assert created is not None
    assert win.book_view.book.pages[0].content == "First paragraph."
    assert win.book_view.book.pages[1].content == "Second paragraph."
    assert win.book_view.book.pages[2].content == "Chapter Two page."

    # Side-by-side reference mode: pin Story Bible card on left while writing on right
    bible = win.plugins.state.services["story_bible"]
    ada = bible.store.create_card(
        book, "Character", "Ada", content="# Ada\n@tag: Ada\n\nNavigator.\n"
    )
    tag_index = win.plugins.state.services["nw_tags"]
    resolved = resolve_tag_card(book, "Ada", tag_index, win.plugins, win.book_view)
    assert resolved is not None and resolved.on_pin_side is not None

    resolved.on_pin_side()
    assert win.book_view.is_in_reference_mode
    assert win.book_view.reference_card_id == ada.id
    assert "Navigator." in win.book_view.left_editor.toPlainText()
    assert "Second paragraph." in win.book_view.right_editor.toPlainText()

    # Editing left reference page saves straight back to Ada's Story Bible card!
    win.book_view.left_editor.setPlainText("# Ada\n@tag: Ada\n\nMaster navigator.")
    assert "Master navigator." in ada.path.read_text(encoding="utf-8")

    # Turning forward in reference mode advances the right manuscript page while keeping Ada pinned
    win.book_view.next_spread()
    assert win.book_view.is_in_reference_mode
    assert "Chapter Two page." in win.book_view.right_editor.toPlainText()
    assert "Master navigator." in win.book_view.left_editor.toPlainText()

    # Escape exits reference mode cleanly back to standard two-page spread
    win.book_view.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert not win.book_view.is_in_reference_mode
    assert win._stack.currentWidget() is win.book_view


def test_corkboard_outliner_synopsis_edit_and_page_reordering(qtbot, tmp_path: Path) -> None:
    assert "%Synopsis: Storm hits." in set_page_synopsis("## Ch 1\n\nBody.", "Storm hits.")

    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Reorderable", include_front_matter=False)
    repo.save_page(book, 0, "## Chapter 1\n\nFirst.")
    repo.add_page(book, "## Chapter 2\n\nSecond.")
    book.metadata["ribbon_page"] = 1
    repo.save_metadata(book)

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.open_book(book)

    dlg = CorkboardDialog(book, win.plugins, book_view=win.book_view)
    qtbot.addWidget(dlg)
    assert dlg.card_list.count() == 2

    # Edit synopsis on card 0 -> updates %Synopsis: in page 0
    dlg.synopsis_edit.setPlainText("Opening hook.")
    assert "%Synopsis: Opening hook." in book.pages[0].content

    # Move page 0 down -> swaps Chapter 1 and Chapter 2 and shifts ribbon_page to 0!
    dlg._move_selected(+1)
    assert book.pages[0].content.startswith("## Chapter 2")
    assert book.pages[1].content.startswith("## Chapter 1")
    assert book.metadata["ribbon_page"] == 0


def test_offline_spellcheck_whitelists_story_bible_and_custom_dictionary(
    qtbot, tmp_path: Path
) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Fantasy Realm", include_front_matter=False)
    repo.save_page(book, 0, "Zephryia walked past the flurbx gate.")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    bible = win.plugins.state.services["story_bible"]
    bible.store.create_card(book, "Character", "Zephryia", content="# Zephryia\n@tag: Zephryia\n")
    win.open_book(book)

    sp: SpellcheckPlugin = win.plugins.state.services["spellcheck"]
    assert sp.checker.is_correct("Zephryia", book.id) is True
    assert sp.checker.is_correct("walked", book.id) is True
    assert sp.checker.is_correct("flurbx", book.id) is False
    assert sp.checker.suggest("wlak", book.id)  # edit-distance suggestion exists

    # Highlight marks only the unknown typo, not Zephryia
    spans: list[tuple[int, int]] = []
    sp.highlight_block(
        "Zephryia walked past the flurbx gate.",
        lambda s, n, _f: spans.append((s, n)),
    )
    assert len(spans) == 1
    assert (
        "Zephryia walked past the flurbx gate."[spans[0][0] : spans[0][0] + spans[0][1]] == "flurbx"
    )

    # Adding to per-book dictionary persists and clears highlight
    sp.add_word_to_book(book, "flurbx")
    assert sp.checker.is_correct("flurbx", book.id) is True
    assert (repo.root / book.id / "dictionary.txt").is_file()


def test_snapshots_diff_and_safe_restore(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Editions", include_front_matter=False)
    repo.save_page(book, 0, "Draft one sentence.")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    snaps = win.plugins.state.services["snapshots"]

    snap1 = snaps.create_snapshot(book, label="Draft 1")
    assert snap1 is not None
    repo.save_page(book, 0, "Draft two rewritten sentence.")

    diffs = snaps.store.diff_against_book(book, snap1)
    assert len(diffs) == 1
    assert "-Draft one sentence." in diffs[0][1]
    assert "+Draft two rewritten sentence." in diffs[0][1]

    dlg = SnapshotsDialog(book, snaps.store, win.plugins, book_view=win.book_view)
    qtbot.addWidget(dlg)
    assert dlg.snap_list.count() == 1

    # Restoring Draft 1 creates a safety backup ("Before Restore") and restores text!
    assert snaps.store.restore_snapshot(book, snap1, create_safety_backup=True) is True
    assert repo.load_book(book.id).pages[0].content == "Draft one sentence."
    assert len(snaps.store.list_snapshots(book)) == 2


def test_writing_goals_daily_log_streak_sprint_and_story_matrix(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Epic", include_front_matter=False)
    repo.save_page(
        book,
        0,
        "## Chapter 1\n@pov: Clara\n@char: Clara, Tomas\n"
        "@location: Pier\n@plot: Heist\n\nOne two three.",
    )
    set_book_goals(book, repo, book_words=50000, daily_words=1000)
    assert get_book_goals(book) == (50000, 1000)

    assert (
        compute_streak(
            {"2026-12-24": 500, "2026-12-25": 400, "2026-12-26": 200}, today=date(2026, 12, 26)
        )
        == 3
    )
    assert compute_streak({"2026-12-24": 500, "2026-12-25": 400}, today=date(2026, 12, 26)) == 2

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    bible = win.plugins.state.services["story_bible"]
    bible.store.create_card(
        book,
        "Character",
        "Clara",
        content="# Clara\n@tag: Clara\n@relation: Tomas | co-conspirator\n\nSharp.\n",
    )
    win.open_book(book)

    # Writing adds words to today's daily log
    win.book_view.left_editor.setPlainText(
        "## Chapter 1\n@pov: Clara\n@char: Clara, Tomas\n"
        "@location: Pier\n@plot: Heist\n\nOne two three four five six."
    )
    live_book = win.book_view.book
    assert live_book is not None
    stats = compute_book_stats(live_book)
    assert stats.today_words >= 3
    assert stats.book_word_goal == 50000

    # Sprint timer starts, ticks, and emits sprint.finished -> plays sprint_chime
    ws = win.plugins.state.services["writing_stats"]
    sfx = win.plugins.state.services["sound_effects"]
    sfx.played_log.clear()
    ws.start_sprint(win.book_view, book, minutes=1)
    assert ws.sprint_active is True
    ws._sprint_remaining = 1
    ws._on_sprint_tick()
    assert ws.sprint_active is False
    assert "sprint_chime" in sfx.played_log

    # Story Matrix & Relationship Map
    rows, cols = build_story_matrix(book)
    assert len(rows) == 1
    assert cols["characters"] == ["Clara", "Tomas"]
    assert cols["locations"] == ["Pier"]
    assert cols["plots"] == ["Heist"]
    rels = extract_relations(book, win.plugins)
    assert len(rels) == 1 and rels[0].target == "Tomas"

    mdlg = StoryMatrixDialog(book, win.plugins, book_view=win.book_view)
    qtbot.addWidget(mdlg)
    assert mdlg.table.item(0, 0).text() == "★"  # Clara is POV
    assert mdlg.table.item(0, 1).text() == "●"  # Tomas is present


def test_find_replace_regex_whole_word_notes_undo_and_extra_sounds(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Regex Book", include_front_matter=False)
    repo.save_page(book, 0, "The cat sat on the caterpillar.")

    assert len(find_matches(book, "cat", whole_word=False)) == 2
    assert len(find_matches(book, "cat", whole_word=True)) == 1
    assert len(find_matches(book, r"c\w+r", use_regex=True)) == 1

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    bible = win.plugins.state.services["story_bible"]
    bible.store.create_card(book, "", "Pet Note", content="# Pet Note\n\nA stray cat.\n")
    win.open_book(book)

    assert len(find_note_matches(book, win.plugins, "cat", whole_word=True)) == 1

    fr = win.plugins.state.services["find_replace"]
    bar = fr.open_for_book_view(win.book_view, replace=True, initial_query="cat")
    assert bar is not None
    bar._toggle_whole_word()
    bar.replace_input.setText("fox")
    assert bar.replace_all() == 1
    assert repo.load_book(book.id).pages[0].content == "The fox sat on the caterpillar."

    # Single-step Undo Replace All restores previous text!
    assert bar.undo_last_replace_all() == 1
    assert repo.load_book(book.id).pages[0].content == "The cat sat on the caterpillar."

    # Extra procedural sounds (keystroke, chime, rain, fireplace, library) synthesize valid WAVs
    for name in EXTRA_SOUND_GENERATORS:
        wav = ensure_extra_sound_file(tmp_path / "extra_sounds", name)
        assert wav is not None and wav.is_file() and wav.stat().st_size > 500
    _ = set_setting
