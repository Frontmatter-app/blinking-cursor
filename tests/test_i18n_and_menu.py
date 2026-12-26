"""Tests for centralized UI labels, i18n, cross-platform writing, and application menu bar."""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QTextCharFormat
from PyQt6.QtWidgets import QApplication

from blinking_cursor.core.i18n import (
    available_locales,
    current_language,
    get_i18n,
    set_language,
    tr,
)
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.dialogue_highlight import DialogueHighlightPlugin
from blinking_cursor.features.smart_typography import compute_smart_replacement
from blinking_cursor.features.story_bible.store import StoryBibleStore, default_tag_key, slugify
from blinking_cursor.ui.main_window import MainWindow
from blinking_cursor.ui.theme import SANS_FAMILIES, SERIF_FAMILIES, sans_font, serif_font


@pytest.fixture(autouse=True)
def _restore_english_locale(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolate settings.json and restore English after every test."""
    monkeypatch.setenv("BLINKING_CURSOR_HOME", str(tmp_path / "home"))
    set_language("en", persist=False)
    yield
    set_language("en", persist=False)


def test_all_bundled_locales_have_complete_label_parity() -> None:
    mgr = get_i18n()
    locales = available_locales()
    codes = [loc.code for loc in locales]
    assert codes[0] == "en"
    for expected in ("en", "fr", "es", "de", "pt", "ja", "ar"):
        assert expected in codes

    en_keys = mgr.all_keys()
    assert len(en_keys) >= 120

    for loc in locales:
        set_language(loc.code, persist=False)
        for key in en_keys:
            val = tr(key)
            assert val != key, f"Missing translation for '{key}' in locale '{loc.code}'"
            assert val.strip() != "", f"Empty translation for '{key}' in locale '{loc.code}'"


def test_cross_platform_fonts_have_fallback_chains() -> None:
    sf = serif_font(14)
    sans = sans_font(12)
    assert sf.families() == SERIF_FAMILIES
    assert sans.families() == SANS_FAMILIES
    assert "Georgia" in sf.families()
    assert "DejaVu Serif" in sf.families()
    assert "Segoe UI" in sans.families()
    assert "Noto Sans" in sans.families()


def test_language_persistence_and_rtl_layout(qtbot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)

    set_language("ar", persist=True)
    assert current_language() == "ar"
    assert app.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert tr("menu.book.new") == "كتاب جديد…"

    # Reset in memory and reload from persisted settings.json
    set_language("en", persist=False)
    assert app.layoutDirection() == Qt.LayoutDirection.LeftToRight
    loaded = get_i18n().load_saved_language()
    assert loaded == "ar"
    assert app.layoutDirection() == Qt.LayoutDirection.RightToLeft


def test_multilingual_smart_typography_and_dialogue_highlight() -> None:
    # French guillemets
    set_language("fr", persist=False)
    assert compute_smart_replacement("", '"') == (0, "«\u00a0")
    assert compute_smart_replacement("«\u00a0Bonjour", '"') == (0, "\u00a0»")

    # German quotes
    set_language("de", persist=False)
    assert compute_smart_replacement("", '"') == (0, "„")
    assert compute_smart_replacement("„Hallo", '"') == (0, "“")

    # Japanese corner brackets
    set_language("ja", persist=False)
    assert compute_smart_replacement("", '"') == (0, "「")
    assert compute_smart_replacement("「こんにちは", '"') == (0, "」")

    # Dialogue highlighter recognizes all international quote styles
    plugin = DialogueHighlightPlugin()
    for line in (
        'She said "hello" softly.',
        "Elle dit « bonjour » doucement.",
        "Sie sagte „Hallo“ leise.",
        "彼女は「こんにちは」と言った。",
    ):
        spans: list[tuple[int, int, QTextCharFormat]] = []
        plugin.highlight_block(line, lambda s, c, f, acc=spans: acc.append((s, c, f)))
        assert len(spans) == 1, f"Dialogue not highlighted for: {line}"


def test_unicode_story_bible_names(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("日本語の本")
    store = StoryBibleStore(repo)

    jp = store.create_card(book, "characters", "さくら 田中")
    ar = store.create_card(book, "characters", "ليلى")
    fr = store.create_card(book, "locations", "Élodie Château")

    assert slugify("さくら 田中") == "さくら-田中"
    assert default_tag_key("ليلى") == "ليلى"
    assert jp.path.is_file()
    assert ar.path.is_file()
    assert fr.path.is_file()
    assert store.find_by_tag(book, "ليلى") is not None


def test_main_menu_bar_structure_state_and_live_retranslation(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Menu Test Book")
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    mb = win.menu_bar
    assert win.menuBar() is mb

    # 9 well-structured writing menus
    menu_titles = [a.text().replace("&", "") for a in mb.actions()]
    assert menu_titles == [
        "Book",
        "Page",
        "Edit",
        "View",
        "Insert",
        "Format",
        "Search",
        "Tools",
        "Help",
    ]

    # On shelf: book-only actions are disabled
    assert mb.export_action is not None and not mb.export_action.isEnabled()
    assert mb.stats_action is not None and not mb.stats_action.isEnabled()

    # Open book: book-only actions become enabled
    win.open_book(book)
    assert mb.export_action.isEnabled()
    assert mb.stats_action.isEnabled()
    assert mb.focus_action is not None and mb.focus_action.isEnabled()

    # Trigger View -> Focus Mode via menu
    assert not mb.focus_action.isChecked()
    mb.focus_action.trigger()
    assert mb.focus_action.isChecked()
    assert win.plugins.state.services["focus_mode"].enabled is True

    # Trigger View -> Sound Effects mute toggle
    assert mb.sound_action is not None and mb.sound_action.isChecked()
    mb.sound_action.trigger()
    assert not mb.sound_action.isChecked()
    assert win.plugins.state.services["sound_effects"].muted is True

    # Trigger Page -> Toggle Ribbon Bookmark
    assert mb.jump_ribbon_action is not None and not mb.jump_ribbon_action.isEnabled()
    mb._on_toggle_ribbon()
    assert mb.jump_ribbon_action.isEnabled()

    # Trigger Insert -> Story Tags (@char:) into active editor
    ed = win.active_editor()
    assert ed is not None
    ed.setPlainText("")
    tags_menu = next(
        a.menu() for a in mb.insert_menu.actions() if a.menu() is not None
    )
    char_act = next(a for a in tags_menu.actions() if a.text() == "@char:")
    char_act.trigger()
    assert "@char: " in ed.toPlainText()

    # Live language switch via Tools -> Language -> Français
    lang_menu = next(a.menu() for a in mb.tools_menu.actions() if a.menu() is not None)
    fr_act = next(a for a in lang_menu.actions() if a.text() == "Français")
    fr_act.trigger()

    assert current_language() == "fr"
    fr_titles = [a.text().replace("&", "") for a in mb.actions()]
    assert fr_titles[0] == "Livre"
    assert fr_titles[2] == "Édition"
    assert fr_titles[3] == "Affichage"
    assert fr_titles[7] == "Outils"

    # Shelf right-click context menu also reflects French dynamically (including plugins!)
    shelf_menu = win.shelf_view._canvas.build_context_menu(book)
    shelf_labels = [a.text() for a in shelf_menu.actions() if not a.isSeparator()]
    assert "Ouvrir" in shelf_labels
    assert "Personnaliser le livre…" in shelf_labels
    assert "Exporter…" in shelf_labels
    assert "Statistiques…" in shelf_labels
    assert "Notes" in shelf_labels

    # Closing book disables book-only actions again
    win.close_book()
    assert mb.export_action is not None and not mb.export_action.isEnabled()
