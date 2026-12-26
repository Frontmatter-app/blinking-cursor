"""Tests for in-between page ops, in-book Story Bible spreads, and @tag hover cards."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QMenu

from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.auto_toc import find_toc_page_index
from blinking_cursor.features.book_export.exporters import export_markdown
from blinking_cursor.features.nw_tags.hovercard import (
    extract_tag_at_column,
    resolve_tag_card,
)
from blinking_cursor.features.quick_jump import collect_bible_entries
from blinking_cursor.features.story_bible import ALL_NOTES_KEY
from blinking_cursor.ui.main_window import MainWindow


def test_insert_and_delete_pages_inherit_kind_shift_ribbon_and_update_toc(
    qtbot,
    tmp_path: Path,
) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Long Novel", size="trade")

    body_start = next(pg.index for pg in book.pages if pg.kind == "body")
    repo.save_page(book, body_start, "# Chapter 1\n\nOpening scene.")
    ch2 = repo.add_page(book, "# Chapter 2\n\nLater scene.")

    book.metadata["ribbon_page"] = ch2.index
    repo.save_metadata(book)

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.open_book(book)

    # 1) Insert a new Front Matter page right after Dedication -> inherits front_matter
    dedication_idx = next(pg.index for pg in book.pages if "Dedication" in pg.section)
    inserted_fm = win.book_view.insert_page_after(
        dedication_idx, content="##! Epigraph\n\n_Quote._"
    )
    assert inserted_fm is not None
    assert inserted_fm.kind == "front_matter"
    assert inserted_fm.index == dedication_idx + 1
    assert win.book_view.book.pages[0].kind == "endpaper"
    assert win.book_view.pinned_ribbon_page() == ch2.index + 1

    # 2) Insert an in-between Body page right after Chapter 1 -> inherits body & shifts Chapter 2
    ch1_idx = next(pg.index for pg in win.book_view.book.pages if "# Chapter 1" in pg.content)
    inserted_body = win.book_view.insert_page_after(ch1_idx, content="Extra Chapter 1 scene.")
    assert inserted_body is not None
    assert inserted_body.kind == "body"
    assert inserted_body.index == ch1_idx + 1

    ch2_now = next(pg.index for pg in win.book_view.book.pages if "# Chapter 2" in pg.content)
    assert win.book_view.book.display_page_number(ch2_now) == "3"
    assert win.book_view.pinned_ribbon_page() == ch2_now

    toc_idx = find_toc_page_index(win.book_view.book)
    assert toc_idx is not None
    toc_text = win.book_view.book.pages[toc_idx].content
    assert "Chapter 1  ·  1" in toc_text
    assert "Chapter 2  ·  3" in toc_text

    # 3) Never insert before endpaper (index 0) and never delete endpaper
    clamped = repo.insert_page(win.book_view.book, 0, "Should land at index 1")
    assert clamped.index == 1
    assert win.book_view.book.pages[0].kind == "endpaper"
    assert win.book_view.delete_page(0) is False

    # 4) Delete the extra pages and verify ribbon & TOC shift back cleanly
    assert win.book_view.delete_page(1) is True
    extra_idx = next(
        pg.index for pg in win.book_view.book.pages if "Extra Chapter 1 scene." in pg.content
    )
    assert win.book_view.delete_page(extra_idx) is True
    ch2_after_del = next(pg.index for pg in win.book_view.book.pages if "# Chapter 2" in pg.content)
    assert win.book_view.book.display_page_number(ch2_after_del) == "2"
    assert win.book_view.pinned_ribbon_page() == ch2_after_del

    reloaded = repo.load_book(book.id)
    assert reloaded is not None
    assert reloaded.pages[ch2_after_del].content.startswith("# Chapter 2")
    assert reloaded.metadata.get("ribbon_page") == ch2_after_del


def test_page_context_menu_and_overflow_dog_ear_insert(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Draft", include_front_matter=False)
    repo.save_page(book, 0, "Page one")
    repo.add_page(book, "Page two")
    repo.add_page(book, "Page three")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(1040, 700)
    win.show()
    qtbot.waitExposed(win)
    win.open_book(book)

    menu = QMenu()
    win.book_view._extend_page_context_menu(menu, win.book_view.right_editor)
    labels = [a.text() for a in menu.actions()]
    assert any("Insert Page After" in lbl for lbl in labels)
    assert any("Insert Page Before" in lbl for lbl in labels)
    assert any("Delete Page" in lbl for lbl in labels)

    win.book_view._right_overflow = True
    s = win.book_view.spread_rect()
    dog_ear_pt = QPointF(s.right() - 8.0, s.bottom() - 8.0)

    win.book_view.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            dog_ear_pt,
            dog_ear_pt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    win.book_view.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            dog_ear_pt,
            dog_ear_pt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert win.book_view.book.page_count == 4
    assert win.book_view.active_page_index == 2
    assert win.book_view.book.pages[3].content == "Page three"


def test_in_book_story_bible_spreads_exclude_from_export_and_unregister_cleanly(
    qtbot,
    tmp_path: Path,
) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Stormglass", include_front_matter=False)
    repo.save_page(book, 0, "# Chapter 1\n@char: Ada\n\nA lantern flickered in the fog.")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(1120, 720)
    win.show()
    qtbot.waitExposed(win)

    shelf_menu = win.shelf_view._canvas.build_context_menu(book)
    shelf_labels = [a.text() for a in shelf_menu.actions() if not a.isSeparator()]
    assert "Notes" in shelf_labels

    win.open_book(book)
    assert not win.book_view.is_in_note_mode

    bible = win.plugins.state.services["story_bible"]
    # Brand-new book starts with just 2 quiet tabs: Book + Notes (no fiction clutter)
    tabs = bible._tabs[id(win.book_view)]
    assert tabs.tab_keys == ["story", ALL_NOTES_KEY]

    # Seed flat cards: one ungrouped, two with custom @type groups (works for any genre!)
    plain = bible.store.create_card(
        book,
        "",
        "Research Idea",
        content="# Research Idea\n@tag: ResearchIdea\n\nCheck archival tide charts.\n",
    )
    assert plain.path.parent == bible.store.notes_root(book.id)
    assert plain.group == ""

    ada = bible.store.create_card(
        book,
        "Character",
        "Ada Vance",
        content="# Ada Vance\n@tag: Ada\n@relation: SaltHarbor | birthplace\n\nCartographer.\n",
    )
    harbor = bible.store.create_card(
        book,
        "Source",
        "Salt Harbor",
        content="# Salt Harbor\n@tag: SaltHarbor\n\nFoggy stone piers.\n",
    )
    assert ada.path.parent == bible.store.notes_root(book.id)
    assert harbor.path.parent == bible.store.notes_root(book.id)

    # Open flat Notes deck -> shows all 3 cards and refreshes dynamic @type tabs
    bible.open_section_in_book(win.book_view, book, ALL_NOTES_KEY, animate=False)
    assert win.book_view.is_in_note_mode
    assert win.book_view.note_section_key == ALL_NOTES_KEY
    assert tabs.tab_keys == ["story", ALL_NOTES_KEY, "character", "source"]
    assert len(bible.list_cards(book)) == 3

    # Open Character group tab directly INSIDE the physical book spread (no modal!)
    bible.open_section_in_book(win.book_view, book, "character", animate=False)
    assert win.book_view.note_section_key == "character"
    assert "Ada Vance" in win.book_view.left_editor.toPlainText()

    # Edit Ada right inside the book's left page -> persists to flat notes/*.md
    win.book_view.left_editor.setPlainText(
        "# Ada Vance\n@tag: Ada\n@type: Character\n\nCartographer from the north coast."
    )
    assert "Cartographer from the north coast" in ada.path.read_text(encoding="utf-8")

    # Create a second Character card directly on the right book page -> inherits @type: Character
    new_idx = win.book_view.create_note_card()
    assert new_idx == 1
    win.book_view.right_editor.setPlainText(
        "# Tomas\n@tag: Tomas\n@type: Character\n\nHarbor pilot."
    )
    assert len(bible.list_cards(book, "character")) == 2

    # Pressing Escape inside note mode returns smoothly to the Book spread (does NOT close book!)
    win.book_view.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert not win.book_view.is_in_note_mode
    assert win._stack.currentWidget() is win.book_view
    assert "A lantern flickered in the fog." in win.book_view.left_editor.toPlainText()

    # Live nw_tags index knows every card's @tag (and does not pollute with @type values)
    tag_index = win.plugins.state.services["nw_tags"]
    known = tag_index.known_values(book.id)
    assert "Ada" in known
    assert "Tomas" in known
    assert "SaltHarbor" in known
    assert "Character" not in known

    # Quick Jump includes Note cards with their optional @type group (or Notes fallback)
    bible_entries = collect_bible_entries(book, win.plugins)
    entry_labels = [lbl for lbl, _ in bible_entries]
    assert any("Ada Vance" in lbl and "Character" in lbl for lbl in entry_labels)
    assert any(harbor.title in lbl and "Source" in lbl for lbl in entry_labels)
    assert any("Research Idea" in lbl and "Notes" in lbl for lbl in entry_labels)

    # Note cards are NEVER exported into the manuscript
    md_out = export_markdown(book, tmp_path / "stormglass.md")
    compiled = md_out.read_text(encoding="utf-8")
    assert "Cartographer from the north coast" not in compiled
    assert "Foggy stone piers" not in compiled
    assert "A lantern flickered in the fog." in compiled

    # Legacy subfolder cards (notes/<folder>/*.md) still load seamlessly with folder as group
    legacy_dir = bible.store.notes_root(book.id) / "timeline"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    (legacy_dir / "1920.md").write_text(
        "# 1920 Storm\n@tag: Storm1920\n\nArchive.",
        encoding="utf-8",
    )
    legacy_card = bible.find_by_tag(book, "Storm1920")
    assert legacy_card is not None
    assert legacy_card.group == "Timeline"

    # Clicking the '+' rim tab prompts for a section name and creates the tab + first card
    from PyQt6.QtWidgets import QInputDialog

    orig_get_text = QInputDialog.getText
    QInputDialog.getText = staticmethod(lambda *_a, **_kw: ("Plot", True))
    try:
        add_rect = tabs._tab_rects()[-1][3]
        tabs.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                add_rect.center(),
                add_rect.center(),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
    finally:
        QInputDialog.getText = orig_get_text

    assert win.book_view.note_section_key == "plot"
    assert "plot" in tabs.tab_keys
    assert "@type: Plot" in win.book_view.left_editor.toPlainText()

    # Rename 'Plot' -> 'Story Arc' updates cards, tabs, and active spread seamlessly
    assert bible.rename_group_in_book(win.book_view, book, "plot", "Story Arc") == "story-arc"
    assert win.book_view.note_section_key == "story-arc"
    assert "story-arc" in tabs.tab_keys
    assert "plot" not in tabs.tab_keys
    assert "@type: Story Arc" in win.book_view.left_editor.toPlainText()

    # Remove Section (ungroup) removes the tab while keeping its cards in flat Notes
    total_before_ungroup = len(bible.list_cards(book))
    assert bible.ungroup_in_book(win.book_view, book, "story-arc", animate=False) == 1
    assert "story-arc" not in tabs.tab_keys
    assert win.book_view.note_section_key == ALL_NOTES_KEY
    assert len(bible.list_cards(book)) == total_before_ungroup

    # Delete Section & Cards removes both the tab and its cards from disk (including legacy dir)
    assert bible.delete_group_in_book(win.book_view, book, "timeline", animate=False) == 1
    assert "timeline" not in tabs.tab_keys
    assert bible.find_by_tag(book, "Storm1920") is None
    assert not legacy_dir.exists()

    # Unregistering story_bible removes edge tabs & shelf action cleanly
    win.plugins.unregister("story_bible")
    assert "story_bible" not in win.plugins.state.services
    shelf_menu2 = win.shelf_view._canvas.build_context_menu(book)
    shelf_labels2 = [a.text() for a in shelf_menu2.actions() if not a.isSeparator()]
    assert "Notes" not in shelf_labels2


def test_tag_hover_card_resolves_comma_tags_displays_and_opens_card_in_book(
    qtbot,
    tmp_path: Path,
) -> None:
    # 1) Pure column extraction works on single & comma-separated @keyword lines
    line = "@char: Barikat, Daniel"
    assert extract_tag_at_column(line, 9) == ("@char", "Barikat")
    assert extract_tag_at_column(line, 18) == ("@char", "Daniel")
    assert extract_tag_at_column(line, 2) is None
    assert extract_tag_at_column("Regular prose text", 5) is None

    # 2) Live hover card resolves Story Bible card (including @relation) and flips book on Open
    repo = BookRepository(tmp_path)
    book = repo.create_book("Barikat & Daniel", include_front_matter=False)
    repo.save_page(book, 0, "# Chapter 1\n@char: Barikat, Daniel\n\nEvening on the veranda.")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(1120, 720)
    win.show()
    qtbot.waitExposed(win)

    bible = win.plugins.state.services["story_bible"]
    bible.store.create_card(
        book,
        "characters",
        "Barikat",
        content="# Barikat\n@tag: Barikat\n@relation: Daniel | lifelong friend\n\nSharp-eyed.\n",
    )
    bible.store.create_card(
        book,
        "characters",
        "Daniel",
        content="# Daniel\n@tag: Daniel\n\nRestless optimist.\n",
    )

    win.open_book(book)
    tag_index = win.plugins.state.services["nw_tags"]
    resolved = resolve_tag_card(book, "Barikat", tag_index, win.plugins, win.book_view)
    assert resolved is not None
    assert resolved.title == "Barikat"
    assert resolved.badge == "Characters"
    assert "Sharp-eyed." in resolved.body_html
    assert "Relations:" in resolved.body_html
    assert resolved.on_open is not None

    # Hover controller populates TagHoverCard and Open flips directly to Barikat inside the book!
    ctrl = win.book_view.left_editor._tag_hover_controller
    ctrl.card.set_card(resolved)
    assert ctrl.card.current_key == "barikat"
    ctrl.card._handle_open()

    assert win.book_view.is_in_note_mode
    assert win.book_view.note_section_key == ALL_NOTES_KEY
    assert "Sharp-eyed." in win.book_view.left_editor.toPlainText()
