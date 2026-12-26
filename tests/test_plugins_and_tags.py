"""Tests for pluggable features: story tags, markdown syntax, and removability."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QTextDocument

from blinking_cursor.core.events import EventBus
from blinking_cursor.core.plugins import CompositeHighlighter, PluginManager
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.markdown_syntax import MarkdownSyntaxPlugin
from blinking_cursor.features.nw_tags import NW_KEYWORDS, StoryTagsPlugin, parse_tag_line


def test_parse_all_story_keywords() -> None:
    for kw in NW_KEYWORDS:
        occs = parse_tag_line(f"{kw}: Hero", page_index=0, line_number=1)
        assert len(occs) == 1
        assert occs[0].keyword == kw
        assert occs[0].value == "Hero"


def test_parse_tag_display_name_and_comma_references() -> None:
    tag_def = parse_tag_line("@tag: Jane | Jane Doe")
    assert len(tag_def) == 1
    assert tag_def[0].value == "Jane"
    assert tag_def[0].display_name == "Jane Doe"

    refs = parse_tag_line("@char: Jane, John, Mara")
    assert [r.value for r in refs] == ["Jane", "John", "Mara"]

    # Unknown @keywords are ignored
    assert parse_tag_line("@unknown: Something") == []


def test_nw_tags_plugin_indexes_live_and_unregisters_cleanly(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    events = EventBus()
    plugins = PluginManager(repo, events)
    tag_plugin = StoryTagsPlugin()
    plugins.register(tag_plugin)

    book = repo.create_book("Story")
    repo.save_page(book, 0, "@tag: Alice | Alice Vance\n@location: Harbor")
    events.emit("book.opened", book=book)

    assert "alice" in tag_plugin.index.defined_tags(book.id)
    assert tag_plugin.index.known_values(book.id) == ["Alice", "Harbor"]

    # Live update on page save
    events.emit("page.saved", book=book, page_index=1, content="@char: Alice, Bob")
    assert tag_plugin.index.known_values(book.id) == ["Alice", "Bob", "Harbor"]

    # Unregister removes rules, enhancers, services, and event listeners
    plugins.unregister("nw_tags")
    assert not plugins.has_plugin("nw_tags")
    assert "nw_tags" not in plugins.state.services
    assert "nw_tags" not in plugins.state.highlight_rules
    assert "nw_tags" not in plugins.state.editor_enhancers


def test_markdown_and_tag_highlighters_run_on_qtextdocument(qtbot) -> None:
    doc = QTextDocument("# Title\n@pov: Alice\n**bold** _italic_ ~~gone~~ ==mark==\n% note")
    md = MarkdownSyntaxPlugin()
    tags = StoryTagsPlugin()
    hl = CompositeHighlighter(doc, [md.highlight_block, tags.highlight_block])
    hl.rehighlight()

    # Verify formats were applied to heading and @pov lines
    heading_formats = doc.findBlockByNumber(0).layout().formats()
    tag_formats = doc.findBlockByNumber(1).layout().formats()
    inline_formats = doc.findBlockByNumber(2).layout().formats()
    assert len(heading_formats) >= 2
    assert len(tag_formats) >= 2
    assert len(inline_formats) >= 4


def test_plugin_manager_can_disable_any_or_all_features(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    events = EventBus()
    plugins = PluginManager(repo, events)

    loaded = plugins.load_default_features()
    assert set(loaded) == {
        "markdown_syntax",
        "nw_tags",
        "nw_formatting",
        "smart_typography",
        "dialogue_highlight",
        "find_replace",
        "page_flip",
        "shelf_animation",
        "session_memory",
        "ribbon_bookmark",
        "book_designer",
        "focus_mode",
        "quick_jump",
        "story_bible",
        "writing_stats",
        "auto_toc",
        "sound_effects",
        "book_export",
        "book_import",
        "corkboard",
        "spellcheck",
        "snapshots",
        "story_matrix",
    }

    # Remove every plugin one by one without raising
    for name in list(loaded):
        plugins.unregister(name)
    assert plugins.loaded_plugins == ()
    assert plugins.state.page_flip_animator is None
    assert plugins.state.shelf_animator is None
    assert plugins.state.session_memory is None
    assert plugins.state.ribbon_bookmark is None
    assert plugins.get_all_highlight_rules() == []
