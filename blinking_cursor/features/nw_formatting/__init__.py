"""Pluggable manuscript formatting engine: markdown, hidden shortcodes, and shortcuts."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut, QTextCursor
from PyQt6.QtWidgets import QMenu, QPlainTextEdit

from blinking_cursor.core.i18n import current_locale, format_shortcut, tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager

RX_BLOCK_PREFIX = re.compile(r"^(#{1,4}!?\s+|%[~:]?\s*|>>\s*|>\s*|-\s+|\d+\.\s+)")
RX_BLOCK_SUFFIX = re.compile(r"(\s*<<|\s*<)$")


def wrap_selection(editor: QPlainTextEdit, left: str, right: str) -> None:
    """Wrap selection (or current word) with delimiters, toggling if already wrapped."""
    cursor = editor.textCursor()
    if not cursor.hasSelection():
        cursor.select(QTextCursor.SelectionType.WordUnderCursor)
    text = cursor.selectedText()
    if text.startswith(left) and text.endswith(right) and len(text) >= len(left) + len(right):
        replacement = text[len(left) : len(text) - len(right) if right else len(text)]
    else:
        replacement = f"{left}{text}{right}"
    cursor.insertText(replacement)
    if not text:
        cursor.movePosition(
            QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(right)
        )
    editor.setTextCursor(cursor)


def set_block_prefix(editor: QPlainTextEdit, prefix: str, *, suffix: str = "") -> None:
    """Apply or toggle a block-level prefix/suffix on the current line."""
    cursor = editor.textCursor()
    cursor.beginEditBlock()
    cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    line = cursor.selectedText()

    # Check if already exact format -> toggle off
    stripped = line.strip()
    already = (prefix and line.startswith(prefix) and (not suffix or line.endswith(suffix))) or (
        not prefix and suffix and line.endswith(suffix)
    )

    clean = RX_BLOCK_SUFFIX.sub("", RX_BLOCK_PREFIX.sub("", line))
    if suffix or prefix in (">> ", "> "):
        clean = clean.strip()

    if already:
        new_line = clean
    elif not prefix and not suffix:
        new_line = RX_BLOCK_SUFFIX.sub("", RX_BLOCK_PREFIX.sub("", line))
    else:
        body = clean if (suffix or stripped) else ""
        new_line = f"{prefix}{body}{suffix}"

    cursor.insertText(new_line)
    cursor.endEditBlock()
    editor.setTextCursor(cursor)


def insert_text(editor: QPlainTextEdit, snippet: str) -> None:
    cursor = editor.textCursor()
    cursor.insertText(snippet)
    editor.setTextCursor(cursor)


def replace_straight_quotes(editor: QPlainTextEdit, *, double: bool = True) -> None:
    """Replace straight quotes with typographic curly quotes."""
    cursor = editor.textCursor()
    full_doc = not cursor.hasSelection()
    if full_doc:
        cursor.select(QTextCursor.SelectionType.Document)
    text = cursor.selectedText()
    loc = current_locale()
    dbl_open, dbl_close = loc.quote_double
    sng_open, sng_close = loc.quote_single
    if double:
        out = []
        opened = False
        for ch in text:
            if ch == '"':
                out.append(dbl_open if not opened else dbl_close)
                opened = not opened
            else:
                out.append(ch)
        result = "".join(out)
    else:
        # Opening single quote after whitespace/start, closing apostrophe elsewhere
        result = re.sub(r"(^|[\s(\[—–])'", rf"\1{sng_open}", text).replace("'", sng_close)
    cursor.insertText(result)
    editor.setTextCursor(cursor)


# Complete catalog of manuscript formatting commands + shortcuts
# Tuple: (action_id, group, label, shortcut, handler(editor))
NW_FORMAT_ACTIONS: tuple[tuple[str, str, str, str, Callable[[QPlainTextEdit], None]], ...] = (
    # Inline Markdown
    ("md_bold", "Inline", "Bold", "Ctrl+B", lambda e: wrap_selection(e, "**", "**")),
    ("md_italic", "Inline", "Italic", "Ctrl+I", lambda e: wrap_selection(e, "_", "_")),
    ("md_strike", "Inline", "Strikethrough", "Ctrl+D", lambda e: wrap_selection(e, "~~", "~~")),
    ("md_mark", "Inline", "Highlight", "Ctrl+M", lambda e: wrap_selection(e, "==", "==")),
    ("md_link", "Inline", "Link", "Ctrl+Shift+L", lambda e: wrap_selection(e, "[", "](https://)")),
    (
        "d_quote",
        "Inline",
        "Wrap Double Quotes",
        'Ctrl+"',
        lambda e: wrap_selection(e, *current_locale().quote_double),
    ),
    (
        "s_quote",
        "Inline",
        "Wrap Single Quotes",
        "Ctrl+'",
        lambda e: wrap_selection(e, *current_locale().quote_single),
    ),
    # Hidden "More Formats..." Shortcodes (all on shortcuts!)
    (
        "sc_bold",
        "More Formats",
        "Bold [b]",
        "Ctrl+Alt+B",
        lambda e: wrap_selection(e, "[b]", "[/b]"),
    ),
    (
        "sc_italic",
        "More Formats",
        "Italic [i]",
        "Ctrl+Alt+I",
        lambda e: wrap_selection(e, "[i]", "[/i]"),
    ),
    (
        "sc_strike",
        "More Formats",
        "Strikethrough [s]",
        "Ctrl+Alt+D",
        lambda e: wrap_selection(e, "[s]", "[/s]"),
    ),
    (
        "sc_uline",
        "More Formats",
        "Underline [u]",
        "Ctrl+U",
        lambda e: wrap_selection(e, "[u]", "[/u]"),
    ),
    (
        "sc_mark",
        "More Formats",
        "Highlight [m]",
        "Ctrl+Alt+M",
        lambda e: wrap_selection(e, "[m]", "[/m]"),
    ),
    (
        "sc_sup",
        "More Formats",
        "Superscript [sup]",
        "Ctrl+Shift+.",
        lambda e: wrap_selection(e, "[sup]", "[/sup]"),
    ),
    (
        "sc_sub",
        "More Formats",
        "Subscript [sub]",
        "Ctrl+Shift+,",
        lambda e: wrap_selection(e, "[sub]", "[/sub]"),
    ),
    (
        "sc_br",
        "More Formats",
        "Hard Line Break [br]",
        "Shift+Return",
        lambda e: insert_text(e, "[br]\n"),
    ),
    # Headings
    ("h1", "Headings", "Heading 1 (Partition)", "Ctrl+1", lambda e: set_block_prefix(e, "# ")),
    ("h2", "Headings", "Heading 2 (Chapter)", "Ctrl+2", lambda e: set_block_prefix(e, "## ")),
    ("h3", "Headings", "Heading 3 (Scene)", "Ctrl+3", lambda e: set_block_prefix(e, "### ")),
    ("h4", "Headings", "Heading 4 (Section)", "Ctrl+4", lambda e: set_block_prefix(e, "#### ")),
    ("h_title", "Headings", "Novel Title (#!)", "Ctrl+Alt+1", lambda e: set_block_prefix(e, "#! ")),
    (
        "h_unnum",
        "Headings",
        "Unnumbered Chapter (##!)",
        "Ctrl+Alt+2",
        lambda e: set_block_prefix(e, "##! "),
    ),
    (
        "h_altsc",
        "Headings",
        "Alternative Scene (###!)",
        "Ctrl+Alt+3",
        lambda e: set_block_prefix(e, "###! "),
    ),
    # Alignment & Indents
    (
        "align_l",
        "Paragraph",
        "Align Left (<<)",
        "Ctrl+5",
        lambda e: set_block_prefix(e, "", suffix=" <<"),
    ),
    (
        "align_c",
        "Paragraph",
        "Align Centre (>> <<)",
        "Ctrl+6",
        lambda e: set_block_prefix(e, ">> ", suffix=" <<"),
    ),
    ("align_r", "Paragraph", "Align Right (>>)", "Ctrl+7", lambda e: set_block_prefix(e, ">> ")),
    ("indent_l", "Paragraph", "Indent Left (>)", "Ctrl+8", lambda e: set_block_prefix(e, "> ")),
    (
        "indent_r",
        "Paragraph",
        "Indent Right (<)",
        "Ctrl+9",
        lambda e: set_block_prefix(e, "", suffix=" <"),
    ),
    ("list_u", "Paragraph", "Bullet List", "Ctrl+Alt+U", lambda e: set_block_prefix(e, "- ")),
    ("list_o", "Paragraph", "Numbered List", "Ctrl+Alt+O", lambda e: set_block_prefix(e, "1. ")),
    ("comment", "Paragraph", "Toggle Comment (%)", "Ctrl+/", lambda e: set_block_prefix(e, "% ")),
    (
        "ignore",
        "Paragraph",
        "Toggle Ignore (%~)",
        "Ctrl+Shift+I",
        lambda e: set_block_prefix(e, "%~ "),
    ),
    (
        "clear_blk",
        "Paragraph",
        "Remove Block Format",
        "Ctrl+Shift+/",
        lambda e: set_block_prefix(e, ""),
    ),
    # Typography & Symbols
    ("ins_en", "Insert", "En-Dash (–)", "Ctrl+Alt+-", lambda e: insert_text(e, "–")),
    ("ins_em", "Insert", "Em-Dash (—)", "Ctrl+Alt+_", lambda e: insert_text(e, "—")),
    ("ins_ell", "Insert", "Ellipsis (…)", "Ctrl+Alt+.", lambda e: insert_text(e, "…")),
    (
        "ins_brk",
        "Insert",
        "Scene Break (* * *)",
        "Ctrl+Alt+*",
        lambda e: insert_text(e, "\n>> * * * <<\n"),
    ),
    (
        "repl_dbl",
        "Insert",
        "Replace Straight Double Quotes",
        "",
        lambda e: replace_straight_quotes(e, double=True),
    ),
    (
        "repl_sng",
        "Insert",
        "Replace Straight Single Quotes",
        "",
        lambda e: replace_straight_quotes(e, double=False),
    ),
)

ACTION_MAP: dict[str, Callable[[QPlainTextEdit], None]] = {
    action_id: fn for action_id, _, _, _, fn in NW_FORMAT_ACTIONS
}


GROUP_LABEL_KEYS: dict[str, str] = {
    "More Formats": "format.group.more",
    "Headings": "format.group.headings",
    "Paragraph": "format.group.paragraph",
    "Insert": "format.group.insert",
}


def format_action_label(action_id: str, fallback: str = "") -> str:
    """Return the centralized localized label for a manuscript format action."""
    key = f"format.{action_id}"
    resolved = tr(key)
    return resolved if resolved != key else (fallback or action_id)


def build_format_menu(editor: QPlainTextEdit, parent_menu: QMenu) -> QMenu:
    """Attach the complete Format menu (including More Formats…) to parent_menu."""
    fmt_menu = parent_menu.addMenu(tr("format.menu"))
    assert fmt_menu is not None
    submenus: dict[str, QMenu] = {}

    for aid, group, fallback_label, shortcut, handler in NW_FORMAT_ACTIONS:
        label = format_action_label(aid, fallback_label)
        if group == "Inline":
            target = fmt_menu
        else:
            if group not in submenus:
                group_title = tr(GROUP_LABEL_KEYS.get(group, group))
                submenus[group] = fmt_menu.addMenu(group_title)  # type: ignore[assignment]
            target = submenus[group]
        native_sc = format_shortcut(shortcut) if shortcut else ""
        act = target.addAction(f"{label}\t{native_sc}" if native_sc else label)
        if act is not None:
            act.triggered.connect(lambda _c=False, fn=handler: fn(editor))
    return fmt_menu


def show_hidden_format_menu(editor: QPlainTextEdit) -> None:
    """Pop up the hidden Format menu right at the blinking cursor (Ctrl+Shift+P)."""
    menu = QMenu(editor)
    build_format_menu(editor, menu)
    pos = editor.mapToGlobal(editor.cursorRect().bottomLeft())
    menu.exec(pos)


def attach_nw_formatting(editor: Any, _book: Book) -> Callable[[], None]:
    """Bind all manuscript formatting shortcuts and the hidden Format menu to a PageEditor."""
    shortcuts: list[QShortcut] = []
    for _aid, _group, _label, seq, handler in NW_FORMAT_ACTIONS:
        if not seq:
            continue
        sc = QShortcut(QKeySequence(seq), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda fn=handler: fn(editor))
        shortcuts.append(sc)

    # Hidden Format menu shortcut (Ctrl+Shift+P)
    menu_sc = QShortcut(QKeySequence("Ctrl+Shift+P"), editor)
    menu_sc.setContext(Qt.ShortcutContext.WidgetShortcut)
    menu_sc.activated.connect(lambda: show_hidden_format_menu(editor))
    shortcuts.append(menu_sc)

    remove_ctx: Callable[[], None] | None = None
    if hasattr(editor, "add_context_menu_provider"):
        remove_ctx = editor.add_context_menu_provider(lambda m: build_format_menu(editor, m))

    def _cleanup() -> None:
        for sc in shortcuts:
            sc.setEnabled(False)
            sc.deleteLater()
        shortcuts.clear()
        if remove_ctx is not None:
            remove_ctx()

    return _cleanup


class ManuscriptFormattingPlugin:
    """Provides all manuscript formatting shortcuts and the hidden Format menu."""

    name = "nw_formatting"

    def register(self, manager: PluginManager) -> None:
        manager.add_editor_enhancer(self.name, attach_nw_formatting)
        manager.state.services[self.name] = ACTION_MAP

    def unregister(self, manager: PluginManager) -> None:
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)


def create_plugin() -> ManuscriptFormattingPlugin:
    return ManuscriptFormattingPlugin()
