"""Tests for back-references, Find & Replace, Smart Typography, Dialogue, Synopsis, and Stats."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QTextCharFormat

from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.book_export.exporters import export_markdown
from blinking_cursor.features.dialogue_highlight import DialogueHighlightPlugin
from blinking_cursor.features.find_replace import find_matches
from blinking_cursor.features.markdown_syntax import MarkdownSyntaxPlugin
from blinking_cursor.features.nw_tags.hovercard import resolve_tag_card
from blinking_cursor.features.quick_jump import collect_jump_entries
from blinking_cursor.features.smart_typography import compute_smart_replacement
from blinking_cursor.features.writing_stats import WritingStatsDialog, compute_book_stats
from blinking_cursor.ui.main_window import MainWindow


def test_back_references_appear_on_hover_card_and_jump_to_page(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Backrefs", include_front_matter=False)
    repo.save_page(book, 0, "# Chapter 1\n@pov: Barikat\n\nFirst scene.")
    repo.add_page(book, "Quiet interlude.")
    repo.add_page(book, "# Chapter 2\n@char: Barikat, Daniel\n\nSecond scene.")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.open_book(book)

    bible = win.plugins.state.services["story_bible"]
    bible.store.create_card(book, "characters", "Barikat")

    tag_index = win.plugins.state.services["nw_tags"]
    resolved = resolve_tag_card(book, "Barikat", tag_index, win.plugins, win.book_view)
    assert resolved is not None
    assert [idx for _, idx in resolved.references] == [0, 2]

    ctrl = win.book_view.left_editor._tag_hover_controller
    ctrl.card.set_card(resolved)
    assert "Appears on:" in ctrl.card._refs_label.text()

    # Clicking back-reference link jumps straight to page 2 (spread 2)
    ctrl.card._handle_ref_link("page:2")
    assert win.book_view.spread_left_index == 2
    assert win.book_view.active_page_index == 2


def test_find_and_replace_across_entire_book_and_unregister(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Searchable", include_front_matter=False)
    repo.save_page(book, 0, "The lantern glowed.")
    repo.add_page(book, "Another page.")
    repo.add_page(book, "She lifted the lantern high.")

    assert len(find_matches(book, "lantern")) == 2

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(1040, 700)
    win.show()
    qtbot.waitExposed(win)
    win.open_book(book)

    fr = win.plugins.state.services["find_replace"]
    bar = fr.open_for_book_view(win.book_view, replace=True, initial_query="lantern")
    assert bar is not None and bar.isVisible()
    assert bar.count_label.text() == "1 / 2"

    # Next match flips across to page 2 while keeping focus in find_input (never deletes text)
    assert bar.find_next() is True
    assert win.book_view.spread_left_index == 2
    assert bar.count_label.text() == "2 / 2"
    assert not win.book_view.left_editor.hasFocus()
    assert not win.book_view.left_editor.textCursor().hasSelection()
    assert len(win.book_view.left_editor.extraSelections()) == 1

    # Replace All updates both pages on disk & in open editors
    bar.replace_input.setText("lamp")
    replaced = bar.replace_all()
    assert replaced == 2
    reloaded = repo.load_book(book.id)
    assert reloaded is not None
    assert "lamp" in reloaded.pages[0].content
    assert "lamp" in reloaded.pages[2].content

    win.plugins.unregister("find_replace")
    assert "find_replace" not in win.plugins.state.services


def test_smart_typography_and_dialogue_highlight_rules() -> None:
    # Smart quotes, apostrophes, en-dash, em-dash, ellipsis
    assert compute_smart_replacement("", '"') == (0, "\u201c")
    assert compute_smart_replacement("He said ", '"') == (0, "\u201c")
    assert compute_smart_replacement("\u201cHello", '"') == (0, "\u201d")
    assert compute_smart_replacement("don", "'") == (0, "\u2019")
    assert compute_smart_replacement(" ", "'") == (0, "\u2018")
    assert compute_smart_replacement("wait-", "-") == (1, "\u2013")
    assert compute_smart_replacement("wait\u2013", "-") == (1, "\u2014")
    assert compute_smart_replacement("well..", ".") == (2, "\u2026")
    # Metadata lines stay raw ASCII
    assert compute_smart_replacement("@tag: ", '"') is None
    assert compute_smart_replacement("%Synopsis: wait-", "-") is None

    # Dialogue highlighting tints straight & curly dialogue, skips metadata/headings
    dh = DialogueHighlightPlugin()
    hits: list[tuple[int, int]] = []
    dh.highlight_block(
        'She said \u201cHello there,\u201d and then "goodbye."',
        lambda start, length, _fmt: hits.append((start, length)),
    )
    assert len(hits) == 2

    skipped: list[tuple[int, int]] = []
    dh.highlight_block('# "Quoted Heading"', lambda s, n, _f: skipped.append((s, n)))
    dh.highlight_block('@char: "Ada"', lambda s, n, _f: skipped.append((s, n)))
    assert skipped == []


def test_synopsis_highlighting_quick_jump_and_export_exclusion(tmp_path: Path) -> None:
    # Markdown syntax highlights %Synopsis: separately from regular comments
    md = MarkdownSyntaxPlugin()
    spans: list[tuple[int, int, QTextCharFormat]] = []
    md.highlight_block(
        "%Synopsis: Barikat finds the unsent letter.",
        lambda s, n, f: spans.append((s, n, f)),
    )
    assert len(spans) == 2
    assert spans[0][1] == len("%Synopsis:")

    repo = BookRepository(tmp_path)
    book = repo.create_book("Synopsis Book", include_front_matter=False)
    repo.save_page(
        book,
        0,
        "# Chapter 1\n%Synopsis: Barikat opens the tin box.\n\nEvening rain fell softly.",
    )

    from blinking_cursor.core.events import EventBus
    from blinking_cursor.core.plugins import PluginManager

    plugins = PluginManager(repo, EventBus())
    entries = collect_jump_entries(book, plugins)
    assert any("Barikat opens the tin box." in lbl for lbl, _ in entries)

    # %Synopsis: is never exported
    out_md = export_markdown(book, tmp_path / "out.md").read_text(encoding="utf-8")
    assert "Barikat opens the tin box" not in out_md
    assert "Evening rain fell softly." in out_md


def test_writing_stats_calculation_dialog_and_shelf_context_menu(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Stats Novel", size="trade")
    body_start = next(pg.index for pg in book.pages if pg.kind == "body")
    repo.save_page(
        book,
        body_start,
        "# Chapter 1\n@pov: Barikat\n@char: Barikat, Daniel\n@location: VerandaHouse\n\n"
        "%Synopsis: Opening scene.\n"
        "One two three four five.",
    )
    repo.add_page(
        book,
        "# Chapter 2\n@pov: Daniel\n@location: VerandaHouse\n\nSix seven eight.",
    )

    stats = compute_book_stats(book, session_delta=12)
    assert stats.chapter_count == 2
    assert stats.body_page_count == 2
    assert stats.body_words == 12  # "Chapter 1" (2) + 5 + "Chapter 2" (2) + 3
    assert stats.reading_minutes == 1
    assert dict(stats.pov_counts) == {"Barikat": 1, "Daniel": 1}
    assert dict(stats.location_counts) == {"VerandaHouse": 2}

    dlg = WritingStatsDialog(book, stats)
    qtbot.addWidget(dlg)
    assert dlg.stats.body_words == 12

    # Shelf right-click context menu exposes "Writing Stats…" and cleanly removes on unregister
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    menu = win.shelf_view._canvas.build_context_menu(book)
    labels = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert "Writing Stats…" in labels

    win.plugins.unregister("writing_stats")
    menu2 = win.shelf_view._canvas.build_context_menu(book)
    labels2 = [a.text() for a in menu2.actions() if not a.isSeparator()]
    assert "Writing Stats…" not in labels2
