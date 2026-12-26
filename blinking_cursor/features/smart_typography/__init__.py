"""Pluggable Smart Typography auto-replace (curly quotes, dashes, ellipsis)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QKeyEvent, QTextCursor

from blinking_cursor.core.i18n import current_locale
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import get_setting, set_setting

OPENING_PRECEDERS = frozenset(" \t([{\u2014\u2013\u201c\u2018\u00ab\u201e\u300c\u300e")


def compute_smart_replacement(
    prefix: str,
    typed_char: str,
    *,
    quote_double: tuple[str, str] | None = None,
    quote_single: tuple[str, str] | None = None,
) -> tuple[int, str] | None:
    """Return (delete_before_count, replacement_text) for locale-aware smart typography."""
    if not typed_char or len(typed_char) != 1:
        return None
    stripped = prefix.lstrip()
    if stripped.startswith(("@", "%")):
        return None

    loc = current_locale()
    dbl_open, dbl_close = quote_double if quote_double is not None else loc.quote_double
    sng_open, sng_close = quote_single if quote_single is not None else loc.quote_single

    if typed_char == '"':
        is_open = (not prefix) or (prefix[-1] in OPENING_PRECEDERS)
        return (0, dbl_open if is_open else dbl_close)

    if typed_char == "'":
        is_open = (not prefix) or (prefix[-1] in OPENING_PRECEDERS)
        return (0, sng_open if is_open else sng_close)

    if typed_char == "-":
        if prefix.endswith("\u2013"):
            return (1, "\u2014")  # -- + - => em-dash (—)
        if prefix.endswith("-"):
            return (1, "\u2013")  # - + - => en-dash (–)
        return None

    if typed_char == "." and prefix.endswith(".."):
        return (2, "\u2026")  # .. + . => ellipsis (…)

    return None


class _SmartTypographyFilter(QObject):
    def __init__(self, editor: Any, plugin: SmartTypographyPlugin) -> None:
        super().__init__(editor)
        self._editor = editor
        self._plugin = plugin
        editor.installEventFilter(self)

    def detach(self) -> None:
        with contextlib.suppress(RuntimeError):
            self._editor.removeEventFilter(self)

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if (
            not self._plugin.enabled
            or obj is not self._editor
            or event is None
            or event.type() != QEvent.Type.KeyPress
            or not isinstance(event, QKeyEvent)
        ):
            return super().eventFilter(obj, event)

        if event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.MetaModifier
            | Qt.KeyboardModifier.AltModifier
        ):
            return super().eventFilter(obj, event)

        typed = event.text()
        if typed not in ('"', "'", "-", "."):
            return super().eventFilter(obj, event)

        cursor = self._editor.textCursor()
        if cursor.hasSelection():
            return super().eventFilter(obj, event)

        prefix = cursor.block().text()[: cursor.positionInBlock()]
        result = compute_smart_replacement(prefix, typed)
        if result is None:
            return super().eventFilter(obj, event)

        delete_n, replacement = result
        cursor.beginEditBlock()
        if delete_n > 0:
            cursor.movePosition(
                QTextCursor.MoveOperation.Left,
                QTextCursor.MoveMode.KeepAnchor,
                delete_n,
            )
            cursor.removeSelectedText()
        cursor.insertText(replacement)
        cursor.endEditBlock()
        self._editor.setTextCursor(cursor)
        return True


class SmartTypographyPlugin:
    """Replaces straight quotes, double/triple hyphens, and triple dots as you write."""

    name = "smart_typography"

    def __init__(self) -> None:
        self.enabled: bool = True

    def load_saved_preferences(self) -> None:
        saved = get_setting("smart_typography")
        if isinstance(saved, bool):
            self.enabled = saved

    def set_enabled(self, enabled: bool, *, persist: bool = True) -> bool:
        self.enabled = bool(enabled)
        if persist:
            set_setting("smart_typography", self.enabled)
        return self.enabled

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        flt = _SmartTypographyFilter(editor, self)
        return flt.detach

    def register(self, manager: PluginManager) -> None:
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)


def create_plugin() -> SmartTypographyPlugin:
    return SmartTypographyPlugin()
