"""Direct-manipulation Book Designer: text, shapes, ornaments, foil, ribbon, and undo/redo."""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFontComboBox,
    QFontDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.design import (
    COVER_PRESETS,
    FINISHES,
    MATERIALS,
    ORNAMENTS,
    PATTERNS,
    SHAPE_KINDS,
    AlignKey,
    BookDesign,
    CanvasShapeItem,
    CoverSideDesign,
    ShapeKind,
    SpineDesign,
    TextBoxItem,
    apply_cover_preset,
    design_of,
)
from blinking_cursor.core.i18n import format_shortcut, tr
from blinking_cursor.core.models import BOOK_SIZES, SPINE_STYLES, Book, normalize_book_size
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.book_renderer import (
    draw_back_cover,
    draw_front_cover,
    draw_soft_shadow,
    draw_spine,
    item_rect_in_surface,
)
from blinking_cursor.ui.theme import current_palette, is_dark_theme, sans_font

STUDIO_CANVAS_BG = "#e8e1d4"
PANEL_BG = "#faf7f2"
PANEL_BORDER = "#d4cab8"
TEXT_DARK = "#1f1a15"
TEXT_SUBTLE = "#6b6155"
ACCENT_BLUE = "#2d6cdf"
HANDLE_SIZE = 9.0


class _ColorSwatch(QPushButton):
    """Crisp color swatch button with explicit high-contrast border."""

    def __init__(
        self,
        color_hex: str,
        tooltip: str,
        on_change: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._color = color_hex
        self._on_change = on_change
        self.setToolTip(tooltip)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._refresh()

    def set_color(self, color_hex: str) -> None:
        self._color = color_hex
        self._refresh()

    def _refresh(self) -> None:
        self.setStyleSheet(
            f"QPushButton {{ background: {self._color}; border: 2px solid #9b9081;"
            " border-radius: 6px; padding: 0; }"
            "QPushButton:hover { border: 2px solid #1f1a15; }"
        )

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self)
        if chosen.isValid():
            self._color = chosen.name()
            self._refresh()
            self._on_change(self._color)


class _InteractiveBookCanvas(QWidget):
    """Direct-manipulation canvas for text, ornaments, and shapes on all book sides."""

    selectionChanged = pyqtSignal(object)  # TextBoxItem | CanvasShapeItem | None
    designMutated = pyqtSignal()
    historyCheckpoint = pyqtSignal()

    def __init__(
        self,
        book: Book,
        design: BookDesign,
        repository: BookRepository,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._book = book
        self._design = design
        self._repo = repository
        self._mode: str = "front"

        self._selected_id: str | None = None
        self._editing_id: str | None = None
        self._drag_mode: str | None = None
        self._press_pos = QPointF()
        self._moved_enough = False
        self._orig_geom = (0.0, 0.0, 0.0, 0.0)
        self._orig_font_size = 20
        self._snap_x = False
        self._snap_y = False

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(560, 420)

        self._inline_edit = QPlainTextEdit(self)
        self._inline_edit.setFrameShape(QFrame.Shape.NoFrame)
        self._inline_edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._inline_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._inline_edit.viewport().setAutoFillBackground(False)
        self._inline_edit.hide()
        self._inline_edit.textChanged.connect(self._on_inline_text_changed)
        self._inline_edit.installEventFilter(self)

        self._header_edit = QLineEdit(self)
        self._header_edit.setFrame(False)
        self._header_edit.hide()
        self._header_edit.editingFinished.connect(self._commit_header_edit)

    def set_design_ref(self, design: BookDesign) -> None:
        self._design = design
        self._selected_id = None
        self.commit_inline_edit()
        self.selectionChanged.emit(None)
        self.update()

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        self.commit_inline_edit()
        self._commit_header_edit()
        self._mode = mode
        self._selected_id = None
        self.selectionChanged.emit(None)
        self.update()

    def current_surface_design(self) -> CoverSideDesign | SpineDesign | None:
        if self._mode == "front":
            return self._design.front
        if self._mode == "back":
            return self._design.back
        if self._mode == "spine":
            return self._design.spine
        return None

    def current_text_items(self) -> list[TextBoxItem]:
        s = self.current_surface_design()
        return s.text_items if s is not None else []

    def current_shape_items(self) -> list[CanvasShapeItem]:
        s = self.current_surface_design()
        return s.shape_items if s is not None else []

    def all_current_elements(self) -> list[TextBoxItem | CanvasShapeItem]:
        elems: list[TextBoxItem | CanvasShapeItem] = [
            *self.current_shape_items(),
            *self.current_text_items(),
        ]
        elems.sort(key=lambda it: it.z_index)
        return elems

    def selected_item(self) -> TextBoxItem | CanvasShapeItem | None:
        if self._selected_id is None:
            return None
        for item in self.all_current_elements():
            if item.id == self._selected_id:
                return item
        return None

    def select_item(self, item_id: str | None) -> None:
        if item_id != self._editing_id:
            self.commit_inline_edit()
        self._selected_id = item_id
        self.selectionChanged.emit(self.selected_item())
        self.update()

    def _next_z(self) -> int:
        elems = self.all_current_elements()
        return (max(e.z_index for e in elems) + 1) if elems else 10

    def add_text_item(
        self,
        *,
        text: str = "Text",
        role: str = "",
        font_size: int | None = None,
        start_editing: bool = True,
    ) -> TextBoxItem | None:
        """Drop a new editable text or ornament item onto the current side."""
        if self._mode == "inside":
            return None
        self.commit_inline_edit()
        surface = self.current_surface_design()
        if surface is None:
            return None
        self.historyCheckpoint.emit()
        items = self.current_text_items()
        offset = (len(items) % 4) * 0.06

        if role == "ornament":
            item = TextBoxItem(
                text=text,
                x=0.35,
                y=min(0.76, 0.56 + offset),
                w=0.30,
                h=0.11,
                font_family="Georgia",
                font_size=font_size or 22,
                color=surface.accent_color,
                align="center",
                z_index=self._next_z(),
                role="ornament",
            )
        elif self._mode == "spine":
            item = TextBoxItem(
                text=text,
                x=0.14,
                y=min(0.68, 0.24 + offset),
                w=0.72,
                h=0.28,
                font_family=surface.font_family,
                font_size=font_size or 13,
                color=surface.text_color,
                align="center",
                z_index=self._next_z(),
                role=role,
            )
        else:
            item = TextBoxItem(
                text=text,
                x=0.18,
                y=min(0.72, 0.44 + offset),
                w=0.64,
                h=0.14,
                font_family=surface.font_family,
                font_size=font_size or 16,
                color=surface.text_color,
                align="center",
                z_index=self._next_z(),
                role=role,
            )

        items.append(item)
        self._selected_id = item.id
        self.selectionChanged.emit(item)
        self.designMutated.emit()
        self.update()
        if start_editing and role != "ornament":
            self.start_inline_edit(item)
        return item

    def add_shape_item(self, kind: ShapeKind = "line") -> CanvasShapeItem | None:
        """Drop a draggable, resizable shape or rule onto the current side."""
        if self._mode == "inside":
            return None
        self.commit_inline_edit()
        surface = self.current_surface_design()
        if surface is None:
            return None
        self.historyCheckpoint.emit()
        shapes = self.current_shape_items()
        offset = (len(shapes) % 4) * 0.05

        if kind in ("line", "double_line"):
            w, h = 0.64, 0.04
        elif kind == "circle":
            w, h = 0.28, 0.20
        else:
            w, h = 0.68, 0.24

        shape = CanvasShapeItem(
            kind=kind,
            x=(1.0 - w) / 2.0,
            y=min(0.76, 0.46 + offset),
            w=w,
            h=h,
            color=surface.accent_color,
            z_index=self._next_z(),
        )
        shapes.append(shape)
        self._selected_id = shape.id
        self.selectionChanged.emit(shape)
        self.designMutated.emit()
        self.update()
        return shape

    def shift_selected_layer(self, delta: int) -> None:
        item = self.selected_item()
        if item is None:
            return
        self.historyCheckpoint.emit()
        item.z_index = max(0, item.z_index + delta)
        self.designMutated.emit()
        self.update()

    def delete_selected_item(self) -> bool:
        if self._selected_id is None:
            return False
        self.commit_inline_edit()
        for lst in (self.current_text_items(), self.current_shape_items()):
            for idx, item in enumerate(lst):
                if item.id == self._selected_id:
                    self.historyCheckpoint.emit()
                    lst.pop(idx)
                    self._selected_id = None
                    self.selectionChanged.emit(None)
                    self.designMutated.emit()
                    self.update()
                    return True
        return False

    def surface_rect(self) -> QRectF:
        spec = BOOK_SIZES[normalize_book_size(self._book.size)]
        w, h = float(self.width()), float(self.height())
        if self._mode in ("front", "back"):
            bh = min(h - 52.0, 410.0)
            bw = min(w - 80.0, bh * spec.page_aspect)
            bh = bw / spec.page_aspect
            return QRectF((w - bw) / 2.0, (h - bh) / 2.0, bw, bh)
        if self._mode == "spine":
            bh = min(h - 56.0, 390.0)
            bw = max(56.0, min(96.0, self._book.page_count * 2.5 + 48.0))
            return QRectF((w - bw) / 2.0, (h - bh) / 2.0, bw, bh)
        spread_aspect = spec.page_aspect * 2.0
        sw = min(w - 56.0, (h - 60.0) * spread_aspect)
        sh = sw / spread_aspect
        return QRectF((w - sw) / 2.0, (h - sh) / 2.0, sw, sh)

    def _handles_for_rect(self, r: QRectF) -> dict[str, QRectF]:
        hs = HANDLE_SIZE
        half = hs / 2.0
        return {
            "nw": QRectF(r.left() - half, r.top() - half, hs, hs),
            "ne": QRectF(r.right() - half, r.top() - half, hs, hs),
            "sw": QRectF(r.left() - half, r.bottom() - half, hs, hs),
            "se": QRectF(r.right() - half, r.bottom() - half, hs, hs),
        }

    def start_inline_edit(self, item: TextBoxItem) -> None:
        s = self.surface_rect()
        r = item_rect_in_surface(item, s)
        self._editing_id = item.id

        scale = max(0.38, min(1.6, s.height() / (320.0 if self._mode == "spine" else 360.0)))
        font = QFont(item.font_family)
        font.setPointSizeF(max(9.0, item.font_size * scale))
        font.setBold(item.bold)
        font.setItalic(item.italic)

        ed_w = max(r.width() + 12, 140.0 if self._mode == "spine" else r.width() + 10)
        ed_h = max(r.height() + 10, 38.0)
        ed_x = r.center().x() - ed_w / 2.0
        ed_y = r.center().y() - ed_h / 2.0

        self._inline_edit.blockSignals(True)
        self._inline_edit.setFont(font)
        bg = "rgba(255, 255, 255, 0.14)" if self._mode != "spine" else "rgba(30, 24, 18, 0.84)"
        ink = item.color if self._mode != "spine" else "#faf4ea"
        self._inline_edit.setStyleSheet(
            f"QPlainTextEdit {{ background: {bg}; color: {ink};"
            f" border: 1.5px dashed {ACCENT_BLUE}; border-radius: 4px; padding: 4px; }}"
        )
        self._inline_edit.setPlainText(item.text)
        self._inline_edit.setGeometry(int(ed_x), int(ed_y), int(ed_w), int(ed_h))
        self._inline_edit.show()
        self._inline_edit.raise_()
        self._inline_edit.setFocus()
        self._inline_edit.selectAll()
        self._inline_edit.blockSignals(False)
        self.update()

    def commit_inline_edit(self) -> None:
        if self._editing_id is None:
            return
        self._editing_id = None
        self._inline_edit.hide()
        self.update()

    def _on_inline_text_changed(self) -> None:
        if self._editing_id is None:
            return
        for item in self.current_text_items():
            if item.id == self._editing_id:
                old_text = item.text
                new_text = self._inline_edit.toPlainText()
                item.text = new_text
                # Keep Front and Spine title items synced when editing the book's title
                if item.role == "title" and new_text.strip():
                    other_list = (
                        self._design.spine.text_items
                        if self._mode == "front"
                        else self._design.front.text_items
                    )
                    for other in other_list:
                        if other.role == "title" and other.text.strip() in (
                            old_text.strip(),
                            self._book.title.strip(),
                        ):
                            other.text = new_text
                self.designMutated.emit()
                self.update()
                break

    def _commit_header_edit(self) -> None:
        if not self._header_edit.isVisible():
            return
        self._design.interior.header_text = self._header_edit.text()
        self._design.interior.header_mode = (
            "custom" if self._header_edit.text().strip() else "alternating"
        )
        self._header_edit.hide()
        self.designMutated.emit()
        self.update()

    def eventFilter(self, obj: Any, event: QEvent | None) -> bool:  # noqa: N802
        if (
            obj is self._inline_edit
            and isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
        ):
            self.commit_inline_edit()
            self.setFocus()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        if (
            self._editing_id is None
            and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
            and self.delete_selected_item()
        ):
            return
        if event.key() == Qt.Key.Key_Escape:
            self.commit_inline_edit()
            self.select_item(None)
            return
        super().keyPressEvent(event)

    def _hit_test(self, pos: QPointF) -> tuple[TextBoxItem | CanvasShapeItem | None, str | None]:
        if self._mode == "inside":
            return None, None
        s = self.surface_rect()

        sel = self.selected_item()
        if sel is not None:
            r = item_rect_in_surface(sel, s)
            for h_name, h_rect in self._handles_for_rect(r).items():
                if h_rect.adjusted(-3, -3, 3, 3).contains(pos):
                    return sel, h_name

        for item in reversed(self.all_current_elements()):
            r = item_rect_in_surface(item, s)
            if r.adjusted(-4, -4, 4, 4).contains(pos):
                return item, None
        return None, None

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None or event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()

        if self._mode == "inside":
            s = self.surface_rect()
            hdr_band = QRectF(s.left() + 14, s.top() + 10, s.width() - 28, 34)
            if self._design.interior.show_header and hdr_band.contains(pos):
                self._open_header_inline_edit(hdr_band)
                return
            self._commit_header_edit()
            return

        self.commit_inline_edit()
        item, handle = self._hit_test(pos)
        if item is None:
            self.select_item(None)
            self._drag_mode = None
            return

        self._selected_id = item.id
        self.selectionChanged.emit(item)
        self._press_pos = pos
        self._moved_enough = False
        self._orig_geom = (item.x, item.y, item.w, item.h)
        self._orig_font_size = item.font_size if isinstance(item, TextBoxItem) else 16
        self._drag_mode = handle if handle is not None else "move"
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        pos = event.position()

        if self._drag_mode is not None and self._selected_id is not None:
            item = self.selected_item()
            if item is None:
                return
            if not self._moved_enough:
                if math.hypot(pos.x() - self._press_pos.x(), pos.y() - self._press_pos.y()) < 4.0:
                    return
                self._moved_enough = True
                self.historyCheckpoint.emit()

            s = self.surface_rect()
            dx = (pos.x() - self._press_pos.x()) / max(1.0, s.width())
            dy = (pos.y() - self._press_pos.y()) / max(1.0, s.height())
            ox, oy, ow, oh = self._orig_geom

            self._snap_x = False
            self._snap_y = False

            if self._drag_mode == "move":
                nx = max(0.01, min(0.99 - ow, ox + dx))
                ny = max(0.01, min(0.99 - oh, oy + dy))
                if abs((nx + ow / 2.0) - 0.5) < 0.025:
                    nx = 0.5 - ow / 2.0
                    self._snap_x = True
                if abs((ny + oh / 2.0) - 0.5) < 0.025:
                    ny = 0.5 - oh / 2.0
                    self._snap_y = True
                item.x, item.y = nx, ny
            else:
                nx, ny, nw, nh = ox, oy, ow, oh
                min_w = 0.06
                min_h = 0.025 if isinstance(item, CanvasShapeItem) else 0.06
                if "e" in self._drag_mode:
                    nw = max(min_w, min(0.98 - ox, ow + dx))
                if "s" in self._drag_mode:
                    nh = max(min_h, min(0.98 - oy, oh + dy))
                if "w" in self._drag_mode:
                    new_left = max(0.01, min(ox + ow - min_w, ox + dx))
                    nw = (ox + ow) - new_left
                    nx = new_left
                if "n" in self._drag_mode:
                    new_top = max(0.01, min(oy + oh - min_h, oy + dy))
                    nh = (oy + oh) - new_top
                    ny = new_top

                item.x, item.y, item.w, item.h = nx, ny, nw, nh
                if isinstance(item, TextBoxItem):
                    ratio = max(0.45, min(2.4, nh / max(0.04, oh)))
                    item.font_size = max(8, min(64, int(round(self._orig_font_size * ratio))))
                    self.selectionChanged.emit(item)

            self.designMutated.emit()
            self.update()
            return

        item, handle = self._hit_test(pos)
        if handle in ("nw", "se"):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif handle in ("ne", "sw"):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif item is not None:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None or event.button() != Qt.MouseButton.LeftButton:
            return
        was_move = self._drag_mode == "move"
        moved = self._moved_enough
        self._drag_mode = None
        self._snap_x = False
        self._snap_y = False

        if was_move and not moved:
            item = self.selected_item()
            if isinstance(item, TextBoxItem):
                self.start_inline_edit(item)
        self.update()

    def _open_header_inline_edit(self, band: QRectF) -> None:
        inter = self._design.interior
        self._header_edit.setText(inter.header_text or self._book.title)
        self._header_edit.setFont(QFont(inter.header_font_family, max(9, inter.header_size)))
        self._header_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._header_edit.setStyleSheet(
            f"QLineEdit {{ background: #ffffff; color: {TEXT_DARK};"
            f" border: 1.5px solid {ACCENT_BLUE}; border-radius: 4px; padding: 2px 6px; }}"
        )
        w = min(260, int(band.width() * 0.7))
        self._header_edit.setGeometry(int(band.center().x() - w / 2), int(band.top() + 4), w, 26)
        self._header_edit.show()
        self._header_edit.setFocus()
        self._header_edit.selectAll()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        canvas_bg = current_palette().desk_bg if is_dark_theme() else STUDIO_CANVAS_BG
        p.fillRect(self.rect(), QColor(canvas_bg))

        s = self.surface_rect()
        if self._mode == "front":
            draw_soft_shadow(p, s, radius=6.0, spread=26.0, dx=2.0, dy=14.0, opacity=0.28)
            draw_front_cover(
                p,
                s,
                self._book,
                design=self._design,
                asset_resolver=self._repo.resolve_book_asset,
                show_page_edge=True,
                show_ribbon_peek=True,
                hidden_item_id=self._editing_id,
            )
            self._paint_selection_chrome(p, s)
        elif self._mode == "back":
            draw_soft_shadow(p, s, radius=6.0, spread=26.0, dx=-2.0, dy=14.0, opacity=0.28)
            draw_back_cover(
                p,
                s,
                self._book,
                design=self._design,
                asset_resolver=self._repo.resolve_book_asset,
                hidden_item_id=self._editing_id,
            )
            self._paint_selection_chrome(p, s)
        elif self._mode == "spine":
            draw_spine(
                p,
                s,
                self._book,
                design=self._design,
                lift=10.0,
                hidden_item_id=self._editing_id,
            )
            self._paint_selection_chrome(p, s)
        else:
            self._paint_inside_preview(p, s)

        p.end()

    def _paint_selection_chrome(self, p: QPainter, surface: QRectF) -> None:
        if self._snap_x:
            p.setPen(QPen(QColor(ACCENT_BLUE), 1.0, Qt.PenStyle.DashLine))
            p.drawLine(
                QPointF(surface.center().x(), surface.top()),
                QPointF(surface.center().x(), surface.bottom()),
            )
        if self._snap_y:
            p.setPen(QPen(QColor(ACCENT_BLUE), 1.0, Qt.PenStyle.DashLine))
            p.drawLine(
                QPointF(surface.left(), surface.center().y()),
                QPointF(surface.right(), surface.center().y()),
            )

        sel = self.selected_item()
        if sel is None or sel.id == self._editing_id:
            return

        r = item_rect_in_surface(sel, surface)
        p.setPen(QPen(QColor(ACCENT_BLUE), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)

        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor(ACCENT_BLUE), 1.5))
        for h_rect in self._handles_for_rect(r).values():
            p.drawRoundedRect(h_rect, 2, 2)

    def _paint_inside_preview(self, p: QPainter, s: QRectF) -> None:
        cx = s.center().x()
        sw, sh = s.width(), s.height()
        if sw < 20.0 or sh < 20.0:
            return
        interior = self._design.interior

        draw_soft_shadow(
            p, s.adjusted(-8, -6, 8, 6), radius=6.0, spread=24.0, dx=0.0, dy=12.0, opacity=0.26
        )

        p.setBrush(QColor(self._design.front.bg_color))
        p.setPen(QPen(QColor(0, 0, 0, 42), 1.0))
        p.drawRoundedRect(s.adjusted(-8, -6, 8, 6), 5, 5)

        # Page edge strip on right
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(interior.page_edge_color))
        p.drawRect(QRectF(s.right(), s.top() + 2, 4.0, sh - 4))

        p.setBrush(QColor(interior.paper_color))
        p.setPen(QPen(QColor(190, 178, 160), 1.0))
        p.drawRoundedRect(s, 3, 3)

        left_curve = QLinearGradient(s.left(), 0, cx, 0)
        left_curve.setColorAt(0.0, QColor(42, 32, 22, 12))
        left_curve.setColorAt(0.86, QColor(42, 32, 22, 0))
        left_curve.setColorAt(1.0, QColor(32, 22, 12, 52))
        p.fillRect(QRectF(s.left() + 1, s.top() + 1, sw / 2.0 - 1, sh - 2), left_curve)

        right_curve = QLinearGradient(cx, 0, s.right(), 0)
        right_curve.setColorAt(0.0, QColor(32, 22, 12, 52))
        right_curve.setColorAt(0.14, QColor(42, 32, 22, 0))
        right_curve.setColorAt(1.0, QColor(42, 32, 22, 12))
        p.fillRect(QRectF(cx, s.top() + 1, sw / 2.0 - 1, sh - 2), right_curve)

        pad = {"narrow": 14.0, "classic": 24.0, "generous": 34.0}.get(interior.margin_preset, 24.0)
        left_r = QRectF(s.left() + pad, s.top() + 18, sw / 2.0 - pad - 16, sh - 34)
        right_r = QRectF(cx + 16, s.top() + 18, sw / 2.0 - pad - 16, sh - 34)

        verso_hdr = (
            self._book.title
            if interior.header_mode == "alternating"
            else (interior.header_text.strip() or self._book.title)
        )
        recto_hdr = (
            "Chapter One"
            if interior.header_mode == "alternating"
            else (interior.header_text.strip() or self._book.title)
        )

        for is_left, pr, pnum, hdr_txt in (
            (True, left_r, "2", verso_hdr),
            (False, right_r, "3", recto_hdr),
        ):
            y_cursor = pr.top()
            pos = interior.page_number_position if interior.show_page_numbers else "none"

            if pos in ("top_outer", "top_center"):
                p.setPen(QColor(interior.page_number_color))
                p.setFont(
                    QFont(
                        interior.header_font_family, max(8, int(interior.page_number_size * 0.85))
                    )
                )
                al = (
                    Qt.AlignmentFlag.AlignHCenter
                    if pos == "top_center"
                    else (Qt.AlignmentFlag.AlignLeft if is_left else Qt.AlignmentFlag.AlignRight)
                )
                p.drawText(QRectF(pr.left(), y_cursor, pr.width(), 16), al, pnum)
                y_cursor += 16

            if interior.show_header:
                p.setPen(QColor(interior.header_color))
                p.setFont(
                    QFont(interior.header_font_family, max(8, int(interior.header_size * 0.85)))
                )
                if interior.header_align == "left":
                    hal = Qt.AlignmentFlag.AlignLeft
                elif interior.header_align == "right":
                    hal = Qt.AlignmentFlag.AlignRight
                elif interior.header_align == "center":
                    hal = Qt.AlignmentFlag.AlignHCenter
                else:
                    hal = Qt.AlignmentFlag.AlignLeft if is_left else Qt.AlignmentFlag.AlignRight
                p.drawText(QRectF(pr.left(), y_cursor, pr.width(), 16), hal, hdr_txt)
                y_cursor += 18

            p.setPen(QColor(interior.text_color))
            p.setFont(QFont(interior.font_family, max(8, int(interior.font_size * 0.62))))
            body_r = QRectF(
                pr.left(), y_cursor + 6, pr.width(), max(24.0, pr.bottom() - y_cursor - 24)
            )
            indent = "    " if interior.paragraph_style == "novel" else ""
            sep = "\n" if interior.paragraph_style == "novel" else "\n\n"
            sample = (
                f"{indent}The harbour lights flickered across the water as she opened the book."
                f"{sep}{indent}She turned the first page and listened to the rain on the glass."
                if is_left
                else f"{indent}Every page held a quiet line waiting for the next chapter to unfold."
                f"{sep}{indent}Far down the quay, a lantern swung gently in the wind."
            )
            p.drawText(body_r, Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, sample)

            if pos in ("bottom_outer", "bottom_center"):
                p.setPen(QColor(interior.page_number_color))
                p.setFont(
                    QFont(
                        interior.header_font_family, max(8, int(interior.page_number_size * 0.85))
                    )
                )
                al = (
                    Qt.AlignmentFlag.AlignHCenter
                    if pos == "bottom_center"
                    else (Qt.AlignmentFlag.AlignLeft if is_left else Qt.AlignmentFlag.AlignRight)
                )
                p.drawText(QRectF(pr.left(), pr.bottom() - 16, pr.width(), 16), al, pnum)


class BookDesignerDialog(QDialog):
    """Canvas-first Book Designer with Text, Ornaments, Shapes, Presets, Undo/Redo, and Inside."""

    def __init__(
        self,
        book: Book,
        repository: BookRepository,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._book = book
        self._repo = repository
        self.design = copy.deepcopy(design_of(book))
        self._undo_stack: list[BookDesign] = []
        self._redo_stack: list[BookDesign] = []
        self._syncing_controls = False

        self.setWindowTitle(tr("designer.window_title", title=book.title))
        self.setModal(True)
        self.resize(980, 690)
        self._apply_high_contrast_theme()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top studio bar: Side Switcher + Presets + Undo/Redo + Cancel/Save
        top_bar = QFrame(self)
        top_bar.setObjectName("studioBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(16, 10, 16, 10)
        top_layout.setSpacing(8)

        self._side_buttons: dict[str, QPushButton] = {}
        for key, label_key in (
            ("front", "designer.side.front"),
            ("back", "designer.side.back"),
            ("spine", "designer.side.spine"),
            ("inside", "designer.side.inside"),
        ):
            btn = QPushButton(tr(label_key), top_bar)
            btn.setCheckable(True)
            btn.setObjectName("segBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self.set_side(k))
            self._side_buttons[key] = btn
            top_layout.addWidget(btn)

        top_layout.addSpacing(10)
        self._preset_cb = QComboBox(top_bar)
        self._preset_cb.addItem(tr("designer.presets"))
        self._preset_cb.addItems(list(COVER_PRESETS))
        self._preset_cb.currentTextChanged.connect(self._on_preset_selected)
        top_layout.addWidget(self._preset_cb)

        top_layout.addStretch(1)

        self._undo_btn = QPushButton("↶", top_bar)
        self._undo_btn.setToolTip(f"{tr('designer.undo_tooltip')} ({format_shortcut('Ctrl+Z')})")
        self._undo_btn.setFixedWidth(34)
        self._undo_btn.clicked.connect(self.undo)
        top_layout.addWidget(self._undo_btn)

        self._redo_btn = QPushButton("↷", top_bar)
        self._redo_btn.setToolTip(
            f"{tr('designer.redo_tooltip')} ({format_shortcut('Ctrl+Shift+Z')})"
        )
        self._redo_btn.setFixedWidth(34)
        self._redo_btn.clicked.connect(self.redo)
        top_layout.addWidget(self._redo_btn)

        top_layout.addSpacing(8)

        cancel_btn = QPushButton(tr("app.cancel"), top_bar)
        cancel_btn.setObjectName("secondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        top_layout.addWidget(cancel_btn)

        save_btn = QPushButton(tr("app.save"), top_bar)
        save_btn.setObjectName("primaryBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._on_save)
        top_layout.addWidget(save_btn)

        root.addWidget(top_bar)

        # Center interactive canvas
        self.canvas = _InteractiveBookCanvas(book, self.design, repository, self)
        self.canvas.selectionChanged.connect(self._on_selection_changed)
        self.canvas.historyCheckpoint.connect(self.push_undo)
        root.addWidget(self.canvas, 1)

        # Contextual bottom tool dock
        dock = QFrame(self)
        dock.setObjectName("toolDock")
        dock_layout = QHBoxLayout(dock)
        dock_layout.setContentsMargins(14, 10, 14, 10)
        dock_layout.setSpacing(8)

        # Quick element add icon buttons (T = Text, ◇ = Ornament, □ = Shape)
        self.add_text_btn = QPushButton("T", dock)
        self.add_text_btn.setObjectName("addTextBtn")
        self.add_text_btn.setToolTip(tr("designer.add_text_tooltip"))
        self.add_text_btn.setFixedSize(34, 30)
        self.add_text_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_text_btn.clicked.connect(
            lambda: self.canvas.add_text_item(text=tr("designer.default_text"), start_editing=True)
        )
        dock_layout.addWidget(self.add_text_btn)

        self.add_ornament_btn = QPushButton("❦", dock)
        self.add_ornament_btn.setObjectName("toolIconBtn")
        self.add_ornament_btn.setToolTip(tr("designer.add_ornament_tooltip"))
        self.add_ornament_btn.setFixedSize(34, 30)
        self.add_ornament_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_ornament_btn.clicked.connect(self._show_ornament_menu)
        dock_layout.addWidget(self.add_ornament_btn)

        self.add_shape_btn = QPushButton("□", dock)
        self.add_shape_btn.setObjectName("toolIconBtn")
        self.add_shape_btn.setToolTip(tr("designer.add_shape_tooltip"))
        self.add_shape_btn.setFixedSize(34, 30)
        self.add_shape_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_shape_btn.clicked.connect(self._show_shape_menu)
        dock_layout.addWidget(self.add_shape_btn)

        self._dock_stack = QStackedWidget(dock)
        self._surface_bar = self._build_surface_bar()
        self._text_bar = self._build_text_bar()
        self._shape_bar = self._build_shape_bar()
        self._inside_bar = self._build_inside_bar()

        self._dock_stack.addWidget(self._surface_bar)
        self._dock_stack.addWidget(self._text_bar)
        self._dock_stack.addWidget(self._shape_bar)
        self._dock_stack.addWidget(self._inside_bar)
        dock_layout.addWidget(self._dock_stack, 1)

        root.addWidget(dock)

        # Undo / Redo keyboard shortcuts
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo)

        self.set_side("front")
        self._refresh_undo_buttons()

    def push_undo(self) -> None:
        self._undo_stack.append(copy.deepcopy(self.design))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._refresh_undo_buttons()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self.design))
        self.design = self._undo_stack.pop()
        self.canvas.set_design_ref(self.design)
        self._sync_surface_bar()
        self._refresh_undo_buttons()

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self.design))
        self.design = self._redo_stack.pop()
        self.canvas.set_design_ref(self.design)
        self._sync_surface_bar()
        self._refresh_undo_buttons()

    def _refresh_undo_buttons(self) -> None:
        self._undo_btn.setEnabled(bool(self._undo_stack))
        self._redo_btn.setEnabled(bool(self._redo_stack))

    def _show_ornament_menu(self) -> None:
        menu = QMenu(self)
        for glyph in ORNAMENTS:
            act = menu.addAction(glyph)
            act.triggered.connect(
                lambda _c=False, g=glyph: self.canvas.add_text_item(
                    text=g, role="ornament", font_size=24, start_editing=False
                )
            )
        menu.exec(self.add_ornament_btn.mapToGlobal(self.add_ornament_btn.rect().topLeft()))

    def _show_shape_menu(self) -> None:
        menu = QMenu(self)
        for kind in SHAPE_KINDS:
            act = menu.addAction(tr(f"designer.shape.{kind}"))
            act.triggered.connect(lambda _c=False, k=kind: self.canvas.add_shape_item(k))
        menu.exec(self.add_shape_btn.mapToGlobal(self.add_shape_btn.rect().topLeft()))

    def _on_preset_selected(self, name: str) -> None:
        if name not in COVER_PRESETS:
            return
        self.push_undo()
        apply_cover_preset(self.design, name, self._book.title)
        self.canvas.select_item(None)
        self._sync_surface_bar()
        self.canvas.update()
        self._preset_cb.blockSignals(True)
        self._preset_cb.setCurrentIndex(0)
        self._preset_cb.blockSignals(False)

    def _apply_high_contrast_theme(self) -> None:
        dark = is_dark_theme()
        pal = current_palette()
        panel_bg = pal.paper_bg if dark else PANEL_BG
        panel_border = pal.border_subtle if dark else PANEL_BORDER
        text_dark = pal.ink if dark else TEXT_DARK
        text_subtle = pal.ink_muted if dark else TEXT_SUBTLE
        btn_bg = pal.surface_elevated if dark else "#efe9dc"
        btn_hover = pal.selection_bg if dark else "#e5dccb"
        input_bg = pal.studio_bg if dark else "#ffffff"
        self.setStyleSheet(
            f"""
            QDialog, QWidget {{
                color: {text_dark};
                font-family: "Helvetica Neue", "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif;
                font-size: 12px;
            }}
            QFrame#studioBar {{
                background: {panel_bg};
                border-bottom: 1px solid {panel_border};
            }}
            QFrame#toolDock {{
                background: {panel_bg};
                border-top: 1px solid {panel_border};
            }}
            QLabel {{
                color: {text_subtle};
                background: transparent;
            }}
            QCheckBox {{
                color: {text_dark};
                spacing: 6px;
                background: transparent;
            }}
            QCheckBox::indicator {{
                width: 15px;
                height: 15px;
                border: 1.5px solid {panel_border};
                border-radius: 4px;
                background: {input_bg};
            }}
            QCheckBox::indicator:checked {{
                background: {text_dark};
                border-color: {text_dark};
            }}
            QPushButton {{
                background: {btn_bg};
                color: {text_dark};
                border: 1px solid {panel_border};
                border-radius: 6px;
                padding: 4px 10px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background: {btn_hover};
                border-color: {text_subtle};
            }}
            QPushButton:disabled {{
                color: {text_subtle};
            }}
            QPushButton:checked {{
                background: {text_dark};
                color: {panel_bg};
                border-color: {text_dark};
            }}
            QPushButton#segBtn {{
                background: transparent;
                color: {text_subtle};
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 6px 14px;
            }}
            QPushButton#segBtn:hover {{
                color: {text_dark};
                background: {btn_bg};
            }}
            QPushButton#segBtn:checked {{
                background: {text_dark};
                color: {panel_bg};
                border-color: {text_dark};
            }}
            QPushButton#addTextBtn {{
                background: {text_dark};
                color: {panel_bg};
                border: none;
                border-radius: 6px;
                font-family: "Georgia";
                font-size: 15px;
                font-weight: 700;
                padding: 0;
            }}
            QPushButton#toolIconBtn {{
                background: {btn_bg};
                color: {text_dark};
                border: 1px solid {panel_border};
                border-radius: 6px;
                font-size: 14px;
                padding: 0;
            }}
            QPushButton#primaryBtn {{
                background: {text_dark};
                color: {panel_bg};
                border: none;
                border-radius: 6px;
                padding: 6px 18px;
            }}
            QPushButton#secondaryBtn {{
                background: transparent;
                color: {text_dark};
                border: 1px solid {panel_border};
                border-radius: 6px;
                padding: 6px 14px;
            }}
            QPushButton#dangerBtn {{
                background: transparent;
                color: #d96b60;
                border: 1px solid #8a4b45;
                border-radius: 6px;
                padding: 4px 10px;
            }}
            QComboBox, QFontComboBox, QSpinBox, QDoubleSpinBox {{
                background: {input_bg};
                color: {text_dark};
                border: 1px solid {panel_border};
                border-radius: 6px;
                padding: 3px 7px;
                min-height: 22px;
            }}
            QComboBox QAbstractItemView, QFontComboBox QAbstractItemView {{
                background: {input_bg};
                color: {text_dark};
                selection-background-color: {btn_hover};
                selection-color: {text_dark};
            }}
            """
        )

    def _build_surface_bar(self) -> QWidget:
        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        row.addWidget(QLabel(tr("designer.color"), bar))
        self._surf_bg = _ColorSwatch(
            "#2c7a76", tr("designer.bg_color_tooltip"), self._on_surface_bg, bar
        )
        row.addWidget(self._surf_bg)

        row.addWidget(QLabel(tr("designer.accent"), bar))
        self._surf_accent = _ColorSwatch(
            "#f5f1e8", tr("designer.accent_color_tooltip"), self._on_surface_accent, bar
        )
        row.addWidget(self._surf_accent)

        self._surf_material = QComboBox(bar)
        self._surf_material.addItems(list(MATERIALS))
        self._surf_material.currentTextChanged.connect(self._on_surface_material)
        row.addWidget(self._surf_material)

        self._surf_pattern = QComboBox(bar)
        self._surf_pattern.addItems(list(PATTERNS))
        self._surf_pattern.currentTextChanged.connect(self._on_surface_pattern)
        row.addWidget(self._surf_pattern)

        # Spine-only controls (Style, Raised Hubs, Ribbon Color, Headband Color)
        self._spine_style_cb = QComboBox(bar)
        self._spine_style_cb.addItems(list(SPINE_STYLES))
        self._spine_style_cb.currentTextChanged.connect(self._on_spine_style)
        row.addWidget(self._spine_style_cb)

        self._raised_bands_cb = QCheckBox(tr("designer.hubs"), bar)
        self._raised_bands_cb.toggled.connect(self._on_raised_bands)
        row.addWidget(self._raised_bands_cb)

        self._ribbon_lbl = QLabel(tr("designer.ribbon"), bar)
        row.addWidget(self._ribbon_lbl)
        self._ribbon_swatch = _ColorSwatch(
            self.design.spine.ribbon_color,
            tr("designer.ribbon_color_tooltip"),
            self._on_ribbon_color,
            bar,
        )
        row.addWidget(self._ribbon_swatch)

        # Front/Back-only controls (Artwork + Frame)
        self._img_btn = QPushButton(tr("designer.image"), bar)
        self._img_btn.clicked.connect(self._on_choose_image)
        row.addWidget(self._img_btn)

        self._img_fit_cb = QComboBox(bar)
        self._img_fit_cb.addItems(["framed", "cover", "top"])
        self._img_fit_cb.currentTextChanged.connect(self._on_image_fit)
        row.addWidget(self._img_fit_cb)

        self._img_clear_btn = QPushButton("×", bar)
        self._img_clear_btn.setFixedWidth(26)
        self._img_clear_btn.clicked.connect(self._on_clear_image)
        row.addWidget(self._img_clear_btn)

        self._frame_cb = QCheckBox(tr("designer.frame"), bar)
        self._frame_cb.toggled.connect(self._on_frame_toggled)
        row.addWidget(self._frame_cb)

        row.addStretch(1)
        return bar

    def _build_text_bar(self) -> QWidget:
        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self._txt_font = QFontComboBox(bar)
        self._txt_font.setEditable(True)
        self._txt_font.setMinimumWidth(145)
        self._txt_font.setMaxVisibleItems(18)
        self._txt_font.currentFontChanged.connect(
            lambda f: self._mutate_selected("font_family", f.family())
        )
        row.addWidget(self._txt_font)

        txt_font_dlg_btn = QPushButton("Aa…", bar)
        txt_font_dlg_btn.setToolTip(tr("designer.browse_fonts"))
        txt_font_dlg_btn.setFixedWidth(36)
        txt_font_dlg_btn.clicked.connect(self._pick_selected_text_font)
        row.addWidget(txt_font_dlg_btn)

        self._txt_size = QSpinBox(bar)
        self._txt_size.setRange(8, 72)
        self._txt_size.setSuffix(" px")
        self._txt_size.valueChanged.connect(lambda v: self._mutate_selected("font_size", v))
        row.addWidget(self._txt_size)

        self._txt_color = _ColorSwatch(
            "#faf4ea",
            tr("designer.text_color_tooltip"),
            lambda c: self._mutate_selected("color", c),
            bar,
        )
        row.addWidget(self._txt_color)

        self._txt_finish = QComboBox(bar)
        self._txt_finish.addItems(list(FINISHES))
        self._txt_finish.currentTextChanged.connect(lambda v: self._mutate_selected("finish", v))
        row.addWidget(self._txt_finish)

        self._txt_bold = QPushButton("B", bar)
        self._txt_bold.setCheckable(True)
        self._txt_bold.setFixedWidth(28)
        self._txt_bold.setFont(sans_font(12, medium=True))
        self._txt_bold.toggled.connect(lambda v: self._mutate_selected("bold", v))
        row.addWidget(self._txt_bold)

        self._txt_italic = QPushButton("I", bar)
        self._txt_italic.setCheckable(True)
        self._txt_italic.setFixedWidth(28)
        self._txt_italic.toggled.connect(lambda v: self._mutate_selected("italic", v))
        row.addWidget(self._txt_italic)

        self._txt_align_btns: dict[AlignKey, QPushButton] = {}
        for key, lbl in (("left", "L"), ("center", "C"), ("right", "R")):
            ab = QPushButton(lbl, bar)
            ab.setCheckable(True)
            ab.setFixedWidth(26)
            ab.clicked.connect(lambda _c=False, k=key: self._set_selected_align(k))
            self._txt_align_btns[key] = ab
            row.addWidget(ab)

        self._txt_rot = QSpinBox(bar)
        self._txt_rot.setRange(-180, 180)
        self._txt_rot.setSuffix("°")
        self._txt_rot.setFixedWidth(64)
        self._txt_rot.valueChanged.connect(lambda v: self._mutate_selected("rotation", float(v)))
        row.addWidget(self._txt_rot)

        fwd_btn = QPushButton("↑", bar)
        fwd_btn.setToolTip(tr("designer.bring_forward"))
        fwd_btn.setFixedWidth(26)
        fwd_btn.clicked.connect(lambda: self.canvas.shift_selected_layer(2))
        row.addWidget(fwd_btn)

        back_btn = QPushButton("↓", bar)
        back_btn.setToolTip(tr("designer.send_backward"))
        back_btn.setFixedWidth(26)
        back_btn.clicked.connect(lambda: self.canvas.shift_selected_layer(-2))
        row.addWidget(back_btn)

        row.addStretch(1)

        del_btn = QPushButton(tr("app.delete"), bar)
        del_btn.setObjectName("dangerBtn")
        del_btn.clicked.connect(self.canvas.delete_selected_item)
        row.addWidget(del_btn)
        return bar

    def _build_shape_bar(self) -> QWidget:
        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        row.addWidget(QLabel(tr("designer.color"), bar))
        self._shp_color = _ColorSwatch(
            "#ecd391",
            tr("designer.shape_color_tooltip"),
            lambda c: self._mutate_selected("color", c),
            bar,
        )
        row.addWidget(self._shp_color)

        row.addWidget(QLabel(tr("designer.opacity"), bar))
        self._shp_opacity = QSpinBox(bar)
        self._shp_opacity.setRange(10, 100)
        self._shp_opacity.setSuffix("%")
        self._shp_opacity.valueChanged.connect(
            lambda v: self._mutate_selected("opacity", v / 100.0)
        )
        row.addWidget(self._shp_opacity)

        row.addWidget(QLabel(tr("designer.rotate"), bar))
        self._shp_rot = QSpinBox(bar)
        self._shp_rot.setRange(-180, 180)
        self._shp_rot.setSuffix("°")
        self._shp_rot.valueChanged.connect(lambda v: self._mutate_selected("rotation", float(v)))
        row.addWidget(self._shp_rot)

        fwd_btn = QPushButton("↑", bar)
        fwd_btn.setToolTip(tr("designer.bring_forward"))
        fwd_btn.setFixedWidth(28)
        fwd_btn.clicked.connect(lambda: self.canvas.shift_selected_layer(2))
        row.addWidget(fwd_btn)

        back_btn = QPushButton("↓", bar)
        back_btn.setToolTip(tr("designer.send_backward"))
        back_btn.setFixedWidth(28)
        back_btn.clicked.connect(lambda: self.canvas.shift_selected_layer(-2))
        row.addWidget(back_btn)

        row.addStretch(1)

        del_btn = QPushButton(tr("app.delete"), bar)
        del_btn.setObjectName("dangerBtn")
        del_btn.clicked.connect(self.canvas.delete_selected_item)
        row.addWidget(del_btn)
        return bar

    def _build_inside_bar(self) -> QWidget:
        bar = QWidget(self)
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        inter = self.design.interior

        row1 = QHBoxLayout()
        row1.setSpacing(7)
        row1.addWidget(QLabel(tr("designer.paper"), bar))
        row1.addWidget(
            _ColorSwatch(
                inter.paper_color,
                tr("designer.paper_color_tooltip"),
                self._on_inside_paper,
                bar,
            )
        )
        row1.addWidget(QLabel(tr("designer.ink"), bar))
        row1.addWidget(
            _ColorSwatch(
                inter.text_color,
                tr("designer.text_color_tooltip"),
                self._on_inside_ink,
                bar,
            )
        )
        row1.addWidget(QLabel(tr("designer.edge"), bar))
        row1.addWidget(
            _ColorSwatch(
                inter.page_edge_color,
                tr("designer.edge_color_tooltip"),
                lambda c: self._set_inside("page_edge_color", c),
                bar,
            )
        )

        self._inside_font_cb = QFontComboBox(bar)
        self._inside_font_cb.setEditable(True)
        self._inside_font_cb.setMinimumWidth(155)
        self._inside_font_cb.setMaxVisibleItems(18)
        self._inside_font_cb.setCurrentFont(QFont(inter.font_family))
        self._inside_font_cb.currentFontChanged.connect(
            lambda f: self._set_inside("font_family", f.family())
        )
        row1.addWidget(self._inside_font_cb)

        inside_font_btn = QPushButton("Aa…", bar)
        inside_font_btn.setToolTip(tr("designer.browse_fonts"))
        inside_font_btn.setFixedWidth(36)
        inside_font_btn.clicked.connect(self._pick_inside_font)
        row1.addWidget(inside_font_btn)

        self._inside_size_sb = QSpinBox(bar)
        self._inside_size_sb.setRange(8, 36)
        self._inside_size_sb.setSuffix(" px")
        self._inside_size_sb.setValue(inter.font_size)
        self._inside_size_sb.valueChanged.connect(lambda v: self._set_inside("font_size", v))
        row1.addWidget(self._inside_size_sb)

        lead_sb = QDoubleSpinBox(bar)
        lead_sb.setRange(1.2, 2.1)
        lead_sb.setSingleStep(0.05)
        lead_sb.setDecimals(2)
        lead_sb.setValue(inter.line_height)
        lead_sb.setToolTip(tr("designer.line_spacing_tooltip"))
        lead_sb.valueChanged.connect(lambda v: self._set_inside("line_height", float(v)))
        row1.addWidget(lead_sb)

        margin_cb = QComboBox(bar)
        margin_cb.addItems(["narrow", "classic", "generous"])
        margin_cb.setCurrentText(inter.margin_preset)
        margin_cb.currentTextChanged.connect(lambda v: self._set_inside("margin_preset", v))
        row1.addWidget(margin_cb)

        para_cb = QComboBox(bar)
        para_cb.addItems(["novel", "modern"])
        para_cb.setCurrentText(inter.paragraph_style)
        para_cb.currentTextChanged.connect(lambda v: self._set_inside("paragraph_style", v))
        row1.addWidget(para_cb)

        row1.addStretch(1)
        outer.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(7)
        hdr_cb = QCheckBox(tr("designer.headers"), bar)
        hdr_cb.setChecked(inter.show_header)
        hdr_cb.toggled.connect(lambda v: self._set_inside("show_header", v))
        row2.addWidget(hdr_cb)

        h_mode = QComboBox(bar)
        h_mode.addItems(["alternating", "custom"])
        h_mode.setCurrentText(inter.header_mode)
        h_mode.currentTextChanged.connect(lambda v: self._set_inside("header_mode", v))
        row2.addWidget(h_mode)

        h_align = QComboBox(bar)
        h_align.addItems(["mirror", "center", "left", "right"])
        h_align.setCurrentText(inter.header_align)
        h_align.currentTextChanged.connect(lambda v: self._set_inside("header_align", v))
        row2.addWidget(h_align)

        self._inside_hdr_font_cb = QFontComboBox(bar)
        self._inside_hdr_font_cb.setEditable(True)
        self._inside_hdr_font_cb.setMinimumWidth(130)
        self._inside_hdr_font_cb.setMaxVisibleItems(18)
        self._inside_hdr_font_cb.setCurrentFont(QFont(inter.header_font_family))
        self._inside_hdr_font_cb.setToolTip(tr("designer.header_font_tooltip"))
        self._inside_hdr_font_cb.currentFontChanged.connect(
            lambda f: self._set_inside("header_font_family", f.family())
        )
        row2.addWidget(self._inside_hdr_font_cb)

        row2.addWidget(
            _ColorSwatch(
                inter.header_color,
                tr("designer.header_color_tooltip"),
                lambda c: self._set_inside("header_color", c),
                bar,
            )
        )

        row2.addSpacing(8)
        row2.addWidget(QLabel(tr("designer.numbers"), bar))
        num_pos = QComboBox(bar)
        num_pos.addItems(["bottom_outer", "bottom_center", "top_outer", "top_center", "none"])
        num_pos.setCurrentText(inter.page_number_position if inter.show_page_numbers else "none")

        def _on_num_pos(v: str) -> None:
            inter.show_page_numbers = v != "none"
            inter.page_number_position = v  # type: ignore[assignment]
            self.canvas.update()

        num_pos.currentTextChanged.connect(_on_num_pos)
        row2.addWidget(num_pos)

        roman_cb = QCheckBox(tr("designer.roman_front"), bar)
        roman_cb.setChecked(inter.front_matter_roman)
        roman_cb.toggled.connect(lambda v: self._set_inside("front_matter_roman", v))
        row2.addWidget(roman_cb)

        grain_cb = QCheckBox(tr("designer.grain"), bar)
        grain_cb.setChecked(inter.paper_texture)
        grain_cb.toggled.connect(lambda v: self._set_inside("paper_texture", v))
        row2.addWidget(grain_cb)

        row2.addStretch(1)
        outer.addLayout(row2)
        return bar

    def set_side(self, mode: str) -> None:
        for k, btn in self._side_buttons.items():
            btn.setChecked(k == mode)
        self.canvas.set_mode(mode)
        is_cover_side = mode != "inside"
        self.add_text_btn.setVisible(is_cover_side)
        self.add_ornament_btn.setVisible(is_cover_side)
        self.add_shape_btn.setVisible(is_cover_side)
        if not is_cover_side:
            self._dock_stack.setCurrentWidget(self._inside_bar)
        else:
            self._sync_surface_bar()
            self._dock_stack.setCurrentWidget(self._surface_bar)

    def _sync_surface_bar(self) -> None:
        surface = self.canvas.current_surface_design()
        if surface is None:
            return
        self._syncing_controls = True
        self._surf_bg.set_color(surface.bg_color)
        self._surf_accent.set_color(surface.accent_color)
        self._surf_material.setCurrentText(surface.material)
        self._surf_pattern.setCurrentText(surface.pattern)

        is_spine = isinstance(surface, SpineDesign)
        self._spine_style_cb.setVisible(is_spine)
        self._raised_bands_cb.setVisible(is_spine)
        self._ribbon_lbl.setVisible(is_spine)
        self._ribbon_swatch.setVisible(is_spine)
        self._img_btn.setVisible(not is_spine)
        self._img_fit_cb.setVisible(not is_spine)
        self._img_clear_btn.setVisible(not is_spine)
        self._frame_cb.setVisible(not is_spine)

        if is_spine:
            self._spine_style_cb.setCurrentText(surface.style)
            self._raised_bands_cb.setChecked(surface.raised_bands)
            self._ribbon_swatch.set_color(surface.ribbon_color)
        else:
            self._img_fit_cb.setCurrentText(surface.image_fit)
            self._frame_cb.setChecked(surface.show_frame)
        self._syncing_controls = False

    def _on_selection_changed(self, item: TextBoxItem | CanvasShapeItem | None) -> None:
        if self.canvas.mode == "inside":
            return
        if item is None:
            self._sync_surface_bar()
            self._dock_stack.setCurrentWidget(self._surface_bar)
            return

        self._syncing_controls = True
        if isinstance(item, TextBoxItem):
            self._txt_font.setCurrentFont(QFont(item.font_family))
            self._txt_size.setValue(item.font_size)
            self._txt_color.set_color(item.color)
            self._txt_finish.setCurrentText(item.finish)
            self._txt_bold.setChecked(item.bold)
            self._txt_italic.setChecked(item.italic)
            self._txt_rot.setValue(int(round(item.rotation)))
            for k, btn in self._txt_align_btns.items():
                btn.setChecked(k == item.align)
            self._dock_stack.setCurrentWidget(self._text_bar)
        else:
            self._shp_color.set_color(item.color)
            self._shp_opacity.setValue(int(round(item.opacity * 100)))
            self._shp_rot.setValue(int(round(item.rotation)))
            self._dock_stack.setCurrentWidget(self._shape_bar)
        self._syncing_controls = False

    def _mutate_selected(self, attr: str, value: Any) -> None:
        if self._syncing_controls:
            return
        item = self.canvas.selected_item()
        if item is None:
            return
        self.push_undo()
        setattr(item, attr, value)
        self.canvas.update()

    def _set_selected_align(self, align: AlignKey) -> None:
        for k, btn in self._txt_align_btns.items():
            btn.setChecked(k == align)
        self._mutate_selected("align", align)

    def _on_surface_bg(self, color: str) -> None:
        s = self.canvas.current_surface_design()
        if s is not None:
            self.push_undo()
            s.bg_color = color
            self.canvas.update()

    def _on_surface_accent(self, color: str) -> None:
        s = self.canvas.current_surface_design()
        if s is not None:
            self.push_undo()
            s.accent_color = color
            self.canvas.update()

    def _on_surface_material(self, value: str) -> None:
        if self._syncing_controls:
            return
        s = self.canvas.current_surface_design()
        if s is not None:
            self.push_undo()
            s.material = value  # type: ignore[assignment]
            self.canvas.update()

    def _on_surface_pattern(self, value: str) -> None:
        if self._syncing_controls:
            return
        s = self.canvas.current_surface_design()
        if s is not None:
            self.push_undo()
            s.pattern = value  # type: ignore[assignment]
            self.canvas.update()

    def _on_spine_style(self, value: str) -> None:
        if self._syncing_controls:
            return
        self.push_undo()
        self.design.spine.style = value  # type: ignore[assignment]
        self.canvas.update()

    def _on_raised_bands(self, checked: bool) -> None:
        if self._syncing_controls:
            return
        self.push_undo()
        self.design.spine.raised_bands = checked
        self.canvas.update()

    def _on_ribbon_color(self, color: str) -> None:
        self.push_undo()
        self.design.spine.ribbon_color = color
        self.canvas.update()

    def _on_choose_image(self) -> None:
        s = self.canvas.current_surface_design()
        if not isinstance(s, CoverSideDesign):
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("designer.choose_image_title"),
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not file_path:
            return
        self.push_undo()
        stem = "back" if self.canvas.mode == "back" else "front"
        s.image_path = self._repo.import_book_asset(self._book, Path(file_path), stem)
        self.canvas.update()

    def _on_image_fit(self, value: str) -> None:
        if self._syncing_controls:
            return
        s = self.canvas.current_surface_design()
        if isinstance(s, CoverSideDesign):
            self.push_undo()
            s.image_fit = value  # type: ignore[assignment]
            self.canvas.update()

    def _on_clear_image(self) -> None:
        s = self.canvas.current_surface_design()
        if isinstance(s, CoverSideDesign):
            self.push_undo()
            s.image_path = ""
            self.canvas.update()

    def _on_frame_toggled(self, checked: bool) -> None:
        if self._syncing_controls:
            return
        s = self.canvas.current_surface_design()
        if isinstance(s, CoverSideDesign):
            self.push_undo()
            s.show_frame = checked
            self.canvas.update()

    def _on_inside_paper(self, color: str) -> None:
        self.push_undo()
        self.design.interior.paper_color = color
        self.canvas.update()

    def _on_inside_ink(self, color: str) -> None:
        self.push_undo()
        self.design.interior.text_color = color
        self.canvas.update()

    def _pick_selected_text_font(self) -> None:
        item = self.canvas.selected_item()
        if not isinstance(item, TextBoxItem):
            return
        initial = QFont(item.font_family, item.font_size)
        initial.setBold(item.bold)
        initial.setItalic(item.italic)
        chosen, ok = QFontDialog.getFont(initial, self, tr("designer.browse_fonts"))
        if ok:
            self.push_undo()
            self._syncing_controls = True
            item.font_family = chosen.family()
            item.font_size = max(8, min(72, chosen.pointSize() if chosen.pointSize() > 0 else 16))
            item.bold = chosen.bold()
            item.italic = chosen.italic()
            self._txt_font.setCurrentFont(QFont(item.font_family))
            self._txt_size.setValue(item.font_size)
            self._txt_bold.setChecked(item.bold)
            self._txt_italic.setChecked(item.italic)
            self._syncing_controls = False
            self.canvas.update()

    def _pick_inside_font(self) -> None:
        inter = self.design.interior
        initial = QFont(inter.font_family, inter.font_size)
        chosen, ok = QFontDialog.getFont(initial, self, tr("designer.browse_fonts"))
        if ok:
            self.push_undo()
            self._syncing_controls = True
            inter.font_family = chosen.family()
            pt = chosen.pointSize() if chosen.pointSize() > 0 else inter.font_size
            inter.font_size = max(8, min(36, pt))
            self._inside_font_cb.setCurrentFont(QFont(inter.font_family))
            self._inside_size_sb.setValue(inter.font_size)
            self._syncing_controls = False
            self.canvas.update()

    def _set_inside(self, attr: str, value: Any) -> None:
        if self._syncing_controls:
            return
        self.push_undo()
        setattr(self.design.interior, attr, value)
        self.canvas.update()

    def _on_save(self) -> None:
        self.canvas.commit_inline_edit()
        self.canvas._commit_header_edit()
        self.accept()
