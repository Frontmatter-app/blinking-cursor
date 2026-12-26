"""Gloss-inspired wooden bookshelf with hover face-front, neighbor shifting, and drag-and-drop."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFontMetricsF,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QWidget,
)

from blinking_cursor.core.design import BookDesign, design_of
from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import (
    BOOK_SIZES,
    Book,
    look_of,
    normalize_book_size,
    size_label,
)
from blinking_cursor.ui.book_renderer import (
    AssetResolver,
    cover_width_for_height,
    draw_ribbon_tail,
    draw_soft_shadow,
    render_cover_pixmap,
    render_spine_pixmap,
    spine_and_cover_widths,
)
from blinking_cursor.ui.theme import current_palette, sans_font

SHELF_PAD_X = 64
BOOK_GAP = 4
AREA_HEIGHT = 280
PLANK_HEIGHT = 18
ROW_PITCH = AREA_HEIGHT + PLANK_HEIGHT + 56
PLUS_WIDTH = 44
PLUS_HEIGHT = 176
DRAG_THRESHOLD_PX = 8.0


class _ShelfCanvas(QWidget):
    """Paints wooden planks, hover face-front books with neighbor shifting, and trailing '+'."""

    bookClicked = pyqtSignal(object, QRectF)  # (Book, rect_in_canvas)
    addBookClicked = pyqtSignal(QRectF)  # rect_in_canvas of '+' slot
    renameRequested = pyqtSignal(object, str)
    resizeRequested = pyqtSignal(object, str)
    duplicateRequested = pyqtSignal(object)
    moveToShelfRequested = pyqtSignal(object, str)
    deleteRequested = pyqtSignal(object)
    booksReordered = pyqtSignal(list)  # list[str] of book IDs in new order
    dragStarted = pyqtSignal(object)  # Book
    bookHit = pyqtSignal(object)  # Book
    bookDropped = pyqtSignal(object)  # Book

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._books: list[Book] = []
        self._hidden_book_id: str | None = None
        self._asset_resolver: AssetResolver | None = None
        self._context_actions_provider: (
            Callable[[], list[tuple[str, Callable[[Book], None]]]] | None
        ) = None

        self._base_rects: dict[str, QRectF] = {}
        self._book_rows: dict[str, int] = {}
        self._plus_base_rect = QRectF()
        self._plus_row = 0
        self._row_count = 1
        self._top_offset = 72

        self._hovered_id: str | None = None
        self._hovered_plus = False
        # Per-book hover face-front progress: 0.0 (spine) -> 1.0 (facing front cover)
        self._face: dict[str, float] = {}
        self._face_anims: dict[str, QVariantAnimation] = {}
        self.hover_duration_ms = 300

        # Drag-and-drop state
        self._press_book: Book | None = None
        self._press_pos = QPointF()
        self._press_offset = QPointF()
        self._dragging_book: Book | None = None
        self._drag_pos = QPointF()
        self._drop_index: int | None = None

        # Pre-rendered HiDPI pixmap caches for silky 60fps hover & drag across full shelves
        self._design_cache: dict[str, tuple[str, BookDesign]] = {}
        self._spine_cache: dict[tuple[Any, ...], QPixmap] = {}
        self._cover_cache: dict[tuple[Any, ...], QPixmap] = {}

    def set_asset_resolver(self, resolver: AssetResolver | None) -> None:
        self._asset_resolver = resolver
        self._cover_cache.clear()

    def set_context_actions_provider(
        self,
        provider: Callable[[], list[tuple[str, Callable[[Book], None]]]] | None,
    ) -> None:
        self._context_actions_provider = provider

    def set_books(self, books: list[Book]) -> None:
        self._books = list(books)
        valid_ids = {b.id for b in self._books}
        self._face = {k: v for k, v in self._face.items() if k in valid_ids}
        self._design_cache = {k: v for k, v in self._design_cache.items() if k in valid_ids}
        self._spine_cache = {k: v for k, v in self._spine_cache.items() if k[0] in valid_ids}
        self._cover_cache = {k: v for k, v in self._cover_cache.items() if k[0] in valid_ids}
        self._relayout()
        self.update()

    def _cached_design(self, book: Book) -> BookDesign:
        entry = self._design_cache.get(book.id)
        if entry is not None and entry[0] == book.updated_at:
            return entry[1]
        d = design_of(book)
        self._design_cache[book.id] = (book.updated_at, d)
        return d

    def _spine_pixmap(self, book: Book, width: float, height: float) -> QPixmap:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        w_i = max(2, int(round(width)))
        h_i = max(2, int(round(height)))
        has_ribbon = book.metadata.get("ribbon_page") is not None
        has_text = has_ribbon or any(pg.content.strip() for pg in book.pages)
        key = (
            book.id,
            book.updated_at,
            book.title,
            book.size,
            w_i,
            h_i,
            has_ribbon,
            has_text,
            round(dpr, 2),
        )
        pm = self._spine_cache.get(key)
        if pm is None:
            pm = render_spine_pixmap(
                book,
                w_i,
                h_i,
                dpr=dpr,
                design=self._cached_design(book),
            )
            self._spine_cache[key] = pm
        return pm

    def _cover_pixmap(self, book: Book, width: float, height: float) -> QPixmap:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        w_i = max(2, int(round(width)))
        h_i = max(2, int(round(height)))
        key = (book.id, book.updated_at, book.title, book.size, w_i, h_i, round(dpr, 2))
        pm = self._cover_cache.get(key)
        if pm is None:
            pm = render_cover_pixmap(
                book,
                w_i,
                h_i,
                dpr=dpr,
                design=self._cached_design(book),
                asset_resolver=self._asset_resolver,
                show_page_edge=False,
                show_ribbon_peek=False,
            )
            self._cover_cache[key] = pm
        return pm

    def set_hidden_book(self, book_id: str | None) -> None:
        self._hidden_book_id = book_id
        self.update()

    def set_hover_face(self, book_id: str, value: float) -> None:
        """Directly set a book's face-front progress (useful for deterministic testing)."""
        self._face[book_id] = max(0.0, min(1.0, float(value)))
        self.update()

    def book_rect(self, book_id: str) -> QRectF:
        vis_rects, _ = self._compute_visual_layout()
        return vis_rects.get(book_id, self._base_rects.get(book_id, QRectF()))

    def plus_rect(self) -> QRectF:
        _, plus_r = self._compute_visual_layout()
        return plus_r

    def apply_theme(self) -> None:
        pal = current_palette()
        self.setStyleSheet(
            f"""
            QScrollArea {{ background: {pal.studio_bg}; border: none; }}
            QScrollBar:vertical {{
                width: 6px;
                background: transparent;
                margin: 4px 1px;
            }}
            QScrollBar::handle:vertical {{
                background: {pal.scrollbar_handle};
                border-radius: 3px;
                min-height: 28px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {pal.scrollbar_hover};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            """
        )
        self._canvas.update()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        width = max(360, self.width())
        right_edge = width - SHELF_PAD_X
        self._base_rects.clear()
        self._book_rows.clear()

        drag_id = self._dragging_book.id if self._dragging_book is not None else None
        drag_w = (
            look_of(
                self._dragging_book.id,
                self._dragging_book.page_count,
                self._dragging_book.size,
            ).width
            if self._dragging_book is not None
            else 0
        )
        ordered = [b for b in self._books if b.id != drag_id]

        # Pass 1: compute row placements relative to y=0 so we know exact row count
        raw_rects: dict[str, tuple[int, float, float, float]] = {}  # id -> (row, x, w, h)
        row = 0
        x = float(SHELF_PAD_X)
        used = False

        def _reserve_gap() -> None:
            nonlocal row, x, used
            if used and x + drag_w > right_edge:
                row += 1
                x = float(SHELF_PAD_X)
                used = False
            x += drag_w + BOOK_GAP
            used = True

        for idx, book in enumerate(ordered):
            if drag_id is not None and self._drop_index == idx:
                _reserve_gap()

            look = look_of(book.id, book.page_count, book.size)
            if used and x + look.width > right_edge:
                row += 1
                x = float(SHELF_PAD_X)
                used = False
            raw_rects[book.id] = (row, x, float(look.width), float(look.height))
            self._book_rows[book.id] = row
            x += look.width + BOOK_GAP
            used = True

        if (
            drag_id is not None
            and self._drop_index is not None
            and self._drop_index >= len(ordered)
        ):
            _reserve_gap()

        if used and x + PLUS_WIDTH + 12 > right_edge:
            row += 1
            x = float(SHELF_PAD_X)
        plus_x = x + 10.0
        self._plus_row = row
        self._row_count = row + 1

        # Pass 2: center vertically when all rows fit; otherwise use a clean 40px top margin
        parent_h = self.parentWidget().height() if self.parentWidget() is not None else 620
        content_h = (self._row_count - 1) * ROW_PITCH + AREA_HEIGHT + PLANK_HEIGHT
        top_offset = max(40, (parent_h - content_h) // 2)
        self._top_offset = top_offset

        for bid, (r_idx, bx, bw, bh) in raw_rects.items():
            plank_y = top_offset + r_idx * ROW_PITCH + AREA_HEIGHT
            self._base_rects[bid] = QRectF(bx, plank_y - bh, bw, bh)

        plus_plank_y = top_offset + self._plus_row * ROW_PITCH + AREA_HEIGHT
        self._plus_base_rect = QRectF(plus_x, plus_plank_y - PLUS_HEIGHT, PLUS_WIDTH, PLUS_HEIGHT)

        needed_h = top_offset + content_h + 56
        self.setMinimumHeight(max(needed_h, parent_h))

    def _compute_visual_layout(self) -> tuple[dict[str, QRectF], QRectF]:
        """Compute live rects where hovered books turn face-front and shift neighbors smoothly."""
        vis: dict[str, QRectF] = {}
        plus_shift = 0.0

        # Group books by row in visual left-to-right order
        rows: dict[int, list[Book]] = {}
        for book in self._books:
            if book.id not in self._base_rects:
                continue
            r_idx = self._book_rows.get(book.id, 0)
            rows.setdefault(r_idx, []).append(book)

        for r_idx, row_books in rows.items():
            # Compute extra width needed by any turning book(s) on this row
            extras: list[float] = []
            vis_widths: list[float] = []
            for book in row_books:
                base = self._base_rects[book.id]
                t = 0.0 if self._dragging_book is not None else self._face.get(book.id, 0.0)
                if t <= 0.001:
                    vis_widths.append(base.width())
                    extras.append(0.0)
                else:
                    spec = BOOK_SIZES[normalize_book_size(book.size)]
                    cw = cover_width_for_height(base.height(), spec.page_aspect)
                    sp_w, cv_w = spine_and_cover_widths(base.width(), cw, t)
                    vw = sp_w + cv_w
                    vis_widths.append(vw)
                    extras.append(max(0.0, vw - base.width()))

            total_extra = sum(extras)
            if total_extra <= 0.01:
                for book in row_books:
                    vis[book.id] = QRectF(self._base_rects[book.id])
                continue

            # Split expansion cleanly: shift books to the left gently (clamped to left margin),
            # and push books to the right smoothly to make room.
            first_x = self._base_rects[row_books[0].id].left()
            max_left_shift = max(0.0, first_x - 24.0)

            shifts = [0.0] * len(row_books)
            for k, extra in enumerate(extras):
                if extra <= 0.01:
                    continue
                left_share = min(extra * 0.42, max_left_shift)
                right_share = extra - left_share
                for i in range(k):
                    shifts[i] -= left_share
                shifts[k] -= left_share
                for i in range(k + 1, len(row_books)):
                    shifts[i] += right_share
                if r_idx == self._plus_row:
                    plus_shift += right_share

            for idx, book in enumerate(row_books):
                base = self._base_rects[book.id]
                t = 0.0 if self._dragging_book is not None else self._face.get(book.id, 0.0)
                lift_y = 10.0 * t
                vis[book.id] = QRectF(
                    base.left() + shifts[idx],
                    base.top() - lift_y,
                    vis_widths[idx],
                    base.height(),
                )

        plus_r = self._plus_base_rect.translated(plus_shift, 0.0)
        return vis, plus_r

    def _compute_drop_index(self, pos: QPointF) -> int:
        drag_id = self._dragging_book.id if self._dragging_book is not None else None
        others = [b for b in self._books if b.id != drag_id]
        if not others:
            return 0

        target_row = max(0, int((pos.y() - self._top_offset) // ROW_PITCH))

        row_items: list[tuple[int, int, QRectF]] = []
        for idx, book in enumerate(others):
            r = self._base_rects.get(book.id)
            if r is None:
                continue
            b_row = max(0, int((r.bottom() - self._top_offset) // ROW_PITCH))
            row_items.append((idx, b_row, r))

        if not row_items:
            return 0

        same_row = [item for item in row_items if item[1] == target_row]
        if same_row:
            for idx, _, r in same_row:
                if pos.x() < r.center().x():
                    return idx
            return same_row[-1][0] + 1

        if target_row <= row_items[0][1]:
            return 0
        return len(others)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(900, 560)

    def _animate_face(self, book_id: str, target: float) -> None:
        old = self._face_anims.pop(book_id, None)
        if old is not None:
            old.stop()
            old.deleteLater()
        start = self._face.get(book_id, 0.0)
        if abs(start - target) < 0.001:
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(start)
        anim.setEndValue(target)
        anim.setDuration(
            self.hover_duration_ms if target > start else int(self.hover_duration_ms * 0.8)
        )
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_val(val: float) -> None:
            self._face[book_id] = float(val)
            self.update()

        anim.valueChanged.connect(_on_val)
        self._face_anims[book_id] = anim
        anim.start()

    def _hit_book(self, pos: QPointF) -> Book | None:
        vis, _ = self._compute_visual_layout()
        # Check currently hovered book first to prevent edge flicker while turning face-front
        if self._hovered_id is not None and self._hovered_id != self._hidden_book_id:
            hr = vis.get(self._hovered_id)
            if hr is not None and hr.contains(pos):
                for b in self._books:
                    if b.id == self._hovered_id:
                        return b

        for book in self._books:
            if book.id == self._hidden_book_id:
                continue
            r = vis.get(book.id)
            if r is not None and r.contains(pos):
                return book
        return None

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None or event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        hit = self._hit_book(pos)
        if hit is not None:
            vis, _ = self._compute_visual_layout()
            rect = vis.get(hit.id, self._base_rects[hit.id])
            self._press_book = hit
            self._press_pos = pos
            self._press_offset = pos - rect.topLeft()
            return
        _, plus_r = self._compute_visual_layout()
        if plus_r.contains(pos):
            self.addBookClicked.emit(plus_r)

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        pos = event.position()

        if self._press_book is not None:
            if self._dragging_book is None:
                dist = math.hypot(pos.x() - self._press_pos.x(), pos.y() - self._press_pos.y())
                if dist >= DRAG_THRESHOLD_PX:
                    self._dragging_book = self._press_book
                    self._drop_index = (
                        self._books.index(self._dragging_book)
                        if self._dragging_book in self._books
                        else 0
                    )
                    # Collapse any face-front animations cleanly while dragging
                    for bid in list(self._face):
                        self._face[bid] = 0.0
                    self._hovered_id = None
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self.dragStarted.emit(self._dragging_book)
                    self._relayout()
            if self._dragging_book is not None:
                self._drag_pos = pos
                new_drop = self._compute_drop_index(pos)
                if new_drop != self._drop_index:
                    if self._drop_index is not None:
                        self.bookHit.emit(self._dragging_book)
                    self._drop_index = new_drop
                    self._relayout()
                self.update()
                return

        hit = self._hit_book(pos)
        hit_id = hit.id if hit is not None else None
        _, plus_r = self._compute_visual_layout()
        over_plus = hit is None and plus_r.contains(pos)

        if hit_id != self._hovered_id:
            if self._hovered_id is not None:
                self._animate_face(self._hovered_id, 0.0)
            self._hovered_id = hit_id
            if hit_id is not None:
                self._animate_face(hit_id, 1.0)
                if len(self._books) > 1 and hit is not None:
                    self.bookHit.emit(hit)

        if over_plus != self._hovered_plus:
            self._hovered_plus = over_plus
            self.update()

        if hit is not None or over_plus:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None or event.button() != Qt.MouseButton.LeftButton:
            return

        if self._dragging_book is not None:
            dragged = self._dragging_book
            drop_idx = self._drop_index
            self._dragging_book = None
            self._press_book = None
            self._drop_index = None
            self.setCursor(Qt.CursorShape.ArrowCursor)

            others = [b for b in self._books if b.id != dragged.id]
            insert_at = len(others) if drop_idx is None else max(0, min(drop_idx, len(others)))
            new_books = [*others[:insert_at], dragged, *others[insert_at:]]
            new_ids = [b.id for b in new_books]
            self._books = new_books
            self._relayout()
            self.update()
            self.bookDropped.emit(dragged)
            self.booksReordered.emit(new_ids)
            return

        if self._press_book is not None:
            clicked = self._press_book
            self._press_book = None
            vis, _ = self._compute_visual_layout()
            rect = vis.get(clicked.id, self._base_rects.get(clicked.id, QRectF()))
            self.bookClicked.emit(clicked, rect)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        if self._dragging_book is not None:
            return
        if self._hovered_id is not None:
            self._animate_face(self._hovered_id, 0.0)
            self._hovered_id = None
        if self._hovered_plus:
            self._hovered_plus = False
            self.update()
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def build_context_menu(self, book: Book) -> QMenu:
        """Build the right-click context menu for a book (including pluggable feature actions)."""
        menu = QMenu(self)
        open_act = menu.addAction(tr("shelf.open"))
        open_act.triggered.connect(lambda: self.bookClicked.emit(book, self.book_rect(book.id)))

        # Pluggable actions (e.g. "Design Book…" from book_designer plugin)
        if self._context_actions_provider is not None:
            extra = self._context_actions_provider()
            if extra:
                menu.addSeparator()
                for label, callback in extra:
                    act = menu.addAction(label)
                    act.triggered.connect(lambda _chk=False, cb=callback: cb(book))

        menu.addSeparator()
        rename_act = menu.addAction(tr("shelf.rename"))
        rename_act.triggered.connect(lambda: self._prompt_rename(book))

        dup_act = menu.addAction(tr("shelf.duplicate"))
        dup_act.triggered.connect(lambda: self.duplicateRequested.emit(book))

        move_shelf_act = menu.addAction(tr("shelf.move_to_shelf"))
        move_shelf_act.triggered.connect(lambda: self._prompt_move_shelf(book))

        size_menu = menu.addMenu(tr("shelf.size"))
        if size_menu is not None:
            for key, spec in BOOK_SIZES.items():
                s_act = size_menu.addAction(f"{size_label(key)} ({spec.trim})")
                s_act.setCheckable(True)
                s_act.setChecked(book.size == key)
                s_act.triggered.connect(
                    lambda _chk=False, k=key: self.resizeRequested.emit(book, k)
                )

        menu.addSeparator()
        delete_act = menu.addAction(tr("shelf.delete"))
        delete_act.triggered.connect(lambda: self._confirm_delete(book))
        return menu

    def _prompt_rename(self, book: Book) -> None:
        text, ok = QInputDialog.getText(self, tr("shelf.rename_title"), "", text=book.title)
        if ok and text.strip():
            self.renameRequested.emit(book, text.strip())

    def _prompt_move_shelf(self, book: Book) -> None:
        current = str(book.metadata.get("shelf") or "")
        text, ok = QInputDialog.getText(
            self,
            tr("shelf.move_to_shelf_title"),
            tr("shelf.move_to_shelf_prompt"),
            text=current,
        )
        if ok:
            self.moveToShelfRequested.emit(book, text.strip())

    def _confirm_delete(self, book: Book) -> None:
        ans = QMessageBox.question(
            self,
            tr("shelf.delete_confirm_title"),
            tr("shelf.delete_confirm_body", title=book.title),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.deleteRequested.emit(book)

    def contextMenuEvent(self, event: QContextMenuEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        hit = self._hit_book(QPointF(event.pos()))
        if hit is None:
            return
        menu = self.build_context_menu(hit)
        menu.exec(event.globalPos())

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor(current_palette().studio_bg))

        for row in range(self._row_count):
            plank_y = self._top_offset + row * ROW_PITCH + AREA_HEIGHT
            self._draw_plank(p, plank_y)

        vis, plus_r = self._compute_visual_layout()
        drag_id = self._dragging_book.id if self._dragging_book is not None else None

        # Paint resting books first via pre-rendered HiDPI spine pixmaps (< 1ms for 25+ books)
        turning_books: list[Book] = []
        for book in self._books:
            if book.id == self._hidden_book_id or book.id == drag_id:
                continue
            if self._face.get(book.id, 0.0) > 0.01:
                turning_books.append(book)
                continue
            rect = vis.get(book.id)
            if rect is not None:
                # Grounded contact + ambient cast shadow (deeper black occlusion in dark mode)
                p.setPen(Qt.PenStyle.NoPen)
                if current_palette().mode == "dark":
                    p.setBrush(QColor(0, 0, 0, 92))
                    p.drawRoundedRect(
                        rect.translated(4.5, 3.0).adjusted(-2.0, 1.0, 4.0, 3.0), 4, 4
                    )
                    p.setBrush(QColor(0, 0, 0, 155))
                    p.drawRoundedRect(rect.translated(2.0, 1.5).adjusted(-0.5, 0.0, 1.5, 1.5), 3, 3)
                else:
                    p.setBrush(QColor(22, 16, 10, 22))
                    p.drawRoundedRect(rect.translated(2.5, 2.0).adjusted(-1.0, 0.0, 2.0, 2.0), 3, 3)
                    p.setBrush(QColor(22, 16, 10, 34))
                    p.drawRoundedRect(rect.translated(1.2, 1.0), 2, 2)
                pm = self._spine_pixmap(book, rect.width(), rect.height())
                p.drawPixmap(rect, pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))
                if current_palette().mode == "dark":
                    p.setPen(QPen(QColor(255, 255, 255, 18), 0.8))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)

        self._draw_plus(p, plus_r)

        for book in turning_books:
            rect = vis.get(book.id)
            if rect is not None:
                self._draw_turning_book(p, book, rect, self._face.get(book.id, 0.0))

        # Draw floating dragged book on top with subtle tilt & deeper shadow
        if self._dragging_book is not None:
            look = look_of(
                self._dragging_book.id,
                self._dragging_book.page_count,
                self._dragging_book.size,
            )
            tl = self._drag_pos - self._press_offset
            drag_rect = QRectF(tl.x(), tl.y(), look.width, look.height)
            p.save()
            p.translate(drag_rect.center())
            p.rotate(2.2)
            p.translate(-drag_rect.center())
            draw_soft_shadow(
                p,
                drag_rect,
                radius=2.5,
                spread=15.0,
                dx=6.0,
                dy=9.0,
                opacity=0.34,
            )
            pm = self._spine_pixmap(self._dragging_book, drag_rect.width(), drag_rect.height())
            p.drawPixmap(drag_rect, pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))
            p.restore()

        p.end()

    def _draw_turning_book(self, p: QPainter, book: Book, rect: QRectF, face_t: float) -> None:
        """Render a book rotating from spine (face_t=0) to front cover (face_t=1)."""
        d = self._cached_design(book)
        base = self._base_rects[book.id]
        spec = BOOK_SIZES[normalize_book_size(book.size)]
        cw = cover_width_for_height(base.height(), spec.page_aspect)
        sp_w, cv_w = spine_and_cover_widths(base.width(), cw, face_t)

        # Soft feathered cast shadow beneath the face-front book
        draw_soft_shadow(
            p,
            rect,
            radius=4.0,
            spread=16.0 * face_t + 6.0,
            dx=3.0 * face_t,
            dy=8.0 * face_t + 2.0,
            opacity=0.22 + 0.12 * face_t,
        )

        # Smoothly reveal page-block edge & ribbon peek as cover rotates forward (no abrupt pop)
        detail_alpha = max(0.0, min(1.0, (face_t - 0.30) / 0.45))
        if detail_alpha > 0.01 and cv_w > 16.0:
            cover_r = QRectF(rect.left() + sp_w, rect.top(), cv_w, rect.height())
            p.save()
            p.setOpacity(detail_alpha)
            if book.metadata.get("ribbon_page") is not None:
                draw_ribbon_tail(
                    p,
                    cover_r.left() + cover_r.width() * 0.24,
                    cover_r.bottom() - 4,
                    cover_r.bottom() + 18 * detail_alpha,
                    color_hex=d.spine.ribbon_color,
                )
            edge_w = min(7.0, max(2.5, cover_r.width() * 0.025)) * detail_alpha
            edge_rect = QRectF(
                cover_r.right() - 2, cover_r.top() + 5, edge_w, cover_r.height() - 10
            )
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(d.interior.page_edge_color))
            p.drawRoundedRect(edge_rect, 1, 1)
            p.restore()

        if sp_w > 1.0:
            sp_pm = self._spine_pixmap(book, base.width(), base.height())
            p.drawPixmap(
                QRectF(rect.left(), rect.top(), sp_w, rect.height()),
                sp_pm,
                QRectF(0.0, 0.0, float(sp_pm.width()), float(sp_pm.height())),
            )
        if cv_w > 1.0:
            cv_pm = self._cover_pixmap(book, cw, base.height())
            p.drawPixmap(
                QRectF(rect.left() + sp_w, rect.top(), cv_w, rect.height()),
                cv_pm,
                QRectF(0.0, 0.0, float(cv_pm.width()), float(cv_pm.height())),
            )

    def _draw_plank(self, p: QPainter, y: float) -> None:
        left = float(SHELF_PAD_X - 24)
        right = float(max(self.width() - SHELF_PAD_X + 24, left + 240))
        w = right - left

        pal = current_palette()
        dark = pal.mode == "dark"

        wall_shade = QLinearGradient(0, y - (32 if dark else 26), 0, y)
        wall_shade.setColorAt(0.0, QColor(0, 0, 0, 0) if dark else QColor(40, 30, 20, 0))
        wall_shade.setColorAt(1.0, QColor(0, 0, 0, 105) if dark else QColor(40, 30, 20, 22))
        p.fillRect(QRectF(left, y - (32 if dark else 26), w, 32 if dark else 26), wall_shade)

        drop_h = 34 if dark else 24
        drop = QLinearGradient(0, y + PLANK_HEIGHT, 0, y + PLANK_HEIGHT + drop_h)
        drop.setColorAt(0.0, QColor(0, 0, 0, 175) if dark else QColor(40, 30, 20, 48))
        if dark:
            drop.setColorAt(0.45, QColor(0, 0, 0, 72))
        drop.setColorAt(1.0, QColor(0, 0, 0, 0) if dark else QColor(40, 30, 20, 0))
        p.fillRect(QRectF(left + 4, y + PLANK_HEIGHT, w - 8, drop_h), drop)

        plank_rect = QRectF(left, y, w, PLANK_HEIGHT)
        grad = QLinearGradient(0, y, 0, y + PLANK_HEIGHT)
        grad.setColorAt(0.0, QColor(pal.plank_top))
        grad.setColorAt(0.32, QColor(pal.plank_top))
        grad.setColorAt(0.34, QColor(pal.plank_highlight))
        grad.setColorAt(0.40, QColor(pal.plank_front))
        grad.setColorAt(1.0, QColor(pal.plank_front))

        path = QPainterPath()
        path.addRoundedRect(plank_rect, 3, 3)
        p.fillPath(path, grad)

        if dark:
            p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
            p.drawLine(QPointF(left + 3, y + 0.8), QPointF(right - 3, y + 0.8))

        p.setPen(QPen(QColor(0, 0, 0, 145 if dark else 22), 1.5))
        p.drawLine(
            QPointF(left + 2, y + PLANK_HEIGHT - 1),
            QPointF(right - 2, y + PLANK_HEIGHT - 1),
        )

    def _draw_plus(self, p: QPainter, rect: QRectF) -> None:
        pal = current_palette()
        lift = 5.0 if self._hovered_plus else 0.0
        r = rect.translated(0, -lift)

        border_color = QColor(pal.ink) if self._hovered_plus else QColor(pal.ink_muted)
        border_color.setAlpha(155 if self._hovered_plus else 85)
        fill = (
            QColor(255, 255, 255, 28 if self._hovered_plus else 12)
            if pal.mode == "dark"
            else QColor(255, 255, 255, 110 if self._hovered_plus else 45)
        )

        pen = QPen(border_color, 1.3, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(fill)
        p.drawRoundedRect(r, 3, 3)

        cx, cy = r.center().x(), r.center().y()
        arm = 7.0
        plus_pen = QPen(QColor(pal.ink) if self._hovered_plus else QColor(pal.ink_muted), 1.8)
        plus_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(plus_pen)
        p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
        p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))


class _ShelfSwitcherPill(QWidget):
    """Sculpted bookplate-ribbon shelf switcher with soft shadows and sliding tab animation."""

    shelfSelected = pyqtSignal(str)

    _SHADOW_PAD = 14
    _PILL_H = 34
    _PAD_X = 10
    _TAB_GAP = 4

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self._items: list[tuple[str, str]] = []  # [(key, label), ...]
        self._active_key: str = ""
        self._hovered_idx: int = -1
        self._tab_rects: list[QRectF] = []

        # Smooth sliding indicator geometry
        self._ind_x: float = 0.0
        self._ind_w: float = 0.0
        self._ind_anim: QVariantAnimation | None = None
        self._anim_start = (0.0, 0.0)
        self._anim_end = (0.0, 0.0)

    def set_items(self, items: list[tuple[str, str]], active_key: str) -> None:
        old_key = self._active_key
        old_x, old_w = self._ind_x, self._ind_w
        self._items = list(items)
        self._active_key = active_key
        self._recompute_layout()

        target = self._active_rect()
        if target is not None:
            if old_w > 1.0 and old_key != active_key and self.isVisible():
                self._animate_indicator(old_x, old_w, target.left(), target.width())
            else:
                self._ind_x = target.left()
                self._ind_w = target.width()
        self.update()

    def _recompute_layout(self) -> None:
        fm = QFontMetricsF(sans_font(10, bold=True))
        pad = float(self._SHADOW_PAD)
        x = pad + self._PAD_X
        y = pad + 4.0
        h = float(self._PILL_H - 8)
        rects: list[QRectF] = []
        for _key, label in self._items:
            w = max(44.0, fm.horizontalAdvance(label) + 22.0)
            rects.append(QRectF(x, y, w, h))
            x += w + self._TAB_GAP
        self._tab_rects = rects
        inner_w = (x - self._TAB_GAP - pad) + self._PAD_X if rects else 0.0
        total_w = int(round(inner_w + 2 * pad))
        total_h = int(round(self._PILL_H + 2 * pad))
        self.setFixedSize(max(1, total_w), max(1, total_h))

    def _active_rect(self) -> QRectF | None:
        for i, (key, _lbl) in enumerate(self._items):
            if key == self._active_key and i < len(self._tab_rects):
                return self._tab_rects[i]
        return self._tab_rects[0] if self._tab_rects else None

    def _animate_indicator(self, x0: float, w0: float, x1: float, w1: float) -> None:
        if self._ind_anim is not None:
            self._ind_anim.stop()
            self._ind_anim.deleteLater()
        self._anim_start = (x0, w0)
        self._anim_end = (x1, w1)
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(220)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _step(t: float) -> None:
            u = float(t)
            self._ind_x = self._anim_start[0] + (self._anim_end[0] - self._anim_start[0]) * u
            self._ind_w = self._anim_start[1] + (self._anim_end[1] - self._anim_start[1]) * u
            self.update()

        anim.valueChanged.connect(_step)
        self._ind_anim = anim
        anim.start()

    def _hit_index(self, pos: QPointF) -> int:
        for i, r in enumerate(self._tab_rects):
            if r.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        idx = self._hit_index(event.position())
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor
            )
            self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self.update()
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None or event.button() != Qt.MouseButton.LeftButton:
            return
        idx = self._hit_index(event.position())
        if 0 <= idx < len(self._items):
            key = self._items[idx][0]
            if key != self._active_key:
                self.shelfSelected.emit(key)

    @staticmethod
    def _bookplate_path(rect: QRectF) -> QPainterPath:
        """Unique sculpted bookplate-capsule silhouette with gentle chamfered shoulders."""
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        c = min(10.0, h * 0.30)
        path = QPainterPath()
        path.moveTo(x + c, y)
        path.lineTo(x + w - c, y)
        path.quadTo(x + w - c * 0.25, y, x + w, y + c)
        path.lineTo(x + w, y + h - c)
        path.quadTo(x + w - c * 0.25, y + h, x + w - c, y + h)
        path.lineTo(x + c, y + h)
        path.quadTo(x + c * 0.25, y + h, x, y + h - c)
        path.lineTo(x, y + c)
        path.quadTo(x + c * 0.25, y, x + c, y)
        path.closeSubpath()
        return path

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        if not self._items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = current_palette()
        dark = pal.mode == "dark"
        pad = float(self._SHADOW_PAD)
        pill_rect = QRectF(pad, pad, self.width() - 2 * pad, self.height() - 2 * pad)

        # Pressed-in (recessed / debossed) bookplate tray — no outward drop shadow
        outer = self._bookplate_path(pill_rect)
        well = QColor(pal.studio_bg).darker(118 if dark else 107)
        grad = QLinearGradient(0, pill_rect.top(), 0, pill_rect.bottom())
        grad.setColorAt(0.0, well.darker(114 if dark else 107))
        grad.setColorAt(0.35, well)
        grad.setColorAt(1.0, well.lighter(108 if dark else 103))
        p.fillPath(outer, grad)

        # Inner top/left inset shadow clipped strictly inside the recessed well
        p.save()
        p.setClipPath(outer)
        top_inset = QLinearGradient(0, pill_rect.top(), 0, pill_rect.top() + 8.0)
        top_inset.setColorAt(0.0, QColor(0, 0, 0, 115 if dark else 46))
        top_inset.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(pill_rect.left(), pill_rect.top(), pill_rect.width(), 8.0), top_inset)

        left_inset = QLinearGradient(pill_rect.left(), 0, pill_rect.left() + 6.0, 0)
        left_inset.setColorAt(0.0, QColor(0, 0, 0, 68 if dark else 24))
        left_inset.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(pill_rect.left(), pill_rect.top(), 6.0, pill_rect.height()), left_inset)

        # Subtle bottom inner catch-light rim reinforcing the carved-in depth
        p.setPen(QPen(QColor(255, 255, 255, 22 if dark else 155), 1.0))
        p.drawPath(self._bookplate_path(pill_rect.translated(0.0, 1.0)))
        p.restore()

        # Subtle recessed edge outline
        p.setPen(QPen(QColor(0, 0, 0, 95 if dark else 34), 1.0))
        p.drawPath(outer)

        # Hover highlight on inactive tab
        if 0 <= self._hovered_idx < len(self._tab_rects):
            h_key = self._items[self._hovered_idx][0]
            if h_key != self._active_key:
                hr = self._tab_rects[self._hovered_idx]
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 16) if dark else QColor(42, 34, 24, 14))
                p.drawRoundedRect(hr, 7.0, 7.0)

        # Sliding active tab seated cleanly inside the recessed tray
        if self._ind_w > 2.0 and self._tab_rects:
            ir = QRectF(
                self._ind_x,
                self._tab_rects[0].top(),
                self._ind_w,
                self._tab_rects[0].height(),
            )
            ind_path = self._bookplate_path(ir)
            p.setPen(QPen(QColor(pal.border_subtle), 0.9))
            p.fillPath(ind_path, QColor(pal.paper_bg))
            p.drawPath(ind_path)

        # Tab labels
        for i, (key, label) in enumerate(self._items):
            r = self._tab_rects[i]
            is_active = key == self._active_key
            p.setFont(sans_font(10, bold=is_active))
            p.setPen(QColor(pal.ink if is_active else pal.ink_muted))
            if not is_active and i == self._hovered_idx:
                p.setPen(QColor(pal.ink))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)

        p.end()


class ShelfView(QScrollArea):
    """Scrollable shelf with zero chrome — books, hover face-front, drag-and-drop, and '+'."""

    bookClicked = pyqtSignal(object, QRectF)  # (Book, rect_in_ShelfView_coords)
    addBookClicked = pyqtSignal(QRectF)  # rect_in_ShelfView_coords
    renameRequested = pyqtSignal(object, str)
    resizeRequested = pyqtSignal(object, str)
    duplicateRequested = pyqtSignal(object)
    moveToShelfRequested = pyqtSignal(object, str)
    deleteRequested = pyqtSignal(object)
    booksReordered = pyqtSignal(list)  # list[str]
    shelfSwitched = pyqtSignal(str)
    dragStarted = pyqtSignal(object)
    bookHit = pyqtSignal(object)
    bookDropped = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._all_books: list[Book] = []
        self._active_shelf: str = ""
        self._search_query: str = ""
        self._search_visible: bool = False

        self._canvas = _ShelfCanvas(self)
        self.setWidget(self._canvas)

        # Sculpted shelf switcher pill (always visible whenever custom shelves exist)
        self._switcher_pill = _ShelfSwitcherPill(self)
        self._switcher_pill.shelfSelected.connect(self._on_pill_shelf_selected)
        self._switcher_pill.hide()

        # Independent quiet search pill (closing it NEVER affects the switcher pill or menu!)
        self._search_bar = QFrame(self)
        self._search_bar.setObjectName("ShelfSearchBar")
        sb_layout = QHBoxLayout(self._search_bar)
        sb_layout.setContentsMargins(10, 5, 8, 5)
        sb_layout.setSpacing(6)

        self._search_input = QLineEdit(self._search_bar)
        self._search_input.setPlaceholderText(tr("shelf.search_placeholder"))
        self._search_input.setFont(sans_font(11))
        self._search_input.setFixedWidth(190)
        self._search_input.textChanged.connect(self.set_search_query)
        sb_layout.addWidget(self._search_input)

        self._close_search_btn = QPushButton("×", self._search_bar)
        self._close_search_btn.setFixedSize(20, 20)
        self._close_search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_search_btn.clicked.connect(self.close_search)
        sb_layout.addWidget(self._close_search_btn)
        self._search_bar.hide()

        self.apply_theme()

        self._canvas.bookClicked.connect(self._forward_book_click)
        self._canvas.addBookClicked.connect(self._forward_add_click)
        self._canvas.renameRequested.connect(self.renameRequested)
        self._canvas.resizeRequested.connect(self.resizeRequested)
        self._canvas.duplicateRequested.connect(self.duplicateRequested)
        self._canvas.moveToShelfRequested.connect(self.moveToShelfRequested)
        self._canvas.deleteRequested.connect(self.deleteRequested)
        self._canvas.booksReordered.connect(self._on_canvas_reordered)
        self._canvas.dragStarted.connect(self.dragStarted)
        self._canvas.bookHit.connect(self.bookHit)
        self._canvas.bookDropped.connect(self.bookDropped)

    @property
    def active_shelf(self) -> str:
        return self._active_shelf

    def available_shelves(self) -> list[str]:
        names: set[str] = set()
        for b in self._all_books:
            s = str(b.metadata.get("shelf") or "").strip()
            if s:
                names.add(s)
        return sorted(names, key=str.lower)

    def filtered_books(self) -> list[Book]:
        needle = self._search_query.strip().lower()
        out: list[Book] = []
        for b in self._all_books:
            shelf_val = str(b.metadata.get("shelf") or "").strip()
            if self._active_shelf and shelf_val != self._active_shelf:
                continue
            if needle and needle not in b.title.lower():
                continue
            out.append(b)
        return out

    def _on_pill_shelf_selected(self, shelf_name: str) -> None:
        self.set_active_shelf(shelf_name)
        self.shelfSwitched.emit(shelf_name)

    def set_active_shelf(self, shelf_name: str) -> None:
        self._active_shelf = shelf_name.strip()
        self._apply_filter()

    def set_search_query(self, query: str) -> None:
        self._search_query = query
        self._apply_filter()

    def open_search(self) -> None:
        self._search_visible = True
        self._search_input.setPlaceholderText(tr("shelf.search_placeholder"))
        self._search_bar.show()
        self._position_floating_bars()
        self._search_input.setFocus()
        self._search_input.selectAll()

    def close_search(self) -> None:
        self._search_visible = False
        self._search_query = ""
        self._search_input.blockSignals(True)
        self._search_input.clear()
        self._search_input.blockSignals(False)
        self._search_bar.hide()
        self._apply_filter()
        # Return focus cleanly to the bookshelf canvas (never drop window focus)
        self._canvas.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_canvas_reordered(self, visible_ids: list[str]) -> None:
        if not self._active_shelf and not self._search_query.strip():
            self.booksReordered.emit(visible_ids)
            return
        vis_set = set(visible_ids)
        vis_iter = iter(visible_ids)
        merged = [next(vis_iter) if b.id in vis_set else b.id for b in self._all_books]
        self.booksReordered.emit(merged)

    def _position_floating_bars(self) -> None:
        y = 8
        has_pill = self._switcher_pill.isVisible()
        has_search = self._search_bar.isVisible()
        if has_pill and has_search:
            self._search_bar.adjustSize()
            gap = 6
            total_w = self._switcher_pill.width() + gap + self._search_bar.width()
            x0 = max(12, (self.width() - total_w) // 2)
            self._switcher_pill.move(x0, y)
            sy = y + (self._switcher_pill.height() - self._search_bar.height()) // 2
            self._search_bar.move(x0 + self._switcher_pill.width() + gap, sy)
            self._switcher_pill.raise_()
            self._search_bar.raise_()
        elif has_pill:
            x0 = max(12, (self.width() - self._switcher_pill.width()) // 2)
            self._switcher_pill.move(x0, y)
            self._switcher_pill.raise_()
        elif has_search:
            self._search_bar.adjustSize()
            x0 = max(12, (self.width() - self._search_bar.width()) // 2)
            self._search_bar.move(x0, y + 10)
            self._search_bar.raise_()

    def _sync_filter_bar(self) -> None:
        shelves = self.available_shelves()
        if self._active_shelf and self._active_shelf not in shelves:
            self._active_shelf = ""

        if shelves:
            items = [("", tr("shelf.all_shelves")), *((s, s) for s in shelves)]
            self._switcher_pill.set_items(items, self._active_shelf)
            self._switcher_pill.show()
        else:
            self._switcher_pill.hide()

        self._search_bar.setVisible(self._search_visible)
        self._position_floating_bars()

    def _apply_filter(self) -> None:
        self._sync_filter_bar()
        self._canvas.set_books(self.filtered_books())

    def apply_theme(self) -> None:
        pal = current_palette()
        self.setStyleSheet(
            f"""
            QScrollArea {{ background: {pal.studio_bg}; border: none; }}
            QScrollBar:vertical {{
                width: 6px;
                background: transparent;
                margin: 4px 1px;
            }}
            QScrollBar::handle:vertical {{
                background: {pal.scrollbar_handle};
                border-radius: 3px;
                min-height: 28px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {pal.scrollbar_hover};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            """
        )
        self._search_bar.setStyleSheet(
            f"""
            QFrame#ShelfSearchBar {{
                background: {pal.paper_bg};
                border: 1px solid {pal.border_subtle};
                border-radius: 14px;
            }}
            QLineEdit {{
                background: {pal.studio_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 8px;
                padding: 2px 8px;
            }}
            QPushButton {{
                background: transparent;
                color: {pal.ink_muted};
                border: none;
                border-radius: 10px;
            }}
            QPushButton:hover {{ color: {pal.ink}; }}
            """
        )
        self._switcher_pill.update()
        self._canvas.update()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._canvas._relayout()
        self._position_floating_bars()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._canvas._relayout()

    def set_asset_resolver(self, resolver: AssetResolver | None) -> None:
        self._canvas.set_asset_resolver(resolver)

    def set_context_actions_provider(
        self,
        provider: Callable[[], list[tuple[str, Callable[[Book], None]]]] | None,
    ) -> None:
        self._canvas.set_context_actions_provider(provider)

    def set_books(self, books: list[Book]) -> None:
        self._all_books = list(books)
        self._apply_filter()

    def set_hidden_book(self, book_id: str | None) -> None:
        self._canvas.set_hidden_book(book_id)

    def book_rect_in_view(self, book_id: str) -> QRectF:
        r = self._canvas.book_rect(book_id)
        if r.isNull():
            return QRectF()
        top_left = self._canvas.mapTo(self, r.topLeft().toPoint())
        return QRectF(float(top_left.x()), float(top_left.y()), r.width(), r.height())

    def plus_rect_in_view(self) -> QRectF:
        r = self._canvas.plus_rect()
        top_left = self._canvas.mapTo(self, r.topLeft().toPoint())
        return QRectF(float(top_left.x()), float(top_left.y()), r.width(), r.height())

    def _forward_book_click(self, book: Book, canvas_rect: QRectF) -> None:
        tl = self._canvas.mapTo(self, canvas_rect.topLeft().toPoint())
        mapped = QRectF(float(tl.x()), float(tl.y()), canvas_rect.width(), canvas_rect.height())
        self.bookClicked.emit(book, mapped)

    def _forward_add_click(self, canvas_rect: QRectF) -> None:
        tl = self._canvas.mapTo(self, canvas_rect.topLeft().toPoint())
        mapped = QRectF(float(tl.x()), float(tl.y()), canvas_rect.width(), canvas_rect.height())
        self.addBookClicked.emit(mapped)
