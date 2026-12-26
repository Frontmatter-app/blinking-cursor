"""Pluggable Dialogue Highlighting for spoken quotes in prose."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QKeySequence, QShortcut, QTextCharFormat
from PyQt6.QtWidgets import QMenu

from blinking_cursor.core.i18n import format_shortcut, tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import get_setting, set_setting
from blinking_cursor.ui.theme import current_palette

# Matches English (“…” / "…"), French/Spanish/Arabic («…»), German („…“), and CJK (「…」 / 『…』)
RX_DIALOGUE = re.compile(
    r'(\u201c[^\u201d\n]*\u201d|"[^"\n]*"|\u00ab[^\u00bb\n]*\u00bb'
    r'|\u201e[^\u201c\n]*\u201c|\u300c[^\u300d\n]*\u300d|\u300e[^\u300f\n]*\u300f)'
)


class DialogueHighlightPlugin:
    """Subtly tints spoken dialogue so pacing and dialogue balance are readable at a glance."""

    name = "dialogue_highlight"

    def __init__(self) -> None:
        self.enabled: bool = True
        self._editors: set[Any] = set()
        self._format_cache: dict[str, QTextCharFormat] = {}

    def _format(self) -> QTextCharFormat:
        pal = current_palette()
        cached = self._format_cache.get(pal.mode)
        if cached is not None:
            return cached
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(pal.dialogue_fg))
        self._format_cache[pal.mode] = fmt
        return fmt

    def highlight_block(
        self,
        text: str,
        set_format: Callable[[int, int, QTextCharFormat], None],
    ) -> None:
        if not self.enabled:
            return
        stripped = text.lstrip()
        if not stripped or stripped.startswith(("#", "@", "%")):
            return
        fmt = self._format()
        for m in RX_DIALOGUE.finditer(text):
            set_format(m.start(), m.end() - m.start(), fmt)

    def load_saved_preferences(self) -> None:
        saved = get_setting("dialogue_highlight")
        if isinstance(saved, bool):
            self.enabled = saved

    def toggle(self, *, persist: bool = True) -> bool:
        self.enabled = not self.enabled
        if persist:
            set_setting("dialogue_highlight", self.enabled)
        for ed in list(self._editors):
            try:
                if hasattr(ed, "rehighlight"):
                    ed.rehighlight()
                elif hasattr(ed, "_highlighter"):
                    ed._highlighter.rehighlight()
            except RuntimeError:
                self._editors.discard(ed)
        return self.enabled

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        self._editors.add(editor)

        sc = QShortcut(QKeySequence("Ctrl+Shift+D"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.toggle)

        def _add_menu(menu: QMenu) -> None:
            sc_txt = format_shortcut("Ctrl+Shift+D")
            act = menu.addAction(f"{tr('dialogue.toggle')}\t{sc_txt}")
            act.setCheckable(True)
            act.setChecked(self.enabled)
            act.triggered.connect(self.toggle)

        remove_menu = (
            editor.add_context_menu_provider(_add_menu)
            if hasattr(editor, "add_context_menu_provider")
            else None
        )

        def _cleanup() -> None:
            self._editors.discard(editor)
            sc.setEnabled(False)
            sc.deleteLater()
            if remove_menu is not None:
                remove_menu()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        manager.state.services[self.name] = self
        manager.add_highlight_rules(self.name, [self.highlight_block])
        manager.add_editor_enhancer(self.name, self._attach_editor)

    def unregister(self, manager: PluginManager) -> None:
        self._editors.clear()
        manager.state.highlight_rules.pop(self.name, None)
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)


def create_plugin() -> DialogueHighlightPlugin:
    return DialogueHighlightPlugin()
