"""Distraction-free plain-markdown editor for a single book page with Novel typesetting."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFocusEvent, QFont, QKeyEvent, QTextBlockFormat, QTextCursor
from PyQt6.QtWidgets import QFrame, QMenu, QTextEdit, QWidget

from blinking_cursor.core.design import DEFAULT_WRITING_FONT_SIZE, InteriorDesign
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import CompositeHighlighter, PluginManager
from blinking_cursor.ui.theme import current_palette, is_dark_theme, serif_font


class PageEditor(QTextEdit):
    """Plain-markdown editor representing one physical page in the open book spread."""

    contentEdited = pyqtSignal(int, str)  # (page_index, content)
    cursorMoved = pyqtSignal(int, int)  # (page_index, cursor_pos)
    turnNextRequested = pyqtSignal()
    turnPrevRequested = pyqtSignal()
    overflowChanged = pyqtSignal(bool)  # True when page text exceeds physical page height

    def __init__(self, plugins: PluginManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._plugins = plugins
        self._page_index: int = -1
        self._loading = False
        self._formatting_blocks = False
        self._interior = InteriorDesign()
        self._enhancer_cleanups: list[Callable[[], None]] = []
        self._context_menu_providers: list[Callable[[QMenu], None]] = []

        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAcceptRichText(False)
        default_font = serif_font(DEFAULT_WRITING_FONT_SIZE)
        default_font.setPixelSize(DEFAULT_WRITING_FONT_SIZE)
        self.setTabStopDistance(28.0)
        self.setCursorWidth(2)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        pal = current_palette()
        self.setStyleSheet(
            f"""
            QTextEdit {{
                background: transparent;
                color: {pal.ink};
                font-size: {DEFAULT_WRITING_FONT_SIZE}px;
                selection-background-color: {pal.selection_bg};
                selection-color: {pal.ink};
                border: none;
                padding: 4px 2px;
            }}
            QScrollBar:vertical {{
                width: 4px;
                background: transparent;
            }}
            QScrollBar::handle:vertical {{
                background: {pal.scrollbar_handle};
                border-radius: 2px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            """
        )
        self.setFont(default_font)
        if self.document() is not None:
            self.document().setDefaultFont(default_font)

        self._highlighter = CompositeHighlighter(
            self.document(),
            self._plugins.get_all_highlight_rules(),
        )

        self.textChanged.connect(self._on_text_changed)
        self.cursorPositionChanged.connect(self._on_cursor_moved)

    @property
    def page_index(self) -> int:
        return self._page_index

    def add_context_menu_provider(self, provider: Callable[[QMenu], None]) -> Callable[[], None]:
        """Allow plugins (like nw_formatting) to attach hidden format menu items on right-click."""
        self._context_menu_providers.append(provider)

        def _remove() -> None:
            if provider in self._context_menu_providers:
                self._context_menu_providers.remove(provider)

        return _remove

    def contextMenuEvent(self, event: Any) -> None:  # noqa: N802
        menu = self.createStandardContextMenu()
        if menu is not None and self._context_menu_providers:
            menu.addSeparator()
            for provider in list(self._context_menu_providers):
                with contextlib.suppress(Exception):
                    provider(menu)
        if menu is not None and event is not None:
            menu.exec(event.globalPos())

    def apply_interior_design(self, interior: InteriorDesign) -> None:
        """Apply custom ink, font, Novel paragraph indents, leading, and chapter drop space."""
        self._interior = interior
        editor_font = QFont(interior.font_family)
        editor_font.setPixelSize(interior.font_size)
        pal = current_palette()
        ink_color = pal.ink if is_dark_theme() else interior.text_color
        safe_family = interior.font_family.replace('"', '\\"')
        self.setStyleSheet(
            f"""
            QTextEdit {{
                background: transparent;
                color: {ink_color};
                font-family: "{safe_family}";
                font-size: {interior.font_size}px;
                selection-background-color: {pal.selection_bg};
                selection-color: {ink_color};
                border: none;
                padding: 4px 2px;
            }}
            QScrollBar:vertical {{
                width: 4px;
                background: transparent;
            }}
            QScrollBar::handle:vertical {{
                background: {pal.scrollbar_handle};
                border-radius: 2px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            """
        )
        self.setFont(editor_font)
        if self.document() is not None:
            self.document().setDefaultFont(editor_font)
        self._apply_block_typography()
        self.rehighlight()

    def rehighlight(self) -> None:
        """Re-run syntax highlighting without triggering spurious contentEdited signals."""
        was_loading = self._loading
        self._loading = True
        try:
            self._highlighter.rehighlight()
        finally:
            self._loading = was_loading

    def _apply_block_typography(self) -> None:
        """Apply Novel-style first-line indentation, line height, and chapter opener drop space."""
        if self._formatting_blocks:
            return
        self._formatting_blocks = True
        try:
            doc = self.document()
            if doc is None:
                return
            inter = self._interior
            cursor = QTextCursor(doc)
            cursor.beginEditBlock()
            block = doc.begin()
            prev_was_heading_or_empty = True
            block_num = 0
            while block.isValid():
                txt = block.text()
                stripped = txt.strip()
                fmt = QTextBlockFormat()
                fmt.setLineHeight(
                    inter.line_height * 100.0,
                    int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value),
                )

                is_heading = stripped.startswith("#")
                is_meta = stripped.startswith(("@", "%", "["))
                is_centered = stripped.startswith(">>") and stripped.endswith("<<")
                is_right = stripped.startswith(">>") and not stripped.endswith("<<")
                is_list = stripped.startswith(("- ", "* ")) or (
                    len(stripped) > 2 and stripped[0].isdigit() and stripped[1:3] == ". "
                )

                if is_centered:
                    fmt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                    fmt.setTextIndent(0.0)
                elif is_right:
                    fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
                    fmt.setTextIndent(0.0)
                elif is_heading:
                    if stripped.startswith(("#! ", "##! ", "# ", "## ")):
                        fmt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                        if block_num == 0 and inter.chapter_drop_space:
                            fmt.setTopMargin(34.0)
                        else:
                            fmt.setTopMargin(16.0)
                        fmt.setBottomMargin(12.0)
                    fmt.setTextIndent(0.0)
                elif is_meta or is_list or not stripped:
                    fmt.setTextIndent(0.0)
                elif inter.paragraph_style == "novel":
                    # Real print novel typesetting: indent continuing prose paragraphs, no gap
                    fmt.setTextIndent(0.0 if prev_was_heading_or_empty else 24.0)
                    fmt.setBottomMargin(2.0)
                else:
                    fmt.setTextIndent(0.0)
                    fmt.setBottomMargin(10.0)

                c_blk = QTextCursor(block)
                if c_blk.blockFormat() != fmt:
                    c_blk.setBlockFormat(fmt)

                prev_was_heading_or_empty = is_heading or is_meta or is_centered
                block = block.next()
                block_num += 1
            cursor.endEditBlock()
        finally:
            self._formatting_blocks = False

    def refresh_plugins(self, book: Book | None) -> None:
        self._clear_enhancers()
        was_loading = self._loading
        self._loading = True
        try:
            self._highlighter.set_rules(self._plugins.get_all_highlight_rules())
        finally:
            self._loading = was_loading
        if book is not None:
            self._enhancer_cleanups = self._plugins.apply_editor_enhancers(self, book)

    def load_page(self, page_index: int, content: str, *, cursor_pos: int | None = None) -> None:
        self._loading = True
        self._page_index = page_index
        self.setPlainText(content)
        self._apply_block_typography()
        if cursor_pos is not None:
            c = self.textCursor()
            c.setPosition(max(0, min(cursor_pos, len(content))))
            self.setTextCursor(c)
        self._loading = False
        self._check_overflow()

    def clear_page(self) -> None:
        self._loading = True
        self._page_index = -1
        self.clear()
        self._loading = False

    def _clear_enhancers(self) -> None:
        for fn in self._enhancer_cleanups:
            with contextlib.suppress(Exception):
                fn()
        self._enhancer_cleanups.clear()

    def _check_overflow(self) -> None:
        sb = self.verticalScrollBar()
        self.overflowChanged.emit(sb is not None and sb.maximum() > 0)

    def _on_text_changed(self) -> None:
        if self._loading or self._formatting_blocks or self._page_index < 0:
            return
        self._apply_block_typography()
        self._check_overflow()
        self.contentEdited.emit(self._page_index, self.toPlainText())

    def _on_cursor_moved(self) -> None:
        if self._loading or self._page_index < 0:
            return
        self.cursorMoved.emit(self._page_index, self.textCursor().position())

    def focusInEvent(self, event: QFocusEvent | None) -> None:  # noqa: N802
        super().focusInEvent(event)
        if self._page_index >= 0:
            self.cursorMoved.emit(self._page_index, self.textCursor().position())

    def keyPressEvent(self, event: QKeyEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        mods = event.modifiers()
        if event.key() == Qt.Key.Key_PageDown or (
            event.key() == Qt.Key.Key_Right and mods & Qt.KeyboardModifier.ControlModifier
        ):
            self.turnNextRequested.emit()
            return
        if event.key() == Qt.Key.Key_PageUp or (
            event.key() == Qt.Key.Key_Left and mods & Qt.KeyboardModifier.ControlModifier
        ):
            self.turnPrevRequested.emit()
            return
        super().keyPressEvent(event)

    def set_cursor_at_end(self) -> None:
        c = self.textCursor()
        c.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(c)

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._clear_enhancers()
        super().closeEvent(event)
