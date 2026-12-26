"""Tests for Light/Dark menu switcher, dark shadows, 12px default font, designer fonts, and prod."""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFontDatabase, QImage, QPainter, QTextCharFormat
from PyQt6.QtWidgets import QApplication, QFontComboBox

from blinking_cursor import __version__
from blinking_cursor.core.design import DEFAULT_WRITING_FONT_SIZE, InteriorDesign
from blinking_cursor.core.i18n import available_locales, get_i18n, set_language, tr
from blinking_cursor.core.platform_app import APP_NAME, build_app_icon, configure_qt_application
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.book_designer.dialog import BookDesignerDialog
from blinking_cursor.features.dialogue_highlight import DialogueHighlightPlugin
from blinking_cursor.features.markdown_syntax import MarkdownSyntaxPlugin
from blinking_cursor.features.nw_tags import StoryTagsPlugin
from blinking_cursor.features.shelf_animation import ShelfPullOverlay
from blinking_cursor.ui.main_window import MainWindow
from blinking_cursor.ui.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    current_palette,
    current_theme,
    get_theme,
    is_dark_theme,
    set_theme,
)


@pytest.fixture(autouse=True)
def _restore_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("BLINKING_CURSOR_HOME", str(tmp_path / "home"))
    set_language("en", persist=False)
    set_theme("light", persist=False)
    yield
    set_theme("light", persist=False)
    set_language("en", persist=False)


def test_theme_persistence_and_palettes() -> None:
    assert current_theme() == "light"
    assert not is_dark_theme()
    assert current_palette() == LIGHT_PALETTE

    set_theme("dark", persist=True)
    assert current_theme() == "dark"
    assert is_dark_theme()
    assert current_palette() == DARK_PALETTE

    set_theme("light", persist=False)
    assert get_theme().load_saved_theme() == "dark"
    assert is_dark_theme()


def test_app_menu_theme_switcher_and_no_lamp(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Midnight Novel")
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    assert not hasattr(win, "lamp_overlay")

    mb = win.menu_bar
    assert mb.light_theme_action is not None and mb.light_theme_action.isChecked()
    assert mb.dark_theme_action is not None and not mb.dark_theme_action.isChecked()
    assert mb.dark_mode_action is not None and not mb.dark_mode_action.isChecked()

    # Switch to Dark via View -> Theme -> Dark
    mb.dark_theme_action.trigger()
    assert is_dark_theme() is True
    assert mb.dark_theme_action.isChecked() is True
    assert mb.dark_mode_action.isChecked() is True
    assert DARK_PALETTE.studio_bg in win.shelf_view.styleSheet()

    # Open book in dark mode -> editor uses warm dark-mode ink and 12px default font size
    win.open_book(book)
    assert DARK_PALETTE.ink in win.book_view.right_editor.styleSheet()
    assert win.book_view.right_editor.font().pixelSize() == 12

    # Toggle back to Light via View -> Dark Mode (F9)
    mb.dark_mode_action.trigger()
    assert is_dark_theme() is False
    assert mb.light_theme_action.isChecked() is True
    assert mb.dark_mode_action.isChecked() is False
    assert LIGHT_PALETTE.studio_bg in win.shelf_view.styleSheet()


def test_default_writing_font_is_12px_and_designer_exposes_system_fonts(
    qtbot, tmp_path: Path
) -> None:
    assert DEFAULT_WRITING_FONT_SIZE == 12
    assert InteriorDesign().font_size == 12

    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Typography Study")
    dlg = BookDesignerDialog(book, repo)
    qtbot.addWidget(dlg)

    assert isinstance(dlg._txt_font, QFontComboBox)
    assert isinstance(dlg._inside_font_cb, QFontComboBox)
    assert isinstance(dlg._inside_hdr_font_cb, QFontComboBox)
    if QFontDatabase.families():
        assert dlg._inside_font_cb.count() > 10
    assert dlg._inside_size_sb.value() == 12
    assert dlg._inside_size_sb.suffix() == " px"


def test_dark_mode_syntax_tag_dialogue_and_open_close_backdrop(qtbot, tmp_path: Path) -> None:
    set_theme("dark", persist=False)

    # 1) Markdown syntax uses bright dark-mode palette
    md = MarkdownSyntaxPlugin()
    h_spans: list[tuple[int, int, QTextCharFormat]] = []
    md.highlight_block("## Chapter One", lambda s, c, f: h_spans.append((s, c, f)))
    assert any(
        f.foreground().color().name().lower() == DARK_PALETTE.syn_heading_2.lower()
        for _, _, f in h_spans
    )

    m_spans: list[tuple[int, int, QTextCharFormat]] = []
    md.highlight_block("**bold** and ==mark==", lambda s, c, f: m_spans.append((s, c, f)))
    assert any(
        f.foreground().color().name().lower() == DARK_PALETTE.syn_bold.lower()
        for _, _, f in m_spans
    )
    assert any(
        f.background().color().name().lower() == DARK_PALETTE.syn_mark_bg.lower()
        for _, _, f in m_spans
    )

    # 2) Story @tags & dialogue use dark-mode palette
    tags = StoryTagsPlugin()
    t_spans: list[tuple[int, int, QTextCharFormat]] = []
    tags.highlight_block("@char: Ada", lambda s, c, f: t_spans.append((s, c, f)))
    assert any(
        f.foreground().color().name().lower() == DARK_PALETTE.tag_keyword.lower()
        for _, _, f in t_spans
    )
    assert any(
        f.foreground().color().name().lower() == DARK_PALETTE.tag_value.lower()
        for _, _, f in t_spans
    )

    dlg = DialogueHighlightPlugin()
    d_spans: list[tuple[int, int, QTextCharFormat]] = []
    dlg.highlight_block('She said "hello".', lambda s, c, f: d_spans.append((s, c, f)))
    assert d_spans[0][2].foreground().color().name().lower() == DARK_PALETTE.dialogue_fg.lower()

    # 3) Book opening/closing overlay paints dark desk_bg instead of light cream/white
    repo = BookRepository(tmp_path / "books")
    book = repo.create_book("Nocturne")
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(900, 620)

    overlay = ShelfPullOverlay(
        parent=win,
        spine_rect=QRectF(80, 120, 44, 220),
        target_rect=QRectF(120, 80, 660, 440),
        book=book,
        reverse=False,
    )
    overlay._progress = 0.5
    img = QImage(overlay.size(), QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    overlay.render(painter)
    painter.end()

    corner = img.pixelColor(4, 4)
    expected = QColor(DARK_PALETTE.desk_bg)
    assert corner.red() == expected.red()
    assert corner.green() == expected.green()
    assert corner.blue() == expected.blue()


def test_production_app_identity_and_no_brand_leaks(qtbot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    configure_qt_application(app, version=__version__)

    assert app.applicationName() == APP_NAME
    assert app.applicationDisplayName() == APP_NAME
    assert app.desktopFileName() == "blinking-cursor"
    assert not build_app_icon().isNull()

    # Verify zero third-party brand strings remain in any bundled locale catalog
    mgr = get_i18n()
    for loc in available_locales():
        set_language(loc.code, persist=False)
        for key in mgr.all_keys():
            assert "novelwriter" not in tr(key).lower(), f"Found stray brand in {loc.code}:{key}"
