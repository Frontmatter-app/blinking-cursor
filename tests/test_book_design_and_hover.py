"""Tests for Book Designer studio, custom covers/interiors, context menu, and hover face-front."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QImage, QMouseEvent

from blinking_cursor.core.design import design_of, save_design_to_book
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.book_designer.dialog import BookDesignerDialog
from blinking_cursor.ui.book_renderer import item_rect_in_surface
from blinking_cursor.ui.main_window import MainWindow


def test_book_design_persists_all_four_sections_and_assets(tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Atlas of Winds", size="hardcover")

    # Create a tiny valid PNG asset and import it into the book
    img_src = tmp_path / "cover_art.png"
    img = QImage(32, 32, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.darkBlue)
    assert img.save(str(img_src))
    rel = repo.import_book_asset(book, img_src, "front")
    assert repo.resolve_book_asset(book, rel) is not None

    design = design_of(book)
    design.front.bg_color = "#1d3263"
    design.front.pattern = "diamonds"
    design.front.image_path = rel
    design.front.subtitle_text = "A Coastal Memoir"
    design.back.subtitle_text = "Back cover synopsis goes here."
    design.spine.style = "foil"
    design.spine.author_text = "E. Vance"
    design.interior.paper_color = "#f4ebd9"
    design.interior.show_header = True
    design.interior.header_text = "ATLAS OF WINDS"
    design.interior.header_align = "center"
    design.interior.page_number_position = "top_outer"

    save_design_to_book(book, design)
    repo.save_metadata(book)

    reloaded = repo.load_book(book.id)
    assert reloaded is not None
    loaded_d = design_of(reloaded)
    assert loaded_d.front.bg_color == "#1d3263"
    assert loaded_d.front.pattern == "diamonds"
    assert loaded_d.front.image_path == rel
    assert loaded_d.back.subtitle_text == "Back cover synopsis goes here."
    assert loaded_d.spine.style == "foil"
    assert loaded_d.spine.author_text == "E. Vance"
    assert loaded_d.interior.paper_color == "#f4ebd9"
    assert loaded_d.interior.show_header is True
    assert loaded_d.interior.header_text == "ATLAS OF WINDS"
    assert loaded_d.interior.page_number_position == "top_outer"


def test_context_menu_includes_design_action_and_respects_plugin_removal(
    qtbot, tmp_path: Path
) -> None:
    repo = BookRepository(tmp_path)
    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)

    book = repo.list_books()[0]
    menu = win.shelf_view._canvas.build_context_menu(book)
    labels = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert "Open" in labels
    assert "Design Book…" in labels
    assert "Rename…" in labels
    assert "Size" in labels
    assert "Delete" in labels

    # Unregistering book_designer removes 'Design Book…' cleanly without breaking context menu
    win.plugins.unregister("book_designer")
    menu2 = win.shelf_view._canvas.build_context_menu(book)
    labels2 = [a.text() for a in menu2.actions() if not a.isSeparator()]
    assert "Design Book…" not in labels2
    assert "Rename…" in labels2


def test_book_designer_direct_canvas_add_edit_drag_resize_on_all_sides(
    qtbot,
    tmp_path: Path,
) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("My Novel", size="trade")
    dlg = BookDesignerDialog(book, repo)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.waitExposed(dlg)

    # Front cover already comes with the book's title pre-placed
    assert len(dlg.design.front.text_items) == 1
    title_item = dlg.design.front.text_items[0]
    assert title_item.text == "My Novel"

    # Clicking the title opens an inline cursor right on the book so you can edit it
    s = dlg.canvas.surface_rect()
    title_center = item_rect_in_surface(title_item, s).center()
    dlg.canvas.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            title_center,
            title_center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    dlg.canvas.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            title_center,
            title_center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert dlg.canvas._inline_edit.isVisible()
    dlg.canvas._inline_edit.setPlainText("Renamed On Cover")
    assert title_item.text == "Renamed On Cover"
    dlg.canvas.commit_inline_edit()

    # Drag the title downward on the book cover
    old_y = title_item.y
    drag_start = item_rect_in_surface(title_item, s).center()
    drag_end = QPointF(drag_start.x() + 18.0, drag_start.y() + 50.0)
    dlg.canvas.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            drag_start,
            drag_start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    dlg.canvas.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            drag_end,
            drag_end,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    dlg.canvas.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            drag_end,
            drag_end,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert title_item.y > old_y

    # Resize via bottom-right corner handle
    old_h = title_item.h
    se_corner = item_rect_in_surface(title_item, s).bottomRight()
    se_target = QPointF(se_corner.x() + 20.0, se_corner.y() + 36.0)
    dlg.canvas.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            se_corner,
            se_corner,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    dlg.canvas.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            se_target,
            se_target,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    dlg.canvas.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            se_target,
            se_target,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert title_item.h > old_h

    # Click 'T' icon to add text on Front, Back, and Spine
    dlg.add_text_btn.click()
    assert len(dlg.design.front.text_items) == 2

    dlg.set_side("back")
    dlg.add_text_btn.click()
    assert len(dlg.design.back.text_items) == 1
    dlg.canvas.update()

    dlg.set_side("spine")
    assert len(dlg.design.spine.text_items) == 1
    dlg.add_text_btn.click()
    assert len(dlg.design.spine.text_items) == 2
    dlg.canvas.update()

    dlg.set_side("inside")
    dlg.canvas.update()
    qtbot.wait(20)


def test_interior_design_applies_running_header_and_page_number_positions(
    qtbot,
    tmp_path: Path,
) -> None:
    repo = BookRepository(tmp_path)
    book = repo.create_book("Harbor", size="trade", include_front_matter=False)
    repo.save_page(book, 0, "Page one content")
    repo.add_page(book, "Page two content")
    repo.add_page(book, "Page three content")

    d = design_of(book)
    d.interior.show_header = True
    d.interior.header_mode = "custom"
    d.interior.header_text = "HARBOR"
    d.interior.header_skip_first_page = True
    d.interior.page_number_position = "top_center"
    d.interior.font_family = "Palatino"
    d.interior.font_size = 17
    save_design_to_book(book, d)
    repo.save_metadata(book)

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    win.open_book(book)
    # Page 1 skips header, Page 2 shows header; page numbers at top_center
    assert not win.book_view._left_header.isVisible()
    assert win.book_view._right_header.isVisible()
    assert win.book_view._right_header.text() == "HARBOR"
    assert win.book_view._left_top_num.isVisible()
    assert win.book_view._left_top_num.text() == "1"
    assert not win.book_view._left_num.isVisible()
    assert win.book_view.left_editor.font().pixelSize() == 17


def test_hover_face_front_expands_book_and_shifts_neighbors(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    b1 = repo.create_book("Left Book", size="trade")
    b2 = repo.create_book("Middle Book", size="trade")
    b3 = repo.create_book("Right Book", size="trade")
    repo.set_shelf_order([b1.id, b2.id, b3.id])

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(960, 620)
    win.show()
    qtbot.waitExposed(win)

    canvas = win.shelf_view._canvas
    r1_before = canvas.book_rect(b1.id)
    r2_before = canvas.book_rect(b2.id)
    r3_before = canvas.book_rect(b3.id)
    plus_before = canvas.plus_rect()

    # Turn the middle book fully face-front
    canvas.set_hover_face(b2.id, 1.0)
    r1_after = canvas.book_rect(b1.id)
    r2_after = canvas.book_rect(b2.id)
    r3_after = canvas.book_rect(b3.id)
    plus_after = canvas.plus_rect()

    # Middle book expands wide to show its front cover & lifts slightly
    assert r2_after.width() > r2_before.width() * 3.0
    assert r2_after.top() < r2_before.top()
    # Left neighbor shifts left; right neighbor and '+' shift right
    assert r1_after.left() < r1_before.left()
    assert r3_after.left() > r3_before.left()
    assert plus_after.left() > plus_before.left()
    # Repaint face-front cover without errors
    canvas.repaint()
