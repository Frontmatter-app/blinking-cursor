"""Pluggable Focus Mode (F8) & Typewriter Scrolling: dims prose and keeps active line centered."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import QLabel, QPlainTextEdit, QTextEdit

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import get_setting, set_setting
from blinking_cursor.ui.theme import current_palette, sans_font


def count_book_words(book: Book) -> int:
    return sum(len(pg.content.split()) for pg in book.pages)


class FocusModePlugin:
    """Toggle distraction-free paragraph focus (F8), typewriter scrolling, and desk word count."""

    name = "focus_mode"

    def __init__(self) -> None:
        self.enabled: bool = False
        self.typewriter_enabled: bool = False
        self._editors: list[QPlainTextEdit] = []
        self._badge: QLabel | None = None
        self._current_book: Book | None = None
        self._shortcuts: list[QShortcut] = []

    def load_saved_preferences(self) -> None:
        saved_focus = get_setting("focus_mode")
        if isinstance(saved_focus, bool):
            self.enabled = saved_focus
        saved_tw = get_setting("typewriter_mode")
        if isinstance(saved_tw, bool):
            self.typewriter_enabled = saved_tw

    def toggle(self, *, persist: bool = True) -> bool:
        self.enabled = not self.enabled
        if persist:
            set_setting("focus_mode", self.enabled)
        for ed in list(self._editors):
            self._apply_dimming(ed)
        self._update_badge()
        return self.enabled

    def toggle_typewriter(self, *, persist: bool = True) -> bool:
        self.typewriter_enabled = not self.typewriter_enabled
        if persist:
            set_setting("typewriter_mode", self.typewriter_enabled)
        for ed in list(self._editors):
            if self.typewriter_enabled:
                self._center_cursor(ed)
        return self.typewriter_enabled

    @staticmethod
    def _center_cursor(editor: Any) -> None:
        with contextlib.suppress(RuntimeError):
            sb = editor.verticalScrollBar()
            vp = editor.viewport()
            if sb is None or vp is None or sb.maximum() <= 0:
                return
            rect = editor.cursorRect()
            target_y = vp.height() // 2
            delta = rect.center().y() - target_y
            sb.setValue(max(0, min(sb.maximum(), sb.value() + delta)))

    def _apply_dimming(self, editor: QPlainTextEdit) -> None:
        if not self.enabled:
            editor.setExtraSelections([])
            return
        doc = editor.document()
        if doc is None:
            return
        active_blk = editor.textCursor().blockNumber()
        dim_fmt = QTextCharFormat()
        r, g, b, a = current_palette().focus_dim_rgba
        dim_fmt.setForeground(QColor(r, g, b, a))
        selections: list[QTextEdit.ExtraSelection] = []
        blk = doc.begin()
        while blk.isValid():
            if blk.blockNumber() != active_blk:
                sel = QTextEdit.ExtraSelection()
                cur = QTextCursor(blk)
                cur.movePosition(
                    QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
                )
                sel.cursor = cur  # type: ignore[assignment]
                sel.format = dim_fmt  # type: ignore[assignment]
                selections.append(sel)
            blk = blk.next()
        editor.setExtraSelections(selections)

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        self._current_book = book
        if editor not in self._editors:
            self._editors.append(editor)

        def _on_cursor() -> None:
            if self.enabled:
                self._apply_dimming(editor)
            if self.typewriter_enabled:
                self._center_cursor(editor)

        editor.cursorPositionChanged.connect(_on_cursor)
        sc = QShortcut(QKeySequence("F8"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.toggle)
        self._shortcuts.append(sc)

        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        if book_view is not None and self._badge is None:
            self._badge = QLabel("", book_view)
            self._badge.setFont(sans_font(10))
            self._badge.setStyleSheet(
                f"color: {current_palette().ink_muted}; background: transparent;"
            )
            self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._badge.hide()

        self._apply_dimming(editor)
        self._update_badge()

        def _cleanup() -> None:
            if editor in self._editors:
                self._editors.remove(editor)
            with contextlib.suppress(TypeError):
                editor.cursorPositionChanged.disconnect(_on_cursor)
            if sc in self._shortcuts:
                self._shortcuts.remove(sc)
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def _update_badge(self) -> None:
        if self._badge is None:
            return
        if not self.enabled or self._current_book is None:
            self._badge.hide()
            return
        parent = self._badge.parentWidget()
        if parent is not None:
            words = count_book_words(self._current_book)
            goals = self._current_book.metadata.get("goals")
            goal_suffix = ""
            if isinstance(goals, dict):
                book_goal = int(goals.get("book_words", 0) or 0)
                if book_goal > 0:
                    pct = min(999, round(words * 100 / book_goal))
                    goal_suffix = f"  ·  {pct}%"
            self._badge.setStyleSheet(
                f"color: {current_palette().ink_muted}; background: transparent;"
            )
            self._badge.setText(tr("focus.word_count", count=f"{words:,}") + goal_suffix)
            self._badge.setGeometry(0, parent.height() - 26, parent.width(), 20)
            self._badge.show()
            self._badge.raise_()

    def _on_page_saved(self, book: Book, **_: Any) -> None:
        self._current_book = book
        self._update_badge()

    def _on_theme_changed(self, **_: Any) -> None:
        for ed in list(self._editors):
            with contextlib.suppress(RuntimeError):
                self._apply_dimming(ed)
        self._update_badge()

    def register(self, manager: PluginManager) -> None:
        manager.add_editor_enhancer(self.name, self._attach_editor)
        manager.subscribe_for(self.name, "page.saved", self._on_page_saved)
        manager.subscribe_for(self.name, "app.theme_changed", self._on_theme_changed)
        manager.state.services[self.name] = self

    def unregister(self, manager: PluginManager) -> None:
        self.enabled = False
        self.typewriter_enabled = False
        for ed in list(self._editors):
            ed.setExtraSelections([])
        self._editors.clear()
        if self._badge is not None:
            self._badge.hide()
            self._badge = None
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)


def create_plugin() -> FocusModePlugin:
    return FocusModePlugin()
