"""Inline @keyword and tag-value popup completer for page editors."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from PyQt6.QtCore import QEvent, QObject, QStringListModel, Qt
from PyQt6.QtGui import QKeyEvent, QTextCursor
from PyQt6.QtWidgets import QCompleter, QPlainTextEdit

from blinking_cursor.core.models import Book
from blinking_cursor.features.nw_tags.parser import NW_KEYWORDS, NW_VALID_KEYS, TagIndex


class TagCompleterController(QObject):
    """Attaches a lightweight QCompleter for story @keywords and tag values."""

    def __init__(self, editor: QPlainTextEdit, book: Book, index: TagIndex) -> None:
        super().__init__(editor)
        self._editor = editor
        self._book = book
        self._index = index
        self._model = QStringListModel(list(NW_KEYWORDS), self)

        self._completer = QCompleter(self._model, self)
        self._completer.setWidget(editor)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.activated.connect(self._insert_completion)

        editor.installEventFilter(self)
        editor.textChanged.connect(self._on_text_changed)

    def detach(self) -> None:
        self._editor.removeEventFilter(self)
        with contextlib.suppress(TypeError):
            self._editor.textChanged.disconnect(self._on_text_changed)
        if popup := self._completer.popup():
            popup.hide()

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if obj is self._editor and isinstance(event, QKeyEvent):
            popup = self._completer.popup()
            if popup and popup.isVisible() and event.type() == QEvent.Type.KeyPress:
                if event.key() in (
                    Qt.Key.Key_Enter,
                    Qt.Key.Key_Return,
                    Qt.Key.Key_Tab,
                ):
                    idx = popup.currentIndex()
                    if idx.isValid():
                        self._insert_completion(idx.data())
                        popup.hide()
                        return True
                elif event.key() == Qt.Key.Key_Escape:
                    popup.hide()
                    return True
        return super().eventFilter(obj, event)

    def _on_text_changed(self) -> None:
        cursor = self._editor.textCursor()
        block_text = cursor.block().text()
        col = cursor.positionInBlock()
        prefix_line = block_text[:col]

        # Mode 1: Typing @keyword at start of line
        stripped = prefix_line.lstrip()
        if stripped.startswith("@") and ":" not in stripped and " " not in stripped:
            self._model.setStringList([f"{k}: " for k in NW_KEYWORDS])
            self._show_popup(stripped)
            return

        # Mode 2: Typing tag value after "@keyword: " (show suggestions immediately after ": ")
        if ":" in stripped and stripped.startswith("@"):
            kw, rest = stripped.split(":", 1)
            if kw.lower() in NW_VALID_KEYS and kw.lower() != "@tag":
                token = rest.rsplit(",", 1)[-1].lstrip()
                candidates = self._index.known_values(self._book.id)
                if candidates and (token or rest.endswith((" ", ","))):
                    self._model.setStringList(candidates)
                    self._show_popup(token)
                    return

        if popup := self._completer.popup():
            popup.hide()

    def _show_popup(self, prefix: str) -> None:
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount() == 0:
            if popup := self._completer.popup():
                popup.hide()
            return
        rect = self._editor.cursorRect()
        rect.setWidth(200)
        self._completer.complete(rect)

    def _insert_completion(self, completion: str) -> None:
        cursor = self._editor.textCursor()
        prefix_len = len(self._completer.completionPrefix())
        cursor.movePosition(
            QTextCursor.MoveOperation.Left,
            QTextCursor.MoveMode.KeepAnchor,
            prefix_len,
        )
        cursor.insertText(completion)
        self._editor.setTextCursor(cursor)


def attach_tag_completer(
    editor: QPlainTextEdit,
    book: Book,
    index: TagIndex,
) -> Callable[[], None]:
    controller = TagCompleterController(editor, book, index)
    return controller.detach
