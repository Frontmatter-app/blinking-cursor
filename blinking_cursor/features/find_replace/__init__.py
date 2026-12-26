"""Pluggable book-wide Find & Replace bar (Ctrl+F / Ctrl+H) with regex, whole-word, notes & undo."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.i18n import get_i18n, tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.theme import current_palette, get_theme, sans_font


def _compile_search_pattern(
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    use_regex: bool = False,
) -> re.Pattern[str] | None:
    if not query:
        return None
    flags = 0 if case_sensitive else re.IGNORECASE
    expr = query if use_regex else re.escape(query)
    if whole_word:
        expr = rf"\b(?:{expr})\b"
    try:
        return re.compile(expr, flags)
    except re.error:
        return None


def find_matches(
    book: Book,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    use_regex: bool = False,
) -> list[tuple[int, int, int]]:
    """Return list of (page_index, start, length) for all matches across writable book pages."""
    pattern = _compile_search_pattern(
        query,
        case_sensitive=case_sensitive,
        whole_word=whole_word,
        use_regex=use_regex,
    )
    if pattern is None:
        return []
    matches: list[tuple[int, int, int]] = []
    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        for m in pattern.finditer(pg.content):
            if m.end() > m.start():
                matches.append((pg.index, m.start(), m.end() - m.start()))
    return matches


def find_note_matches(
    book: Book,
    manager: PluginManager,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    use_regex: bool = False,
) -> list[tuple[Any, int, int]]:
    """Return list of (BibleCard, start, length) across Story Bible cards."""
    bible = manager.state.services.get("story_bible")
    if bible is None or not hasattr(bible, "list_cards"):
        return []
    pattern = _compile_search_pattern(
        query,
        case_sensitive=case_sensitive,
        whole_word=whole_word,
        use_regex=use_regex,
    )
    if pattern is None:
        return []
    out: list[tuple[Any, int, int]] = []
    for card in bible.list_cards(book):
        for m in pattern.finditer(card.content):
            if m.end() > m.start():
                out.append((card, m.start(), m.end() - m.start()))
    return out


def replace_all_in_book(
    book: Book,
    repository: BookRepository,
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    use_regex: bool = False,
) -> tuple[int, list[int]]:
    """Replace all occurrences across the entire book. Returns (count, modified_page_indices)."""
    pattern = _compile_search_pattern(
        query,
        case_sensitive=case_sensitive,
        whole_word=whole_word,
        use_regex=use_regex,
    )
    if pattern is None:
        return 0, []
    total = 0
    changed_pages: list[int] = []
    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        if use_regex:
            try:
                new_text, count = pattern.subn(replacement, pg.content)
            except re.error:
                new_text, count = pattern.subn(lambda _: replacement, pg.content)
        else:
            new_text, count = pattern.subn(lambda _: replacement, pg.content)
        if count > 0:
            repository.save_page(book, pg.index, new_text)
            total += count
            changed_pages.append(pg.index)
    return total, changed_pages


class _ResizeWatcher(QObject):
    def __init__(self, target: QObject, on_resize: Callable[[], None]) -> None:
        super().__init__(target)
        self._on_resize = on_resize

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if event is not None and event.type() == QEvent.Type.Resize:
            self._on_resize()
        return super().eventFilter(obj, event)


class FindReplaceBar(QFrame):
    """Quiet floating Find & Replace bar anchored at the top-center of BookView."""

    def __init__(
        self,
        book_view: Any,
        manager: PluginManager,
    ) -> None:
        super().__init__(book_view)
        self._book_view = book_view
        self._manager = manager
        # Match tuple: (kind: "page"|"note", target: page_idx|BibleCard, start, length)
        self._matches: list[tuple[str, Any, int, int]] = []
        self._match_idx: int = -1
        self._case_sensitive = False
        self._whole_word = False
        self._use_regex = False
        self._include_notes = False
        self._last_replace_backup: dict[int, str] | None = None

        self.setObjectName("FindReplaceBar")
        self._apply_theme_styles()

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(5)

        self.find_input = QLineEdit(self)
        self.find_input.setPlaceholderText(tr("find.placeholder"))
        self.find_input.setFont(sans_font(12))
        self.find_input.setMinimumWidth(180)
        self.find_input.textChanged.connect(self._on_query_changed)
        self.find_input.returnPressed.connect(self.find_next)
        row1.addWidget(self.find_input, 1)

        self.count_label = QLabel("", self)
        self.count_label.setFont(sans_font(11))
        self.count_label.setStyleSheet(
            f"color: {current_palette().ink_muted}; background: transparent;"
        )
        self.count_label.setMinimumWidth(44)
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row1.addWidget(self.count_label)

        self.case_btn = QPushButton("Aa", self)
        self.case_btn.setToolTip(tr("find.match_case_tooltip"))
        self.case_btn.setFont(sans_font(10, bold=True))
        self.case_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.case_btn.clicked.connect(self._toggle_case)
        row1.addWidget(self.case_btn)

        self.word_btn = QPushButton("W", self)
        self.word_btn.setToolTip(tr("find.whole_word_tooltip"))
        self.word_btn.setFont(sans_font(10, bold=True))
        self.word_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.word_btn.clicked.connect(self._toggle_whole_word)
        row1.addWidget(self.word_btn)

        self.regex_btn = QPushButton(".*", self)
        self.regex_btn.setToolTip(tr("find.regex_tooltip"))
        self.regex_btn.setFont(sans_font(10, bold=True))
        self.regex_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.regex_btn.clicked.connect(self._toggle_regex)
        row1.addWidget(self.regex_btn)

        self.notes_btn = QPushButton("N", self)
        self.notes_btn.setToolTip(tr("find.include_notes_tooltip"))
        self.notes_btn.setFont(sans_font(10, bold=True))
        self.notes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notes_btn.clicked.connect(self._toggle_notes)
        row1.addWidget(self.notes_btn)

        self.prev_btn = QPushButton("‹", self)
        self.prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_btn.clicked.connect(self.find_prev)
        row1.addWidget(self.prev_btn)

        self.next_btn = QPushButton("›", self)
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self.find_next)
        row1.addWidget(self.next_btn)

        self.close_btn = QPushButton("×", self)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.dismiss)
        row1.addWidget(self.close_btn)
        root.addLayout(row1)

        self._replace_row_widget = QWidget(self)
        row2 = QHBoxLayout(self._replace_row_widget)
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)

        self.replace_input = QLineEdit(self)
        self.replace_input.setPlaceholderText(tr("find.replace_placeholder"))
        self.replace_input.setFont(sans_font(12))
        self.replace_input.returnPressed.connect(self.replace_current)
        row2.addWidget(self.replace_input, 1)

        self.replace_btn = QPushButton(tr("find.replace"), self)
        self.replace_btn.setFont(sans_font(11))
        self.replace_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.replace_btn.clicked.connect(self.replace_current)
        row2.addWidget(self.replace_btn)

        self.replace_all_btn = QPushButton(tr("find.replace_all"), self)
        self.replace_all_btn.setFont(sans_font(11))
        self.replace_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.replace_all_btn.clicked.connect(self.replace_all)
        row2.addWidget(self.replace_all_btn)

        self.undo_replace_btn = QPushButton(tr("menu.edit.undo"), self)
        self.undo_replace_btn.setFont(sans_font(11))
        self.undo_replace_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_replace_btn.clicked.connect(self.undo_last_replace_all)
        self.undo_replace_btn.hide()
        row2.addWidget(self.undo_replace_btn)

        self._replace_row_widget.hide()
        root.addWidget(self._replace_row_widget)
        self._unsub_i18n = get_i18n().subscribe(lambda _lang: self.retranslate_ui())
        self._unsub_theme = get_theme().subscribe(lambda _mode: self._on_theme_changed())
        self.hide()

    def _apply_theme_styles(self) -> None:
        pal = current_palette()
        self.setStyleSheet(
            f"""
            QFrame#FindReplaceBar {{
                background: {pal.studio_bg};
                border: 1px solid {pal.border_subtle};
                border-radius: 8px;
                color: {pal.ink};
            }}
            QLineEdit {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 5px;
                padding: 4px 8px;
            }}
            QPushButton {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 5px;
                padding: 4px 7px;
            }}
            QPushButton:hover {{
                background: {pal.surface_elevated};
            }}
            QPushButton[active="true"] {{
                background: {pal.ink};
                color: {pal.paper_bg};
                border-color: {pal.ink};
            }}
            """
        )

    def _on_theme_changed(self) -> None:
        self._apply_theme_styles()
        self.count_label.setStyleSheet(
            f"color: {current_palette().ink_muted}; background: transparent;"
        )
        if self.isVisible() and self._matches:
            self._apply_highlights()

    def retranslate_ui(self) -> None:
        self.find_input.setPlaceholderText(tr("find.placeholder"))
        self.case_btn.setToolTip(tr("find.match_case_tooltip"))
        self.word_btn.setToolTip(tr("find.whole_word_tooltip"))
        self.regex_btn.setToolTip(tr("find.regex_tooltip"))
        self.notes_btn.setToolTip(tr("find.include_notes_tooltip"))
        self.replace_input.setPlaceholderText(tr("find.replace_placeholder"))
        self.replace_btn.setText(tr("find.replace"))
        self.replace_all_btn.setText(tr("find.replace_all"))
        self.undo_replace_btn.setText(tr("menu.edit.undo"))

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._unsub_i18n()
        self._unsub_theme()
        super().closeEvent(event)

    def open_bar(self, *, replace: bool = False, initial_query: str = "") -> None:
        self._replace_row_widget.setVisible(replace)
        if initial_query:
            self.find_input.setText(initial_query)
        self.reposition()
        self.show()
        self.raise_()
        self.find_input.setFocus()
        self.find_input.selectAll()
        self._recompute_matches(jump=False)

    def dismiss(self) -> None:
        self._clear_highlights()
        self.hide()
        if self._book_view is not None:
            self._book_view.setFocus()

    def reposition(self) -> None:
        self.adjustSize()
        pw = self._book_view.width()
        w = min(520, max(360, pw - 40))
        self.setFixedWidth(w)
        self.adjustSize()
        x = max(12, (pw - self.width()) // 2)
        self.move(x, 14)
        if self.isVisible():
            self.raise_()

    def keyPressEvent(self, event: QKeyEvent | None) -> None:  # noqa: N802
        if event is not None and event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
            return
        super().keyPressEvent(event)

    def _set_btn_active(self, btn: QPushButton, active: bool) -> None:
        btn.setProperty("active", "true" if active else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _toggle_case(self) -> None:
        self._case_sensitive = not self._case_sensitive
        self._set_btn_active(self.case_btn, self._case_sensitive)
        self._recompute_matches(jump=True)

    def _toggle_whole_word(self) -> None:
        self._whole_word = not self._whole_word
        self._set_btn_active(self.word_btn, self._whole_word)
        self._recompute_matches(jump=True)

    def _toggle_regex(self) -> None:
        self._use_regex = not self._use_regex
        self._set_btn_active(self.regex_btn, self._use_regex)
        self._recompute_matches(jump=True)

    def _toggle_notes(self) -> None:
        self._include_notes = not self._include_notes
        self._set_btn_active(self.notes_btn, self._include_notes)
        self._recompute_matches(jump=True)

    def _on_query_changed(self, _text: str) -> None:
        self._recompute_matches(jump=True)

    def _recompute_matches(self, *, jump: bool) -> None:
        book = getattr(self._book_view, "book", None)
        query = self.find_input.text()
        if book is None or not query:
            self._matches = []
            self._match_idx = -1
            self.count_label.setText("")
            self._clear_highlights()
            return

        page_hits = find_matches(
            book,
            query,
            case_sensitive=self._case_sensitive,
            whole_word=self._whole_word,
            use_regex=self._use_regex,
        )
        combined: list[tuple[str, Any, int, int]] = [
            ("page", p_idx, start, length) for p_idx, start, length in page_hits
        ]
        if self._include_notes:
            note_hits = find_note_matches(
                book,
                self._manager,
                query,
                case_sensitive=self._case_sensitive,
                whole_word=self._whole_word,
                use_regex=self._use_regex,
            )
            combined.extend(("note", card, start, length) for card, start, length in note_hits)

        self._matches = combined
        if not self._matches:
            self._match_idx = -1
            self.count_label.setText("0 / 0")
            self._clear_highlights()
            return
        if self._match_idx < 0 or self._match_idx >= len(self._matches):
            self._match_idx = 0
        self.count_label.setText(f"{self._match_idx + 1} / {len(self._matches)}")
        if jump:
            self._select_current_match()
        else:
            self._apply_highlights()

    def find_next(self) -> bool:
        if not self._matches:
            self._recompute_matches(jump=False)
        if not self._matches:
            return False
        self._match_idx = (self._match_idx + 1) % len(self._matches)
        self.count_label.setText(f"{self._match_idx + 1} / {len(self._matches)}")
        self._select_current_match()
        return True

    def find_prev(self) -> bool:
        if not self._matches:
            self._recompute_matches(jump=False)
        if not self._matches:
            return False
        self._match_idx = (self._match_idx - 1) % len(self._matches)
        self.count_label.setText(f"{self._match_idx + 1} / {len(self._matches)}")
        self._select_current_match()
        return True

    def _clear_highlights(self) -> None:
        for ed in (self._book_view.left_editor, self._book_view.right_editor):
            with contextlib.suppress(RuntimeError):
                ed.setExtraSelections([])

    def _apply_highlights(self) -> None:
        pal = current_palette()
        active_fmt = QTextCharFormat()
        active_fmt.setBackground(QColor(pal.find_active_bg))
        active_fmt.setForeground(QColor(pal.find_active_fg))

        other_fmt = QTextCharFormat()
        other_fmt.setBackground(QColor(pal.find_other_bg))
        other_fmt.setForeground(QColor(pal.find_other_fg))

        in_notes = getattr(self._book_view, "is_in_note_mode", False)
        for ed in (self._book_view.left_editor, self._book_view.right_editor):
            p_idx = ed.page_index
            if p_idx < 0 or in_notes:
                ed.setExtraSelections([])
                continue
            sels: list[QTextEdit.ExtraSelection] = []
            for idx, (kind, target, start, length) in enumerate(self._matches):
                if kind != "page" or target != p_idx:
                    continue
                sel = QTextEdit.ExtraSelection()
                c = ed.textCursor()
                c.setPosition(start)
                c.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
                sel.cursor = c
                sel.format = active_fmt if idx == self._match_idx else other_fmt
                sels.append(sel)
            ed.setExtraSelections(sels)

    def _select_current_match(self) -> None:
        if not (0 <= self._match_idx < len(self._matches)):
            return
        keep_focus_in = self.replace_input if self.replace_input.hasFocus() else self.find_input
        kind, target, start, length = self._matches[self._match_idx]

        if kind == "note":
            book = getattr(self._book_view, "book", None)
            bible = self._manager.state.services.get("story_bible")
            if book is not None and bible is not None:
                bible.open_for_book_view(self._book_view, book, card=target, animate=False)
            self.raise_()
            keep_focus_in.setFocus(Qt.FocusReason.OtherFocusReason)
            return

        page_idx = int(target)
        if getattr(self._book_view, "is_in_note_mode", False):
            self._book_view.exit_note_mode(animate=False)
        if (
            self._book_view.left_editor.page_index != page_idx
            and self._book_view.right_editor.page_index != page_idx
        ):
            self._book_view.go_to_page(page_idx, focus_editor=False)

        self._apply_highlights()

        ed = (
            self._book_view.left_editor
            if self._book_view.left_editor.page_index == page_idx
            else self._book_view.right_editor
        )
        if ed.page_index == page_idx:
            c = ed.textCursor()
            c.setPosition(start)
            ed.setTextCursor(c)
            ed.ensureCursorVisible()

        self.raise_()
        keep_focus_in.setFocus(Qt.FocusReason.OtherFocusReason)

    def replace_current(self) -> bool:
        book = getattr(self._book_view, "book", None)
        if book is None or not (0 <= self._match_idx < len(self._matches)):
            return False
        kind, target, start, length = self._matches[self._match_idx]
        if kind != "page":
            return False
        page_idx = int(target)
        replacement = self.replace_input.text()
        content = book.pages[page_idx].content
        updated = content[:start] + replacement + content[start + length :]
        self._manager.repository.save_page(book, page_idx, updated)
        self._manager.events.emit("page.saved", book=book, page_index=page_idx, content=updated)
        self._refresh_visible_page(page_idx, updated)
        self._recompute_matches(jump=True)
        return True

    def replace_all(self) -> int:
        book = getattr(self._book_view, "book", None)
        query = self.find_input.text()
        if book is None or not query:
            return 0

        # Capture pre-replace backup for single-step Undo + optional snapshot
        pre_backup = {pg.index: pg.content for pg in book.pages if pg.kind != "endpaper"}
        snaps = self._manager.state.services.get("snapshots")
        if snaps is not None and hasattr(snaps, "create_snapshot"):
            snaps.create_snapshot(book, label=tr("snapshots.before_replace_all"))

        count, changed = replace_all_in_book(
            book,
            self._manager.repository,
            query,
            self.replace_input.text(),
            case_sensitive=self._case_sensitive,
            whole_word=self._whole_word,
            use_regex=self._use_regex,
        )
        if count > 0:
            self._last_replace_backup = {
                idx: pre_backup[idx] for idx in changed if idx in pre_backup
            }
            self.undo_replace_btn.show()
        for p_idx in changed:
            self._manager.events.emit(
                "page.saved",
                book=book,
                page_index=p_idx,
                content=book.pages[p_idx].content,
            )
            self._refresh_visible_page(p_idx, book.pages[p_idx].content)
        self._recompute_matches(jump=False)
        return count

    def undo_last_replace_all(self) -> int:
        """Undo the most recent book-wide Replace All in one step."""
        book = getattr(self._book_view, "book", None)
        if book is None or not self._last_replace_backup:
            return 0
        restored = 0
        for p_idx, old_content in self._last_replace_backup.items():
            if 0 <= p_idx < book.page_count:
                self._manager.repository.save_page(book, p_idx, old_content)
                self._manager.events.emit(
                    "page.saved",
                    book=book,
                    page_index=p_idx,
                    content=old_content,
                )
                self._refresh_visible_page(p_idx, old_content)
                restored += 1
        self._last_replace_backup = None
        self.undo_replace_btn.hide()
        self._recompute_matches(jump=False)
        return restored

    def _refresh_visible_page(self, page_idx: int, content: str) -> None:
        if self._book_view.left_editor.page_index == page_idx:
            self._book_view.left_editor.load_page(page_idx, content)
        elif self._book_view.right_editor.page_index == page_idx:
            self._book_view.right_editor.load_page(page_idx, content)


class FindReplacePlugin:
    """Adds book-wide Find (Ctrl+F) and Replace (Ctrl+H) over the open book spread."""

    name = "find_replace"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None
        self._bars: dict[int, FindReplaceBar] = {}
        self._watchers: dict[int, _ResizeWatcher] = {}

    def open_for_book_view(
        self,
        book_view: Any,
        *,
        replace: bool = False,
        initial_query: str = "",
    ) -> FindReplaceBar | None:
        bar = self._ensure_bar(book_view)
        if bar is None:
            return None
        bar.open_bar(replace=replace, initial_query=initial_query)
        return bar

    def _ensure_bar(self, book_view: Any) -> FindReplaceBar | None:
        if book_view is None or self._manager is None:
            return None
        key = id(book_view)
        bar = self._bars.get(key)
        if bar is None:
            bar = FindReplaceBar(book_view, self._manager)
            watcher = _ResizeWatcher(book_view, bar.reposition)
            book_view.installEventFilter(watcher)
            self._bars[key] = bar
            self._watchers[key] = watcher
        return bar

    def _on_book_closed(self, **_: Any) -> None:
        for bar in list(self._bars.values()):
            bar.hide()

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        self._ensure_bar(book_view)

        def _selected() -> str:
            sel = editor.textCursor().selectedText()
            return sel if sel and "\u2029" not in sel else ""

        sc_f = QShortcut(QKeySequence("Ctrl+F"), editor)
        sc_f.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc_f.activated.connect(
            lambda: self.open_for_book_view(book_view, replace=False, initial_query=_selected())
        )

        sc_h = QShortcut(QKeySequence("Ctrl+H"), editor)
        sc_h.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc_h.activated.connect(
            lambda: self.open_for_book_view(book_view, replace=True, initial_query=_selected())
        )

        def _cleanup() -> None:
            for sc in (sc_f, sc_h):
                sc.setEnabled(False)
                sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)
        manager.subscribe_for(self.name, "book.closed", self._on_book_closed)

    def unregister(self, manager: PluginManager) -> None:
        for key, bar in list(self._bars.items()):
            watcher = self._watchers.pop(key, None)
            if watcher is not None:
                with contextlib.suppress(RuntimeError):
                    parent = watcher.parent()
                    if parent is not None:
                        parent.removeEventFilter(watcher)
                    watcher.deleteLater()
            with contextlib.suppress(RuntimeError):
                bar.hide()
                bar.deleteLater()
        self._bars.clear()
        self._watchers.clear()
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> FindReplacePlugin:
    return FindReplacePlugin()
