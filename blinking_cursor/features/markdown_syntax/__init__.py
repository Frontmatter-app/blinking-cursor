"""Pluggable plain markdown syntax highlighter."""

from __future__ import annotations

import re
from collections.abc import Callable

from PyQt6.QtGui import QColor, QFont, QTextCharFormat

from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.ui.theme import ThemePalette, current_palette

# Plain markdown & inline shortcode regex patterns
RX_HEADING = re.compile(r"^(#{1,4}!?)\s+(.*)$")
RX_SYNOPSIS = re.compile(r"^(%(?:synopsis|short)\s*:)(.*)$", re.IGNORECASE)
RX_COMMENT = re.compile(r"^(%.*)$")
RX_ITALIC = re.compile(r"(?<![\w\\])(_)(?![\s_])(.+?)(?<![\s\\])(\1)(?!\w)")
RX_BOLD = re.compile(r"(?<![\w\\])(\*{2})(?![\s\*])(.+?)(?<![\s\\])(\1)(?!\w)")
RX_STRIKE = re.compile(r"(?<![\w\\])(~{2})(?![\s~])(.+?)(?<![\s\\])(\1)(?!\w)")
RX_HIGHLIGHT = re.compile(r"(?<![\w\\])(={2})(?![\s=])(.+?)(?<![\s\\])(\1)(?!\w)")
RX_LINK = re.compile(r"(?<!\\)(\[)([^\[\]]+)(?<!\\)(\]\()([^\s()]+)(?<!\\)(\))")
RX_SHORTCODE = re.compile(
    r"(?i)(?<!\\)(\[(?:b|/b|i|/i|s|/s|u|/u|m|/m|sup|/sup|sub|/sub|br|vspace:\d+|field:[^\]]+)\])"
)
RX_ALIGN = re.compile(r"(^>>\s*|\s*<<$)")


def _fmt(
    color: str | None = None,
    *,
    bold: bool = False,
    italic: bool = False,
    strike: bool = False,
    underline: bool = False,
    bg: str | None = None,
    size_prop: int | None = None,
) -> QTextCharFormat:
    f = QTextCharFormat()
    if color:
        f.setForeground(QColor(color))
    if bg:
        f.setBackground(QColor(bg))
    if bold:
        f.setFontWeight(QFont.Weight.Bold)
    if italic:
        f.setFontItalic(True)
    if strike:
        f.setFontStrikeOut(True)
    if underline:
        f.setFontUnderline(True)
    if size_prop is not None:
        f.setProperty(QTextCharFormat.Property.FontSizeAdjustment, size_prop)
    return f


class MarkdownSyntaxPlugin:
    """Provides plain markdown syntax highlighting."""

    name = "markdown_syntax"

    def __init__(self) -> None:
        self._format_cache: dict[str, dict[str, QTextCharFormat]] = {}

    def _formats(self) -> dict[str, QTextCharFormat]:
        pal: ThemePalette = current_palette()
        cached = self._format_cache.get(pal.mode)
        if cached is not None:
            return cached
        built: dict[str, QTextCharFormat] = {
            "h1": _fmt(pal.syn_heading_1, bold=True, size_prop=4),
            "h2": _fmt(pal.syn_heading_2, bold=True, size_prop=3),
            "h3": _fmt(pal.syn_heading_3, bold=True, size_prop=2),
            "h4": _fmt(pal.syn_heading_4, bold=True, size_prop=1),
            "marker": _fmt(pal.syn_marker),
            "synopsis_key": _fmt(pal.syn_synopsis_key, bold=True),
            "synopsis_text": _fmt(pal.syn_synopsis_text, italic=True),
            "comment": _fmt(pal.syn_comment, italic=True),
            "bold": _fmt(pal.syn_bold, bold=True),
            "italic": _fmt(pal.syn_italic, italic=True),
            "strike": _fmt(pal.syn_strike, strike=True),
            "mark": _fmt(pal.syn_mark_fg, bg=pal.syn_mark_bg),
            "link": _fmt(pal.syn_link, underline=True),
            "shortcode": _fmt(pal.syn_shortcode),
        }
        self._format_cache[pal.mode] = built
        return built

    def highlight_block(
        self,
        text: str,
        set_format: Callable[[int, int, QTextCharFormat], None],
    ) -> None:
        if not text:
            return
        fmts = self._formats()

        # Synopsis (%Synopsis: ... / %Short: ...) & regular comments (% ...)
        if text.startswith("%"):
            sm = RX_SYNOPSIS.match(text)
            if sm:
                set_format(0, sm.end(1), fmts["synopsis_key"])
                set_format(sm.end(1), len(text) - sm.end(1), fmts["synopsis_text"])
            else:
                set_format(0, len(text), fmts["comment"])
            return

        # Headings (# .. ####)
        m = RX_HEADING.match(text)
        if m:
            marker = m.group(1)
            level = min(4, marker.count("#"))
            h_fmt = fmts[f"h{level}"]
            marker_end = m.end(1)
            set_format(0, marker_end, fmts["marker"])
            set_format(marker_end, len(text) - marker_end, h_fmt)
            return

        # Inline formatting
        for match in RX_BOLD.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["marker"])
            set_format(match.start(2), len(match.group(2)), fmts["bold"])
            set_format(match.start(3), len(match.group(3)), fmts["marker"])

        for match in RX_ITALIC.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["marker"])
            set_format(match.start(2), len(match.group(2)), fmts["italic"])
            set_format(match.start(3), len(match.group(3)), fmts["marker"])

        for match in RX_STRIKE.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["marker"])
            set_format(match.start(2), len(match.group(2)), fmts["strike"])
            set_format(match.start(3), len(match.group(3)), fmts["marker"])

        for match in RX_HIGHLIGHT.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["marker"])
            set_format(match.start(2), len(match.group(2)), fmts["mark"])
            set_format(match.start(3), len(match.group(3)), fmts["marker"])

        for match in RX_LINK.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["marker"])
            set_format(match.start(2), len(match.group(2)), fmts["link"])
            set_format(match.start(3), match.end(5) - match.start(3), fmts["marker"])

        for match in RX_SHORTCODE.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["shortcode"])

        for match in RX_ALIGN.finditer(text):
            set_format(match.start(1), len(match.group(1)), fmts["marker"])

    def register(self, manager: PluginManager) -> None:
        manager.add_highlight_rules(self.name, [self.highlight_block])

    def unregister(self, manager: PluginManager) -> None:
        manager.state.highlight_rules.pop(self.name, None)


def create_plugin() -> MarkdownSyntaxPlugin:
    return MarkdownSyntaxPlugin()
