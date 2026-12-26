"""Pluggable in-book Notes & Index cards: flat plain-markdown cards with optional @type groups."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QEvent, QObject, QPoint, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QInputDialog, QMenu, QMessageBox

from blinking_cursor.core.i18n import format_shortcut, tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.story_bible.store import (
    ALL_NOTES_KEY,
    BibleCard,
    StoryBibleStore,
    format_group_label,
    normalize_group_key,
)
from blinking_cursor.features.story_bible.tabs import (
    CATEGORY_ACCENTS,
    BookIndexTabs,
    group_accent_color,
)
from blinking_cursor.ui.book_view import NoteSpreadSession, ReferenceCardSession

__all__ = [
    "ALL_NOTES_KEY",
    "BibleCard",
    "BookIndexTabs",
    "CATEGORY_ACCENTS",
    "StoryBiblePlugin",
    "StoryBibleStore",
    "create_plugin",
    "group_accent_color",
]


class _ResizeWatcher(QObject):
    """Keeps the cardstock BookIndexTabs aligned to the hardcover rim when BookView resizes."""

    def __init__(self, target: QObject, on_resize: Callable[[], None]) -> None:
        super().__init__(target)
        self._on_resize = on_resize

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if event is not None and event.type() == QEvent.Type.Resize:
            self._on_resize()
        return super().eventFilter(obj, event)


class StoryBiblePlugin:
    """Hosts non-exportable Note cards right inside the open book with dynamic cardstock tabs."""

    name = "story_bible"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None
        self._store: StoryBibleStore | None = None
        self._tabs: dict[int, BookIndexTabs] = {}
        self._watchers: dict[int, _ResizeWatcher] = {}
        self._last_section: str = ALL_NOTES_KEY

    @property
    def store(self) -> StoryBibleStore:
        assert self._store is not None
        return self._store

    def list_cards(self, book: Book, group: str | None = None) -> list[BibleCard]:
        if self._store is None:
            return []
        return self._store.list_cards(book, group)

    def list_groups(self, book: Book) -> list[tuple[str, str]]:
        if self._store is None:
            return []
        return self._store.list_groups(book)

    def find_by_tag(self, book: Book, tag_key: str) -> BibleCard | None:
        if self._store is None:
            return None
        return self._store.find_by_tag(book, tag_key)

    def open_section_in_book(
        self,
        book_view: Any,
        book: Book,
        section: str | None = None,
        *,
        card: BibleCard | None = None,
        animate: bool = True,
    ) -> bool:
        """Flip the open book into the flat Notes deck, an optional @type group, or a card."""
        if book_view is None or self._store is None:
            return False

        if section == "story":
            if getattr(book_view, "is_in_note_mode", False):
                book_view.exit_note_mode(animate=animate)
            self._sync_tabs(book_view, book, "story")
            return True

        if section is not None:
            sec_key = normalize_group_key(section) or ALL_NOTES_KEY
        elif card is not None:
            sec_key = ALL_NOTES_KEY
        else:
            sec_key = self._last_section or ALL_NOTES_KEY

        # If the previously visited group no longer has any cards, fall back to flat Notes
        groups = self._store.list_groups(book)
        group_labels = dict(groups)
        if sec_key != ALL_NOTES_KEY and sec_key not in group_labels and section is None:
            sec_key = ALL_NOTES_KEY

        self._last_section = sec_key
        cards: list[BibleCard] = self._store.list_cards(
            book, None if sec_key == ALL_NOTES_KEY else sec_key
        )
        active_idx = 0
        if card is not None:
            for idx, existing in enumerate(cards):
                if existing.id == card.id:
                    active_idx = idx
                    break

        if sec_key == ALL_NOTES_KEY:
            display_section = tr("bible.tab.notes")
            group_for_new = ""
        else:
            display_section = group_labels.get(sec_key) or format_group_label(section or sec_key)
            group_for_new = display_section

        label = display_section.upper()
        singular = (
            display_section[:-1]
            if len(display_section) > 3 and display_section.endswith("s")
            else display_section
        )
        accent = group_accent_color(sec_key)

        def _on_save(idx: int, content: str) -> None:
            if 0 <= idx < len(cards):
                self._store.save_card(book, cards[idx], content)  # type: ignore[union-attr]
                self._on_bible_changed(book)

        def _on_create() -> str:
            new_title = tr("bible.new_card", singular=singular)
            header = f"# {new_title}\n@tag: \n"
            if group_for_new:
                header += f"@type: {group_for_new}\n"
            new_card = self._store.create_card(  # type: ignore[union-attr]
                book,
                group_for_new,
                new_title,
                content=f"{header}\n",
            )
            cards.append(new_card)
            self._on_bible_changed(book)
            return new_card.content

        def _on_delete(idx: int) -> bool:
            if 0 <= idx < len(cards):
                removed = cards.pop(idx)
                ok = self._store.delete_card(book, removed)  # type: ignore[union-attr]
                self._on_bible_changed(book)
                return ok
            return False

        prev_key = getattr(book_view, "note_section_key", None)
        tab_order = [ALL_NOTES_KEY, *(k for k, _lbl in groups)]
        if prev_key in tab_order and sec_key in tab_order:
            direction = +1 if tab_order.index(sec_key) >= tab_order.index(prev_key) else -1
        else:
            direction = +1

        session = NoteSpreadSession(
            section_key=sec_key,
            section_label=label,
            accent_color=accent,
            contents=[c.content for c in cards],
            on_save=_on_save,
            on_create=_on_create,
            on_delete=_on_delete,
            on_changed=lambda: self._on_bible_changed(book),
        )
        book_view.enter_note_mode(
            session,
            active_index=active_idx,
            direction=direction,
            animate=animate,
        )
        self._sync_tabs(book_view, book, sec_key)
        return True

    def open_for_book_view(
        self,
        book_view: Any,
        book: Book,
        *,
        card: BibleCard | None = None,
        animate: bool = True,
    ) -> bool:
        """Open a specific Note card (or flat Notes deck) right inside BookView."""
        return self.open_section_in_book(book_view, book, card=card, animate=animate)

    def pin_card_side_by_side(
        self,
        book_view: Any,
        book: Book,
        card: BibleCard,
    ) -> bool:
        """Pin a Note card on the left page while editing the manuscript on the right."""
        if (
            book_view is None
            or self._store is None
            or not hasattr(book_view, "enter_reference_mode")
        ):
            return False

        sec_key = card.group_key or ALL_NOTES_KEY
        sec_label = card.group or tr("bible.tab.notes")
        accent = group_accent_color(sec_key)

        def _save_ref(content: str) -> None:
            self._store.save_card(book, card, content)  # type: ignore[union-attr]
            self._on_bible_changed(book)

        session = ReferenceCardSession(
            card_id=card.id,
            title=card.title,
            section_label=sec_label,
            accent_color=accent,
            content=card.content,
            on_save=_save_ref,
        )
        book_view.enter_reference_mode(session)
        return True

    def prompt_pin_reference(self, book_view: Any, book: Book) -> bool:
        """Pick a Story Bible card to pin side-by-side (or unpin if already pinned)."""
        if book_view is None or self._store is None:
            return False
        if getattr(book_view, "is_in_reference_mode", False):
            book_view.exit_reference_mode()
            return False
        cards = self._store.list_cards(book)
        if not cards:
            return False
        labels = [f"{c.title} ({c.group or tr('bible.tab.notes')})" for c in cards]
        chosen, ok = QInputDialog.getItem(
            book_view,
            tr("reference.pick_title"),
            tr("reference.pick_prompt"),
            labels,
            0,
            False,
        )
        if ok and chosen in labels:
            return self.pin_card_side_by_side(book_view, book, cards[labels.index(chosen)])
        return False

    def toggle_for_book_view(self, book_view: Any, book: Book) -> bool:
        """Toggle seamlessly between Book pages and the back-of-book Notes deck."""
        if book_view is None:
            return False
        if getattr(book_view, "is_in_note_mode", False):
            book_view.exit_note_mode(animate=True)
            self._sync_tabs(book_view, book, "story")
            return False
        return self.open_section_in_book(book_view, book, self._last_section, animate=True)

    def open_from_shelf(self, window: Any, book: Book) -> None:
        """Shelf context menu action: open the book directly into its in-book Notes."""
        if hasattr(window, "open_book"):
            window.open_book(book)
            book_view = getattr(window, "book_view", None)
            if book_view is not None and book_view.book is not None:
                self.open_section_in_book(
                    book_view,
                    book_view.book,
                    ALL_NOTES_KEY,
                    animate=False,
                )

    def _ensure_tabs(self, book_view: Any, book: Book) -> BookIndexTabs | None:
        if book_view is None:
            return None
        key = id(book_view)
        tabs = self._tabs.get(key)
        if tabs is None:
            tabs = BookIndexTabs(book_view)
            tabs.sectionSelected.connect(lambda sec, bv=book_view: self._on_tab_clicked(bv, sec))
            tabs.addGroupRequested.connect(lambda bv=book_view: self._on_add_group_clicked(bv))
            tabs.groupContextMenuRequested.connect(
                lambda key, lbl, pos, bv=book_view: self._on_group_context_menu(bv, key, lbl, pos)
            )
            watcher = _ResizeWatcher(book_view, tabs.reposition)
            book_view.installEventFilter(watcher)
            self._tabs[key] = tabs
            self._watchers[key] = watcher
        if self._store is not None:
            tabs.set_groups(self._store.list_groups(book))
        tabs.set_active_key(getattr(book_view, "note_section_key", None) or "story")
        tabs.reposition()
        tabs.show()
        tabs.raise_()
        return tabs

    def _sync_tabs(self, book_view: Any, book: Book | None, active_key: str) -> None:
        tabs = self._tabs.get(id(book_view))
        if tabs is not None:
            if book is not None and self._store is not None:
                tabs.set_groups(self._store.list_groups(book))
            tabs.set_active_key(active_key)
            tabs.reposition()
            tabs.raise_()

    def _refresh_all_tabs(self, book: Book) -> None:
        if self._store is None:
            return
        groups = self._store.list_groups(book)
        for tabs in list(self._tabs.values()):
            tabs.set_groups(groups)

    def add_group_in_book(
        self,
        book_view: Any,
        book: Book,
        group_name: str,
        *,
        animate: bool = True,
    ) -> bool:
        """Create/open a custom @type group tab (e.g. Characters, Plot, Sources) in the book."""
        cleaned = group_name.strip()
        if not cleaned or not normalize_group_key(cleaned):
            return False
        return self.open_section_in_book(book_view, book, cleaned, animate=animate)

    def rename_group_in_book(
        self,
        book_view: Any,
        book: Book,
        group_key: str,
        new_name: str,
        *,
        animate: bool = False,
    ) -> str:
        """Rename a @type group across its cards and refresh open spreads/tabs."""
        if self._store is None:
            return ""
        new_key = self._store.rename_group(book, group_key, new_name)
        if not new_key:
            return ""
        if self._last_section == group_key:
            self._last_section = new_key
        self._on_bible_changed(book)
        if (
            book_view is not None
            and getattr(book_view, "is_in_note_mode", False)
            and getattr(book_view, "note_section_key", None) == group_key
        ):
            self.open_section_in_book(book_view, book, new_key, animate=animate)
        return new_key

    def ungroup_in_book(
        self,
        book_view: Any,
        book: Book,
        group_key: str,
        *,
        animate: bool = True,
    ) -> int:
        """Remove a group tab while keeping all its cards ungrouped in Notes."""
        if self._store is None:
            return 0
        count = self._store.ungroup_cards(book, group_key)
        if self._last_section == group_key:
            self._last_section = ALL_NOTES_KEY
        self._on_bible_changed(book)
        if (
            book_view is not None
            and getattr(book_view, "is_in_note_mode", False)
            and getattr(book_view, "note_section_key", None) == group_key
        ):
            self.open_section_in_book(book_view, book, ALL_NOTES_KEY, animate=animate)
        return count

    def delete_group_in_book(
        self,
        book_view: Any,
        book: Book,
        group_key: str,
        *,
        animate: bool = True,
    ) -> int:
        """Delete a group tab and all its cards from disk."""
        if self._store is None:
            return 0
        count = self._store.delete_group(book, group_key)
        if self._last_section == group_key:
            self._last_section = ALL_NOTES_KEY
        self._on_bible_changed(book)
        if (
            book_view is not None
            and getattr(book_view, "is_in_note_mode", False)
            and getattr(book_view, "note_section_key", None) == group_key
        ):
            if self._store.list_cards(book):
                self.open_section_in_book(book_view, book, ALL_NOTES_KEY, animate=animate)
            else:
                book_view.exit_note_mode(animate=animate)
                self._sync_tabs(book_view, book, "story")
        return count

    def _on_group_context_menu(
        self,
        book_view: Any,
        group_key: str,
        group_label: str,
        global_pos: QPoint,
    ) -> None:
        book = getattr(book_view, "book", None)
        if book is None or self._store is None:
            return
        menu = QMenu(book_view)

        rename_act = menu.addAction(tr("bible.group.rename"))
        rename_act.triggered.connect(
            lambda: self._prompt_rename_group(book_view, book, group_key, group_label)
        )

        remove_act = menu.addAction(tr("bible.group.remove"))
        remove_act.triggered.connect(
            lambda: self.ungroup_in_book(book_view, book, group_key, animate=True)
        )

        menu.addSeparator()

        delete_act = menu.addAction(tr("bible.group.delete"))
        delete_act.triggered.connect(
            lambda: self._confirm_delete_group(book_view, book, group_key, group_label)
        )
        menu.exec(global_pos)

    def _prompt_rename_group(
        self,
        book_view: Any,
        book: Book,
        group_key: str,
        current_label: str,
    ) -> None:
        new_name, ok = QInputDialog.getText(
            book_view,
            tr("bible.group.rename_title"),
            tr("bible.add_group_prompt"),
            text=current_label,
        )
        if ok and new_name.strip():
            self.rename_group_in_book(book_view, book, group_key, new_name.strip())

    def _confirm_delete_group(
        self,
        book_view: Any,
        book: Book,
        group_key: str,
        group_label: str,
    ) -> None:
        if self._store is None:
            return
        count = len(self._store.list_cards(book, group_key))
        ans = QMessageBox.question(
            book_view,
            tr("bible.group.delete"),
            tr("bible.group.delete_confirm", name=group_label, count=count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.delete_group_in_book(book_view, book, group_key, animate=True)

    def _on_add_group_clicked(self, book_view: Any) -> None:
        book = getattr(book_view, "book", None)
        if book is None:
            return
        name, ok = QInputDialog.getText(
            book_view,
            tr("bible.add_group_title"),
            tr("bible.add_group_prompt"),
        )
        if ok and name.strip():
            self.add_group_in_book(book_view, book, name.strip(), animate=True)

    def _on_tab_clicked(self, book_view: Any, section_key: str) -> None:
        book = getattr(book_view, "book", None)
        if book is None:
            return
        if section_key == "story":
            if getattr(book_view, "is_in_note_mode", False):
                book_view.exit_note_mode(animate=True)
            self._sync_tabs(book_view, book, "story")
            return
        if getattr(book_view, "note_section_key", None) == section_key:
            return
        self.open_section_in_book(book_view, book, section_key, animate=True)

    def _on_bible_changed(self, book: Book) -> None:
        self._sync_tags_for_book(book)
        self._refresh_all_tabs(book)
        if self._manager is not None:
            self._manager.events.emit("bible.changed", book=book)

    def _sync_tags_for_book(self, book: Book) -> None:
        """Feed Note card @tag definitions into nw_tags TagIndex (if active)."""
        if self._manager is None or self._store is None:
            return
        tag_index = self._manager.state.services.get("nw_tags")
        if tag_index is not None and hasattr(tag_index, "index_note_texts"):
            cards = self._store.list_cards(book)
            tag_index.index_note_texts(book.id, [c.content for c in cards])

    def _on_book_opened(self, book: Book, **_: Any) -> None:
        self._last_section = ALL_NOTES_KEY
        self._sync_tags_for_book(book)
        groups = self._store.list_groups(book) if self._store is not None else []
        for tabs in list(self._tabs.values()):
            tabs.set_groups(groups)
            tabs.set_active_key("story")
            tabs.reposition()
            tabs.show()
            tabs.raise_()

    def _on_book_closed(self, book: Book, **_: Any) -> None:
        for tabs in list(self._tabs.values()):
            tabs.set_active_key("story")
            tabs.hide()

    def _on_mode_changed(self, book: Book, section_key: str = "story", **_: Any) -> None:
        groups = self._store.list_groups(book) if self._store is not None else []
        for tabs in list(self._tabs.values()):
            tabs.set_groups(groups)
            tabs.set_active_key(section_key)
            tabs.reposition()
            tabs.raise_()

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        self._ensure_tabs(book_view, book)

        sc = QShortcut(QKeySequence("Ctrl+Shift+B"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.toggle_for_book_view(book_view, book))

        def _add_menu(menu: QMenu) -> None:
            if not getattr(book_view, "is_in_note_mode", False):
                act = menu.addAction(f"{tr('bible.menu')}\t{format_shortcut('Ctrl+Shift+B')}")
                act.triggered.connect(lambda: self.toggle_for_book_view(book_view, book))

        remove_menu = (
            editor.add_context_menu_provider(_add_menu)
            if hasattr(editor, "add_context_menu_provider")
            else None
        )

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()
            if remove_menu is not None:
                remove_menu()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        self._store = StoryBibleStore(manager.repository)
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)
        manager.add_book_context_action(self.name, lambda: tr("bible.menu"), self.open_from_shelf)
        manager.subscribe_for(self.name, "book.opened", self._on_book_opened)
        manager.subscribe_for(self.name, "book.closed", self._on_book_closed)
        manager.subscribe_for(self.name, "book.mode_changed", self._on_mode_changed)

    def unregister(self, manager: PluginManager) -> None:
        for key, tabs in list(self._tabs.items()):
            watcher = self._watchers.pop(key, None)
            if watcher is not None:
                with contextlib.suppress(RuntimeError):
                    parent = watcher.parent()
                    if parent is not None:
                        parent.removeEventFilter(watcher)
                    watcher.deleteLater()
            with contextlib.suppress(RuntimeError):
                tabs.hide()
                tabs.deleteLater()
        self._tabs.clear()
        self._watchers.clear()
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.book_context_actions.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._store = None
        self._manager = None


def create_plugin() -> StoryBiblePlugin:
    return StoryBiblePlugin()
