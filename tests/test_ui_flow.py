"""End-to-end Qt UI tests for the shelf, flipping book spread, editing, and plugin removal."""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent

from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.main_window import MainWindow
from blinking_cursor.ui.new_book_dialog import NewBookDialog


def test_app_opens_on_shelf_with_untitled_book(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    assert win._stack.currentWidget() is win.shelf_view
    books = repo.list_books(ensure_default=False)
    assert len(books) == 1
    assert books[0].title == "Untitled"


def test_open_write_flip_create_pages_edit_previous_and_resume(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Draft", include_front_matter=False)
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    win.open_book(book)
    assert win._stack.currentWidget() is win.book_view
    assert win.book_view.spread_left_index == 0

    # Write on Page 1
    win.book_view.left_editor.setPlainText("# Page One\n@pov: Ada\nHello world.")
    assert repo.load_book(book.id).pages[0].content == "# Page One\n@pov: Ada\nHello world."

    # Flip forward creates Page 2 on the right side of spread 0
    win.book_view.next_spread()
    assert win.book_view.book.page_count == 2
    assert win.book_view.right_editor.isVisible() or win.book_view.right_editor.page_index == 1
    win.book_view.right_editor.setPlainText("Page two text.")

    # Flip forward again creates Page 3 and moves to spread (2, 3)
    win.book_view.next_spread()
    assert win.book_view.spread_left_index == 2
    assert win.book_view.book.page_count == 3
    win.book_view.left_editor.setPlainText("Page three text.")

    # Flip back to spread (0, 1) and edit Page 1 again
    win.book_view.prev_spread()
    assert win.book_view.spread_left_index == 0
    win.book_view.left_editor.setPlainText("# Page One Edited")

    # Go back to Page 3, close book, and reopen -> must land on Page 3 where we stopped!
    win.book_view.next_spread()
    assert win.book_view.spread_left_index == 2
    win.close_book()
    assert win._stack.currentWidget() is win.shelf_view

    win.open_book(book)
    assert win.book_view.spread_left_index == 2
    assert win.book_view.left_editor.toPlainText() == "Page three text."
    assert repo.load_book(book.id).pages[0].content == "# Page One Edited"


@pytest.mark.parametrize(
    "disabled",
    [
        {"markdown_syntax"},
        {"nw_tags"},
        {"page_flip"},
        {"shelf_animation"},
        {"session_memory"},
        {"ribbon_bookmark"},
        {"nw_formatting"},
        {"focus_mode"},
        {"quick_jump"},
        {"story_bible"},
        {"find_replace"},
        {"smart_typography"},
        {"dialogue_highlight"},
        {"writing_stats"},
        {"book_export"},
        {
            "markdown_syntax",
            "nw_tags",
            "nw_formatting",
            "smart_typography",
            "dialogue_highlight",
            "find_replace",
            "page_flip",
            "shelf_animation",
            "session_memory",
            "ribbon_bookmark",
            "book_designer",
            "focus_mode",
            "quick_jump",
            "story_bible",
            "writing_stats",
            "auto_toc",
            "sound_effects",
            "book_export",
        },
    ],
)
def test_app_works_when_any_or_all_features_are_removed(
    qtbot,
    tmp_path: Path,
    disabled: set[str],
) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Minimal", include_front_matter=False)
    win = MainWindow(repository=repo, disabled_plugins=disabled)
    qtbot.addWidget(win)

    win.open_book(book)
    win.book_view.left_editor.setPlainText("Plain text still works without plugins.")
    win.book_view.next_spread()
    win.book_view.right_editor.setPlainText("Second page still works.")
    win.close_book()

    reloaded = repo.load_book(book.id)
    assert reloaded is not None
    assert reloaded.pages[0].content == "Plain text still works without plugins."
    assert reloaded.pages[1].content == "Second page still works."


def test_ribbon_bookmark_pins_overrides_last_page_and_jumps(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Ribbon Book", include_front_matter=False)
    repo.save_page(book, 0, "Page 1")
    repo.add_page(book, "Page 2")
    repo.add_page(book, "Page 3")
    repo.add_page(book, "Page 4")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    win.open_book(book)
    # Pin ribbon on Page 2 (index 1)
    assert win.book_view.toggle_ribbon_bookmark(1) == 1
    assert win.book_view.pinned_ribbon_page() == 1

    # Flip forward to Page 3 (spread 2) and close book
    win.book_view.next_spread()
    assert win.book_view.spread_left_index == 2
    win.close_book()

    # Reopening should open directly to the pinned ribbon page (index 1 -> spread 0)
    win.open_book(book)
    assert win.book_view.spread_left_index == 0
    assert win.book_view.active_page_index == 1

    # Flip away to spread 2, then jump right back via the ribbon bookmark
    win.book_view.next_spread()
    assert win.book_view.spread_left_index == 2
    win.book_view.jump_to_ribbon_bookmark()
    assert win.book_view.spread_left_index == 0
    assert win.book_view.active_page_index == 1

    # Unpinning ribbon falls back to session_memory (last stopped page)
    assert win.book_view.toggle_ribbon_bookmark(1) is None
    win.book_view.next_spread()  # spread 2
    win.close_book()
    win.open_book(book)
    assert win.book_view.spread_left_index == 2


def test_new_book_dialog_and_untitled_title_page_sync(qtbot, tmp_path: Path) -> None:
    dialog = NewBookDialog()
    qtbot.addWidget(dialog)
    dialog.title_input.setText("Harbor Tales")
    dialog._select_size("hardcover")
    assert dialog.book_title == "Harbor Tales"
    assert dialog.book_size == "hardcover"

    repo = BookRepository(tmp_path)
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    untitled = repo.list_books()[0]
    win.open_book(untitled)
    # Opens on the Title Page (right-hand page index 3 of spread 2)
    assert win.book_view.active_page_index == 3
    assert "#! Untitled" in win.book_view.right_editor.toPlainText()

    # Editing #! heading on the Title Page automatically renames the book on the shelf
    win.book_view.right_editor.setPlainText("#! Salt & Lanterns\n\n>> **By Author** <<\n")
    assert repo.load_book(untitled.id).title == "Salt & Lanterns"


def test_drag_and_drop_reorders_books_on_shelf(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    b1 = repo.create_book("First", size="pocket")
    b2 = repo.create_book("Second", size="trade")
    b3 = repo.create_book("Third", size="large")

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(960, 620)
    win.show()
    qtbot.waitExposed(win)

    canvas = win.shelf_view._canvas
    r1 = canvas.book_rect(b1.id)
    r3 = canvas.book_rect(b3.id)

    # Drag First book past Third book to the end of the shelf
    start = r1.center()
    end = QPointF(r3.right() + 20.0, r3.center().y())

    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        start,
        start,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        end,
        end,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        end,
        end,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )

    canvas.mousePressEvent(press)
    canvas.mouseMoveEvent(move)
    canvas.mouseReleaseEvent(release)

    assert [b.id for b in repo.list_books()] == [b2.id, b3.id, b1.id]


def test_animated_open_flip_and_close_with_all_plugins_enabled(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Animated", include_front_matter=False)
    repo.save_page(book, 0, "Page 1")
    repo.add_page(book, "Page 2")
    repo.add_page(book, "Page 3")
    book.metadata["ribbon_page"] = 2
    repo.save_metadata(book)

    win = MainWindow(repository=repo)
    qtbot.addWidget(win)

    # Speed up animations for fast deterministic test execution
    win.plugins.state.shelf_animator.duration_ms = 50
    win.plugins.state.page_flip_animator.duration_ms = 40

    win.show()
    qtbot.waitExposed(win)

    win.open_book(book)
    qtbot.waitUntil(lambda: win._stack.currentWidget() is win.book_view, timeout=2000)
    # Cover-first open + riffle lands directly on the pinned ribbon page (index 2)
    assert win.book_view.spread_left_index == 2

    win.book_view.prev_spread()
    qtbot.waitUntil(lambda: win.book_view.spread_left_index == 0, timeout=2000)

    win.close_book()
    qtbot.waitUntil(
        lambda: win._stack.currentWidget() is win.shelf_view and not win._animating,
        timeout=2000,
    )
