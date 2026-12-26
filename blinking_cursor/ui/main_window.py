"""Main application window orchestrating ShelfView, BookView, and optional animation plugins."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QDialog, QFileDialog, QMainWindow, QStackedWidget

from blinking_cursor.core.events import EventBus
from blinking_cursor.core.i18n import get_i18n, tr
from blinking_cursor.core.models import DEFAULT_BOOK_SIZE, Book, BookSizeKey
from blinking_cursor.core.platform_app import build_app_icon
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import get_setting, set_setting
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.book_view import BookView
from blinking_cursor.ui.menu_bar import MainMenuBar
from blinking_cursor.ui.new_book_dialog import NewBookDialog
from blinking_cursor.ui.page_editor import PageEditor
from blinking_cursor.ui.shelf_view import ShelfView
from blinking_cursor.ui.theme import current_palette, get_theme


class MainWindow(QMainWindow):
    """Minimalistic frameless-chrome window: opens straight onto the bookshelf."""

    def __init__(
        self,
        repository: BookRepository | None = None,
        events: EventBus | None = None,
        plugins: PluginManager | None = None,
        *,
        load_default_plugins: bool = True,
        disabled_plugins: set[str] | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(tr("app.name"))
        self.setWindowIcon(build_app_icon())
        self.resize(1120, 740)

        self.repository = repository or BookRepository()
        self.events = events or EventBus()
        self.plugins = plugins or PluginManager(self.repository, self.events)
        if load_default_plugins:
            self.plugins.load_default_features(disabled=disabled_plugins)

        self._stack = QStackedWidget(self)
        self.setCentralWidget(self._stack)

        self.shelf_view = ShelfView(self._stack)
        self.shelf_view.set_asset_resolver(self.repository.resolve_book_asset)
        self.shelf_view.set_context_actions_provider(self._shelf_context_actions)
        self.book_view = BookView(self.repository, self.events, self.plugins, self._stack)

        self._stack.addWidget(self.shelf_view)
        self._stack.addWidget(self.book_view)
        self._stack.setCurrentWidget(self.shelf_view)

        self.shelf_view.bookClicked.connect(self._on_open_book)
        self.shelf_view.addBookClicked.connect(self._on_add_book)
        self.shelf_view.renameRequested.connect(self._on_rename_book)
        self.shelf_view.resizeRequested.connect(self._on_resize_book)
        self.shelf_view.duplicateRequested.connect(self._on_duplicate_book)
        self.shelf_view.moveToShelfRequested.connect(self._on_move_book_to_shelf)
        self.shelf_view.deleteRequested.connect(self._on_delete_book)
        self.shelf_view.booksReordered.connect(self._on_books_reordered)
        self.shelf_view.shelfSwitched.connect(
            lambda name: self.events.emit("shelf.switched", shelf=name)
        )

        self._shelf_find_sc = QShortcut(QKeySequence("Ctrl+F"), self.shelf_view)
        self._shelf_find_sc.activated.connect(self.shelf_view.open_search)
        self.shelf_view.dragStarted.connect(
            lambda b: self.events.emit("shelf.drag_started", book=b)
        )
        self.shelf_view.bookHit.connect(lambda b: self.events.emit("shelf.book_hit", book=b))
        self.shelf_view.bookDropped.connect(
            lambda b: self.events.emit("shelf.book_dropped", book=b)
        )
        self.book_view.closeRequested.connect(self._on_close_book)
        self.book_view.bookTitleChanged.connect(lambda _: self.refresh_shelf())

        self._animating = False
        self._apply_window_background()
        self.menu_bar = MainMenuBar(self)
        self.setMenuBar(self.menu_bar)
        self._unsub_i18n = get_i18n().subscribe(self._on_language_changed)
        self._unsub_theme = get_theme().subscribe(self._on_theme_changed)
        self.refresh_shelf()

    def _apply_window_background(self) -> None:
        bg = current_palette().studio_bg
        self.setStyleSheet(f"QMainWindow {{ background: {bg}; }}")
        self._stack.setStyleSheet(f"QStackedWidget {{ background: {bg}; }}")

    def active_editor(self) -> PageEditor | None:
        """Return the focused or currently active PageEditor when a book is open."""
        if self.book_view.book is None:
            return None
        left = self.book_view.left_editor
        right = self.book_view.right_editor
        if right.hasFocus() and not right.isHidden():
            return right
        if left.hasFocus() and not left.isHidden():
            return left
        if self.book_view.active_page_index == right.page_index and not right.isHidden():
            return right
        if not left.isHidden() and left.page_index >= 0:
            return left
        if not right.isHidden() and right.page_index >= 0:
            return right
        return None

    def _on_language_changed(self, language: str) -> None:
        self.setWindowTitle(tr("app.name"))
        self.menu_bar.retranslate_ui()
        self.events.emit("app.language_changed", language=language)

    def _on_theme_changed(self, mode: str) -> None:
        self._apply_window_background()
        self.shelf_view.apply_theme()
        self.book_view.apply_theme()
        self.menu_bar.sync_state()
        self.events.emit("app.theme_changed", theme=mode)

    def restore_preferences(self) -> None:
        """Restore persisted window size/position and plugin toggles from settings.json."""
        geom = get_setting("window_geometry")
        if isinstance(geom, dict):
            w = int(geom.get("w", 0) or 0)
            h = int(geom.get("h", 0) or 0)
            if w >= 640 and h >= 420:
                self.resize(w, h)
            x = geom.get("x")
            y = geom.get("y")
            if isinstance(x, int) and isinstance(y, int):
                self.move(x, y)

        for svc in self.plugins.state.services.values():
            if hasattr(svc, "load_saved_preferences"):
                svc.load_saved_preferences()
        self.menu_bar.sync_state()

    def save_window_geometry(self) -> None:
        """Persist current window size and position to settings.json."""
        if self.isFullScreen():
            return
        g = self.geometry()
        set_setting("window_geometry", {"x": g.x(), "y": g.y(), "w": g.width(), "h": g.height()})

    def switch_library_dir(self, new_dir: Path, *, persist: bool = True) -> list[Book]:
        """Switch the active bookshelf library folder (e.g. to iCloud/Dropbox/Syncthing)."""
        if self.book_view.book is not None:
            self.close_book()
        target = Path(new_dir).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        self.repository.root = target
        if persist:
            set_setting("library_dir", str(target))
        books = self.refresh_shelf()
        self.events.emit("library.changed", path=str(target))
        return books

    def choose_library_dir_dialog(self) -> Path | None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            tr("library.choose_title"),
            str(self.repository.root),
        )
        if not chosen:
            return None
        path = Path(chosen)
        self.switch_library_dir(path, persist=True)
        return path

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self.isVisible():
            self.save_window_geometry()
        self._unsub_i18n()
        self._unsub_theme()
        super().closeEvent(event)

    def refresh_shelf(self) -> list[Book]:
        books = self.repository.list_books(ensure_default=True)
        self.shelf_view.set_books(books)
        return books

    def expected_book_rect(self, book: Book | None = None) -> QRectF:
        """Used by optional shelf_animation plugin to target the open book spread rect."""
        self.book_view.resize(self._stack.size())
        return self.book_view.spread_rect(book)

    def open_book(self, book: Book, spine_rect: QRectF | None = None) -> None:
        """Draw a book out of the shelf and open it to where you last stopped."""
        if self._animating:
            return
        fresh = self.repository.load_book(book.id) or book
        rect = spine_rect if spine_rect is not None else self.shelf_view.book_rect_in_view(fresh.id)
        animator = self.plugins.state.shelf_animator

        target_page, _ = self.book_view.resolve_open_target(fresh)
        self.events.emit("book.opening", book=fresh, target_page=target_page)

        if animator is None or not self.isVisible() or rect.isNull():
            self.book_view.open_book(fresh)
            self._stack.setCurrentWidget(self.book_view)
            self.menu_bar.sync_state()
            return

        # Pre-load and lay out BookView offscreen so the overlay can reveal the real pages
        # and switch instantly without any final-frame layout or aspect-ratio jump.
        self.book_view.resize(self._stack.size())
        self.book_view.open_book(fresh)
        spread_rect = self.book_view.spread_rect(fresh)
        spread_snapshot = self.book_view.grab(spread_rect.toRect())

        self._animating = True
        self.shelf_view.set_hidden_book(fresh.id)

        def _finish_open() -> None:
            self._animating = False
            self.shelf_view.set_hidden_book(None)
            self._stack.setCurrentWidget(self.book_view)
            self.menu_bar.sync_state()

        animator.animate_open(
            self,
            rect,
            fresh,
            _finish_open,
            target_page=target_page,
            spread_snapshot=spread_snapshot,
        )

    def close_book(self) -> None:
        """Close the open book and return it smoothly to its slot on the shelf."""
        if self._animating or self.book_view.book is None:
            return
        closing_book = self.book_view.book
        animator = self.plugins.state.shelf_animator

        spread_snapshot = None
        if animator is not None and self.isVisible():
            spread_rect = self.book_view.spread_rect(closing_book)
            if spread_rect.width() > 4 and spread_rect.height() > 4:
                spread_snapshot = self.book_view.grab(spread_rect.toRect())

        self.book_view.close_book()
        self.refresh_shelf()

        self._stack.setCurrentWidget(self.shelf_view)
        self.menu_bar.sync_state()
        spine_rect = self.shelf_view.book_rect_in_view(closing_book.id)

        if animator is None or not self.isVisible() or spine_rect.isNull():
            return

        self._animating = True
        self.shelf_view.set_hidden_book(closing_book.id)

        def _finish_close() -> None:
            self._animating = False
            self.shelf_view.set_hidden_book(None)

        animator.animate_close(
            self,
            spine_rect,
            closing_book,
            _finish_close,
            spread_snapshot=spread_snapshot,
        )

    def _on_open_book(self, book: Book, rect: QRectF) -> None:
        self.open_book(book, rect)

    def create_and_open_book(
        self,
        title: str = "Untitled",
        size: BookSizeKey = DEFAULT_BOOK_SIZE,
        *,
        origin_rect: QRectF | None = None,
    ) -> Book:
        """Create a book with chosen name and practical trim size, then draw it off the shelf."""
        new_book = self.repository.create_book(title=title, size=size)
        self.events.emit("book.created", book=new_book)
        self.refresh_shelf()
        rect = self.shelf_view.book_rect_in_view(new_book.id)
        self.open_book(new_book, rect if not rect.isNull() else origin_rect)
        return new_book

    def _on_add_book(self, plus_rect: QRectF) -> None:
        dialog = NewBookDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.create_and_open_book(
                title=dialog.book_title,
                size=dialog.book_size,
                origin_rect=plus_rect,
            )

    def _on_books_reordered(self, ordered_ids: list[str]) -> None:
        self.repository.set_shelf_order(ordered_ids)
        self.events.emit("shelf.reordered", book_ids=ordered_ids)
        self.refresh_shelf()

    def _shelf_context_actions(self) -> list[tuple[str, Any]]:
        actions = self.plugins.get_book_context_actions()
        return [(label, lambda book, fn=cb: fn(self, book)) for label, cb in actions]

    def _on_rename_book(self, book: Book, new_title: str) -> None:
        self.repository.rename_book(book, new_title)
        self.events.emit("book.renamed", book=book)
        self.refresh_shelf()

    def _on_resize_book(self, book: Book, new_size: str) -> None:
        self.repository.resize_book(book, new_size)
        self.events.emit("book.resized", book=book)
        self.refresh_shelf()

    def _on_duplicate_book(self, book: Book) -> Book | None:
        copied = self.repository.duplicate_book(book.id)
        if copied is not None:
            self.events.emit("book.created", book=copied)
            self.refresh_shelf()
        return copied

    def _on_move_book_to_shelf(self, book: Book, shelf_name: str) -> None:
        self.repository.set_book_shelf(book, shelf_name)
        self.refresh_shelf()

    def _on_delete_book(self, book: Book) -> None:
        self.repository.delete_book(book.id)
        self.events.emit("book.deleted", book_id=book.id)
        self.refresh_shelf()

    def _on_close_book(self) -> None:
        self.close_book()
