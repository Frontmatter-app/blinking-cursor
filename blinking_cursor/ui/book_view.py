"""Open two-page hardcover spread with flipping pages, paper curvature, and ribbon marker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.design import BookDesign, InteriorDesign, design_of
from blinking_cursor.core.events import EventBus
from blinking_cursor.core.i18n import format_shortcut, tr
from blinking_cursor.core.models import BOOK_SIZES, Book, Page, normalize_book_size
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.book_renderer import draw_soft_shadow
from blinking_cursor.ui.page_editor import PageEditor
from blinking_cursor.ui.theme import (
    INK,
    INK_MUTED,
    PAPER_BG,
    current_palette,
    is_dark_theme,
    sans_font,
    serif_font,
)

# Classic hardcover two-page spread aspect ratio (each page ~0.73:1, spread ~1.46:1)
SPREAD_ASPECT = 1.46

# Warm archival index-card paper tint for non-exportable back-of-book note spreads
NOTE_PAPER_BG = "#f6f0e1"


@dataclass
class NoteSpreadSession:
    """Generic in-book non-exportable notebook section displayed inside BookView spreads."""

    section_key: str
    section_label: str
    accent_color: str
    contents: list[str]
    on_save: Callable[[int, str], None]
    on_create: Callable[[], str]
    on_delete: Callable[[int], bool]
    on_changed: Callable[[], None] | None = None


@dataclass
class ReferenceCardSession:
    """Side-by-side reference mode: pinned Note card on left page, active manuscript on right."""

    card_id: str
    title: str
    section_label: str
    accent_color: str
    content: str
    on_save: Callable[[str], None]


class _PageEdgeButton(QWidget):
    """Quiet interactive outer edge of a page: flips backward, flips forward, or adds a new page."""

    clicked = pyqtSignal()

    def __init__(self, side: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._side = side
        self._hovered = False
        self._glyph = ""
        self._enabled_turn = True
        self.setFixedWidth(34)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_state(self, *, enabled: bool, is_new_page: bool = False) -> None:
        self._enabled_turn = enabled
        if not enabled:
            self._glyph = ""
            self.setCursor(Qt.CursorShape.ArrowCursor)
        elif self._side == "left":
            self._glyph = "‹"
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self._glyph = "+" if is_new_page else "›"
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update()

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hovered = True
        self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None and event.button() == Qt.MouseButton.LeftButton and self._enabled_turn:
            self.clicked.emit()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        if not self._enabled_turn or not self._glyph:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hovered:
            grad = QLinearGradient(
                0 if self._side == "left" else self.width(),
                0,
                self.width() if self._side == "left" else 0,
                0,
            )
            grad.setColorAt(0.0, QColor(40, 30, 20, 18))
            grad.setColorAt(1.0, QColor(40, 30, 20, 0))
            p.fillRect(self.rect(), grad)

        pal = current_palette()
        alpha = 210 if self._hovered else 72
        color = QColor(pal.ink if self._hovered else pal.ink_muted)
        color.setAlpha(alpha)
        p.setPen(color)
        p.setFont(sans_font(20 if self._glyph != "+" else 18))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._glyph)
        p.end()


class _NewPagePlaceholder(QWidget):
    """Quiet blank right-hand page surface; clicking it creates the next page immediately."""

    createRequested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hovered = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hovered = True
        self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            self.createRequested.emit()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = current_palette()
        cx, cy = self.width() / 2.0, self.height() / 2.0
        arm = 9.0
        color = QColor(pal.ink_muted if self._hovered else pal.ink_faint)
        pen = QPen(color, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
        p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
        p.end()


class _RibbonHotspot(QWidget):
    """Tiny transparent hit-target positioned strictly over a ribbon handle (never blocks text)."""

    clicked = pyqtSignal()
    hoverChanged = pyqtSignal(bool)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self.hoverChanged.emit(True)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self.hoverChanged.emit(False)

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()


class _RibbonOverlay(QWidget):
    """Paints the fabric ribbon bookmark across the book; click-through so editors work freely.

    Uses tiny non-overlapping _RibbonHotspot widgets strictly over the spine tab and hanging tail.
    """

    pinToggled = pyqtSignal()
    jumpToPinnedRequested = pyqtSignal()

    def __init__(self, book_view: BookView) -> None:
        super().__init__(book_view)
        self._view = book_view
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._hovered_part: str | None = None

        self._pin_top_spot = _RibbonHotspot(book_view)
        self._pin_top_spot.clicked.connect(self.pinToggled)
        self._pin_top_spot.hoverChanged.connect(lambda h: self._set_hover("pin" if h else None))

        self._pin_tail_spot = _RibbonHotspot(book_view)
        self._pin_tail_spot.clicked.connect(self.pinToggled)
        self._pin_tail_spot.hoverChanged.connect(lambda h: self._set_hover("pin" if h else None))

        self._jump_spot = _RibbonHotspot(book_view)
        self._jump_spot.clicked.connect(self.jumpToPinnedRequested)
        self._jump_spot.hoverChanged.connect(lambda h: self._set_hover("jump" if h else None))

    def _set_hover(self, part: str | None) -> None:
        if part != self._hovered_part:
            self._hovered_part = part
            self.update()

    def sync_hotspots(self) -> None:
        """Position tiny clickable hotspots strictly on the ribbon tab and dangling tail."""
        if not self._view.has_ribbon_feature() or not self.isVisible():
            self._pin_top_spot.hide()
            self._pin_tail_spot.hide()
            self._jump_spot.hide()
            return

        s = self._view.spread_rect()
        cx = s.center().x()
        _, jump_r, mode = self._geometry_parts()

        # Top spine headband ribbon tab
        self._pin_top_spot.setGeometry(int(cx - 12), int(s.top() - 8), 24, 34)
        self._pin_top_spot.show()
        self._pin_top_spot.raise_()

        if mode in ("pinned_left", "pinned_right"):
            side = -1 if mode == "pinned_left" else 1
            tip_x = cx + side * 9.0
            self._pin_tail_spot.setGeometry(int(tip_x - 12), int(s.bottom() - 4), 24, 36)
            self._pin_tail_spot.show()
            self._pin_tail_spot.raise_()
            self._jump_spot.hide()
        else:
            self._pin_tail_spot.hide()
            if jump_r is not None:
                self._jump_spot.setGeometry(jump_r.toRect())
                self._jump_spot.show()
                self._jump_spot.raise_()
            else:
                self._jump_spot.hide()

    def _geometry_parts(self) -> tuple[QRectF, QRectF | None, str]:
        """Return (pin_hit_rect, jump_hit_rect, mode).

        mode is one of: 'none', 'pinned_left', 'pinned_right', 'pinned_earlier', 'pinned_later'
        """
        s = self._view.spread_rect()
        cx = s.center().x()
        pinned = self._view.pinned_ribbon_page()
        left_idx = self._view.spread_left_index
        right_idx = left_idx + 1

        if pinned is None:
            pin_rect = QRectF(cx - 12, s.top() - 8, 24, 34)
            return pin_rect, None, "none"
        if pinned == left_idx:
            pin_rect = QRectF(cx - 22, s.top() - 8, 26, s.height() + 42)
            return pin_rect, None, "pinned_left"
        if pinned == right_idx:
            pin_rect = QRectF(cx - 4, s.top() - 8, 26, s.height() + 42)
            return pin_rect, None, "pinned_right"
        if pinned < left_idx:
            pin_rect = QRectF(cx - 12, s.top() - 8, 24, 30)
            jump_rect = QRectF(cx - s.width() * 0.28 - 12, s.bottom() - 4, 24, 34)
            return pin_rect, jump_rect, "pinned_earlier"

        pin_rect = QRectF(cx - 12, s.top() - 8, 24, 30)
        jump_rect = QRectF(cx + s.width() * 0.28 - 12, s.bottom() - 4, 24, 34)
        return pin_rect, jump_rect, "pinned_later"

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        if not self._view.has_ribbon_feature():
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        s = self._view.spread_rect()
        cx = s.center().x()
        _, jump_r, mode = self._geometry_parts()

        # Subtle top spine headband knot where the fabric strip is stitched into the spine
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._view.ribbon_color_hex()).darker(135))
        p.drawRoundedRect(QRectF(cx - 5.5, s.top() - 5, 11, 8), 2, 2)

        if mode == "pinned_left":
            self._draw_draped_ribbon(p, cx, s.top() - 2, s.bottom() + 28, side=-1)
        elif mode == "pinned_right":
            self._draw_draped_ribbon(p, cx, s.top() - 2, s.bottom() + 28, side=+1)
        else:
            # Tucked top silk tab at spine headband (click to pin to current page)
            tab_len = 24.0 if self._hovered_part == "pin" else 17.0
            self._draw_straight_tail(
                p,
                cx - 4.5,
                s.top() - 2,
                s.top() + tab_len,
                width=9.0,
                alpha=235 if self._hovered_part == "pin" else 175,
            )
            # Peeking bottom tail beneath the stack where the ribbon is currently pinned
            if jump_r is not None:
                extra = 5.0 if self._hovered_part == "jump" else 0.0
                self._draw_straight_tail(
                    p,
                    jump_r.center().x() - 4.5,
                    s.bottom() - 2,
                    s.bottom() + 22.0 + extra,
                    width=9.0,
                    alpha=245,
                )

        p.end()

    def _draw_draped_ribbon(
        self,
        p: QPainter,
        spine_x: float,
        top_y: float,
        bottom_y: float,
        *,
        side: int,
    ) -> None:
        """Draw the long fabric strip draping organically from top spine past the bottom edge."""
        w = 10.0
        dx = side * 9.0
        mid_y = (top_y + bottom_y) * 0.52
        tip_x = spine_x + dx
        notch = 6.5

        left_edge = QPainterPath()
        left_edge.moveTo(spine_x - w / 2.0, top_y)
        left_edge.cubicTo(
            spine_x - w / 2.0 + dx * 0.45,
            top_y + (mid_y - top_y) * 0.5,
            tip_x - w / 2.0 - side * 1.5,
            mid_y,
            tip_x - w / 2.0,
            bottom_y,
        )

        ribbon = QPainterPath(left_edge)
        ribbon.lineTo(tip_x, bottom_y - notch)
        ribbon.lineTo(tip_x + w / 2.0, bottom_y)
        ribbon.cubicTo(
            tip_x + w / 2.0 - side * 1.5,
            mid_y,
            spine_x + w / 2.0 + dx * 0.45,
            top_y + (mid_y - top_y) * 0.5,
            spine_x + w / 2.0,
            top_y,
        )
        ribbon.closeSubpath()

        p.save()
        p.translate(2.5, 2.0)
        p.fillPath(ribbon, QColor(36, 22, 14, 38))
        p.restore()

        base = QColor(self._view.ribbon_color_hex())
        grad = QLinearGradient(tip_x - w / 2.0, 0, tip_x + w / 2.0, 0)
        grad.setColorAt(0.0, base.darker(135))
        grad.setColorAt(0.28, base.lighter(118 if self._hovered_part == "pin" else 110))
        grad.setColorAt(0.65, base)
        grad.setColorAt(1.0, base.darker(150))
        p.fillPath(ribbon, grad)

        p.setPen(QPen(QColor(255, 225, 210, 48), 1.0))
        p.drawPath(left_edge)

    def _draw_straight_tail(
        self,
        p: QPainter,
        x: float,
        top_y: float,
        bottom_y: float,
        *,
        width: float,
        alpha: int,
    ) -> None:
        notch = min(6.0, (bottom_y - top_y) * 0.35)
        path = QPainterPath()
        path.moveTo(x, top_y)
        path.lineTo(x + width, top_y)
        path.lineTo(x + width, bottom_y)
        path.lineTo(x + width / 2.0, bottom_y - notch)
        path.lineTo(x, bottom_y)
        path.closeSubpath()

        base = QColor(self._view.ribbon_color_hex())
        c0 = base.darker(135)
        c1 = base.lighter(115)
        c2 = QColor(base)
        c3 = base.darker(150)
        for c in (c0, c1, c2, c3):
            c.setAlpha(alpha)
        grad = QLinearGradient(x, 0, x + width, 0)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(0.35, c1)
        grad.setColorAt(0.75, c2)
        grad.setColorAt(1.0, c3)
        p.fillPath(path, grad)


class BookView(QWidget):
    """Physical open two-page book spread with flipping pages and live plain-markdown editing."""

    closeRequested = pyqtSignal()
    bookTitleChanged = pyqtSignal(object)  # Book

    def __init__(
        self,
        repository: BookRepository,
        events: EventBus,
        plugins: PluginManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repository
        self._events = events
        self._plugins = plugins

        self._book: Book | None = None
        self._spread_left: int = 0
        self._active_page: int = 0
        self._active_cursor: int = 0
        self._flipping = False
        self._corner_drag_side: str | None = None
        self._corner_drag_start = QPointF()
        self._right_overflow = False
        self._dog_ear_pressed = False
        self._note_session: NoteSpreadSession | None = None
        self._note_spread_left: int = 0
        self._note_active_index: int = 0
        self._reference_session: ReferenceCardSession | None = None
        self.setMouseTracking(True)

        self._build_ui()
        self._events.subscribe("toc.updated", self._on_toc_updated)

        self._insert_shortcut = QShortcut(QKeySequence("Ctrl+Shift+N"), self)
        self._insert_shortcut.activated.connect(self._insert_after_active_page)
        self._split_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Return"), self)
        self._split_shortcut.activated.connect(self.split_page_at_cursor)

    def _build_ui(self) -> None:
        self._spread_container = QWidget(self)
        self._spread_container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        spread_layout = QHBoxLayout(self._spread_container)
        spread_layout.setContentsMargins(10, 10, 10, 10)
        spread_layout.setSpacing(0)

        # Left page outer flip margin
        self._left_edge = _PageEdgeButton("left", self._spread_container)
        self._left_edge.clicked.connect(self.prev_spread)
        spread_layout.addWidget(self._left_edge)

        # Left page column
        self._left_col = QVBoxLayout()
        self._left_col.setContentsMargins(18, 20, 30, 16)
        self._left_col.setSpacing(6)
        left_col = self._left_col

        self._left_endpaper_spacer = QWidget(self._spread_container)
        self._left_endpaper_spacer.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._left_endpaper_spacer.hide()
        left_col.addWidget(self._left_endpaper_spacer, 1)

        self._left_top_num = QLabel("", self._spread_container)
        self._left_top_num.setStyleSheet(f"color: {INK_MUTED}; background: transparent;")
        self._left_top_num.hide()
        left_col.addWidget(self._left_top_num)

        self._left_header = QLabel("", self._spread_container)
        self._left_header.setStyleSheet(f"color: {INK_MUTED}; background: transparent;")
        self._left_header.hide()
        left_col.addWidget(self._left_header)

        # Inline editable title on page 1 (hidden on other pages or #! title pages)
        self._title_edit = QLineEdit(self._spread_container)
        self._title_edit.setFrame(False)
        self._title_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title_edit.setFont(serif_font(17, bold=True))
        self._title_edit.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {INK};"
            " border: none; padding: 2px 0 8px 0; }"
        )
        self._title_edit.editingFinished.connect(self._on_title_edited)
        left_col.addWidget(self._title_edit)

        self.left_editor = PageEditor(self._plugins, self._spread_container)
        self.left_editor.contentEdited.connect(self._on_page_edited)
        self.left_editor.cursorMoved.connect(self._on_cursor_moved)
        self.left_editor.turnNextRequested.connect(self.next_spread)
        self.left_editor.turnPrevRequested.connect(self.prev_spread)
        self.left_editor.add_context_menu_provider(
            lambda menu: self._extend_page_context_menu(menu, self.left_editor)
        )
        left_col.addWidget(self.left_editor, 1)

        self._left_num = QLabel("", self._spread_container)
        self._left_num.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        self._left_num.setFont(sans_font(10))
        self._left_num.setStyleSheet(f"color: {INK_MUTED}; background: transparent;")
        left_col.addWidget(self._left_num)

        spread_layout.addLayout(left_col, 1)

        # Center spine gutter spacer
        spread_layout.addSpacing(34)

        # Right page column
        self._right_col = QVBoxLayout()
        self._right_col.setContentsMargins(30, 20, 18, 16)
        self._right_col.setSpacing(6)
        right_col = self._right_col

        self._right_top_num = QLabel("", self._spread_container)
        self._right_top_num.setStyleSheet(f"color: {INK_MUTED}; background: transparent;")
        self._right_top_num.hide()
        right_col.addWidget(self._right_top_num)

        self._right_header = QLabel("", self._spread_container)
        self._right_header.setStyleSheet(f"color: {INK_MUTED}; background: transparent;")
        self._right_header.hide()
        right_col.addWidget(self._right_header)

        self.right_editor = PageEditor(self._plugins, self._spread_container)
        self.right_editor.contentEdited.connect(self._on_page_edited)
        self.right_editor.cursorMoved.connect(self._on_cursor_moved)
        self.right_editor.turnNextRequested.connect(self.next_spread)
        self.right_editor.turnPrevRequested.connect(self.prev_spread)
        self.right_editor.overflowChanged.connect(self._on_right_overflow)
        self.right_editor.add_context_menu_provider(
            lambda menu: self._extend_page_context_menu(menu, self.right_editor)
        )
        right_col.addWidget(self.right_editor, 1)

        self._right_placeholder = _NewPagePlaceholder(self._spread_container)
        self._right_placeholder.createRequested.connect(self._create_right_page)
        self._right_placeholder.hide()
        right_col.addWidget(self._right_placeholder, 1)

        self._right_num = QLabel("", self._spread_container)
        self._right_num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self._right_num.setFont(sans_font(10))
        self._right_num.setStyleSheet(f"color: {INK_MUTED}; background: transparent;")
        right_col.addWidget(self._right_num)

        spread_layout.addLayout(right_col, 1)

        # Right page outer flip / new-page margin
        self._right_edge = _PageEdgeButton("right", self._spread_container)
        self._right_edge.clicked.connect(self.next_spread)
        spread_layout.addWidget(self._right_edge)

        # Tactile fabric ribbon bookmark overlay (transparent when plugin disabled)
        self._ribbon_overlay = _RibbonOverlay(self)
        self._ribbon_overlay.pinToggled.connect(self.toggle_ribbon_bookmark)
        self._ribbon_overlay.jumpToPinnedRequested.connect(self.jump_to_ribbon_bookmark)
        self._ribbon_overlay.raise_()

    @property
    def book(self) -> Book | None:
        return self._book

    @property
    def spread_left_index(self) -> int:
        return self._spread_left

    @property
    def active_page_index(self) -> int:
        return self._active_page

    @property
    def is_in_note_mode(self) -> bool:
        return self._note_session is not None

    @property
    def is_in_reference_mode(self) -> bool:
        return self._reference_session is not None

    @property
    def reference_card_id(self) -> str | None:
        return self._reference_session.card_id if self._reference_session is not None else None

    @property
    def note_section_key(self) -> str | None:
        return self._note_session.section_key if self._note_session is not None else None

    @property
    def note_active_index(self) -> int:
        return self._note_active_index

    def has_ribbon_feature(self) -> bool:
        return (
            self._book is not None
            and self._note_session is None
            and self._reference_session is None
            and self._plugins.state.ribbon_bookmark is not None
        )

    def ribbon_color_hex(self) -> str:
        if self._book is None:
            return "#b83a2d"
        return design_of(self._book).spine.ribbon_color

    def pinned_ribbon_page(self) -> int | None:
        if self._book is None or self._plugins.state.ribbon_bookmark is None:
            return None
        return self._plugins.state.ribbon_bookmark.get_pinned_page(self._book)

    def resolve_open_target(self, book: Book) -> tuple[int, int]:
        """Determine (page_index, cursor_pos): pinned ribbon, else last place, else Title Page."""
        if self._plugins.state.ribbon_bookmark is not None:
            pinned = self._plugins.state.ribbon_bookmark.get_pinned_page(book)
            if pinned is not None:
                cursor_pos = 0
                if self._plugins.state.session_memory is not None:
                    last_p, last_c = self._plugins.state.session_memory.get_last_position(book)
                    if last_p == pinned:
                        cursor_pos = last_c
                return max(0, min(pinned, book.page_count - 1)), cursor_pos

        if self._plugins.state.session_memory is not None and "last_page" in book.metadata:
            return self._plugins.state.session_memory.get_last_position(book)

        return book.title_page_index(), 0

    def spread_rect(self, book: Book | None = None) -> QRectF:
        """Return a well-proportioned two-page spread rect matching the book's trim size."""
        w = float(self.width())
        h = float(self.height())
        avail_w = max(460.0, w - max(88.0, w * 0.12))
        avail_h = max(340.0, h - max(84.0, h * 0.13))

        target_book = book if book is not None else self._book
        if target_book is not None:
            spec = BOOK_SIZES[normalize_book_size(target_book.size)]
            aspect = spec.page_aspect * 2.0
        else:
            aspect = SPREAD_ASPECT

        book_w = min(avail_w, avail_h * aspect, 1040.0)
        book_h = book_w / aspect
        if book_h > avail_h:
            book_h = avail_h
            book_w = book_h * aspect

        x = (w - book_w) / 2.0
        y = (h - book_h) / 2.0
        return QRectF(x, y, book_w, book_h)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._spread_container.setGeometry(self.spread_rect().toRect())
        self._ribbon_overlay.setGeometry(self.rect())
        self._ribbon_overlay.raise_()
        self._ribbon_overlay.sync_hotspots()

    def open_book(self, book: Book) -> None:
        """Load a book and jump directly to the pinned ribbon or last stopped position."""
        self._note_session = None
        self._reference_session = None
        self._note_spread_left = 0
        self._note_active_index = 0
        self._book = book
        self._spread_container.setGeometry(self.spread_rect(book).toRect())
        self._ribbon_overlay.setGeometry(self.rect())
        self.left_editor.refresh_plugins(book)
        self.right_editor.refresh_plugins(book)

        page_idx, cursor_pos = self.resolve_open_target(book)
        page_idx = max(0, min(page_idx, book.page_count - 1))
        self._spread_left = (page_idx // 2) * 2
        self._active_page = page_idx
        self._active_cursor = cursor_pos

        self._render_spread(focus_page=page_idx, cursor_pos=cursor_pos)
        self._ribbon_overlay.setVisible(self.has_ribbon_feature())
        self._ribbon_overlay.raise_()
        self._ribbon_overlay.sync_hotspots()
        self._ribbon_overlay.update()
        self._events.emit("book.opened", book=book, page_index=page_idx)

    def close_book(self) -> None:
        """Flush state and emit book.closed before returning to shelf."""
        flipper = self._plugins.state.page_flip_animator
        if flipper is not None and hasattr(flipper, "cancel"):
            flipper.cancel()
        self._flipping = False
        self._note_session = None
        self._reference_session = None
        if self._book is not None:
            self._events.emit(
                "book.closed",
                book=self._book,
                page_index=self._active_page,
                cursor_pos=self._active_cursor,
            )
            self._book = None
        self.left_editor.clear_page()
        self.right_editor.clear_page()
        self._ribbon_overlay.update()

    def enter_note_mode(
        self,
        session: NoteSpreadSession,
        *,
        active_index: int = 0,
        direction: int = 1,
        animate: bool = True,
    ) -> None:
        """Flip inside the physical book into a non-exportable back-of-book note section."""
        if self._book is None or self._flipping:
            return
        if not session.contents:
            session.contents.append(session.on_create())
        clamped = max(0, min(active_index, len(session.contents) - 1))
        target_left = (clamped // 2) * 2

        def _swap() -> None:
            self._reference_session = None
            self._note_session = session
            self._note_spread_left = target_left
            self._note_active_index = clamped
            self._right_overflow = False
            self._ribbon_overlay.hide()
            self._ribbon_overlay.sync_hotspots()
            self._render_note_spread(focus_index=clamped)
            self._events.emit(
                "book.mode_changed",
                book=self._book,
                section_key=session.section_key,
            )

        if animate and self.isVisible():
            self._run_flip(direction, _swap)
        else:
            _swap()

    def exit_note_mode(self, *, animate: bool = True) -> None:
        """Flip smoothly from back-of-book notes back to the active manuscript story page."""
        if self._book is None or self._note_session is None or self._flipping:
            return

        def _swap() -> None:
            self._note_session = None
            self._right_overflow = False
            self._render_spread(focus_page=self._active_page, cursor_pos=self._active_cursor)
            self._ribbon_overlay.setVisible(self.has_ribbon_feature())
            self._ribbon_overlay.raise_()
            self._ribbon_overlay.sync_hotspots()
            self._ribbon_overlay.update()
            self._events.emit("book.mode_changed", book=self._book, section_key="story")

        if animate and self.isVisible():
            self._run_flip(-1, _swap)
        else:
            _swap()

    def enter_reference_mode(self, session: ReferenceCardSession) -> None:
        """Pin a Story Bible card on the left page while editing the manuscript on the right."""
        if self._book is None or self._flipping:
            return
        self._note_session = None
        self._reference_session = session
        if self._active_page < 0 or self._active_page >= self._book.page_count:
            self._active_page = self._book.first_body_page_index()
        if self._book.pages[self._active_page].kind == "endpaper" and self._book.page_count > 1:
            self._active_page = 1
        self._ribbon_overlay.hide()
        self._ribbon_overlay.sync_hotspots()
        self._render_reference_spread(focus_manuscript=True)
        self._events.emit("book.mode_changed", book=self._book, section_key="reference")

    def exit_reference_mode(self) -> None:
        """Unpin the side-by-side reference card and return to the standard two-page spread."""
        if self._book is None or self._reference_session is None:
            return
        self._reference_session = None
        self._spread_left = (self._active_page // 2) * 2
        self._render_spread(focus_page=self._active_page, cursor_pos=self._active_cursor)
        self._ribbon_overlay.setVisible(self.has_ribbon_feature())
        self._ribbon_overlay.raise_()
        self._ribbon_overlay.sync_hotspots()
        self._ribbon_overlay.update()
        self._events.emit("book.mode_changed", book=self._book, section_key="story")

    def split_page_at_cursor(self, editor: PageEditor | None = None) -> Page | None:
        """Split the current manuscript page at the cursor onto a newly inserted next page."""
        if self._book is None or self._flipping or self._note_session is not None:
            return None
        ed = editor
        if ed is None:
            if self._reference_session is not None or (
                self.right_editor.hasFocus() and self.right_editor.page_index >= 0
            ):
                ed = self.right_editor
            elif self.left_editor.hasFocus() and self.left_editor.page_index >= 0:
                ed = self.left_editor
            elif self.right_editor.page_index == self._active_page:
                ed = self.right_editor
            elif self.left_editor.page_index == self._active_page:
                ed = self.left_editor
        if ed is None or ed.page_index < 0 or ed.page_index >= self._book.page_count:
            return None
        if self._reference_session is not None and ed is self.left_editor:
            return None

        page_idx = ed.page_index
        if self._book.pages[page_idx].kind == "endpaper":
            return None

        full_text = ed.toPlainText()
        pos = max(0, min(ed.textCursor().position(), len(full_text)))
        head = full_text[:pos].rstrip()
        tail = full_text[pos:].lstrip("\n")

        self._repo.save_page(self._book, page_idx, head)
        self._events.emit("page.saved", book=self._book, page_index=page_idx, content=head)
        new_page = self._repo.insert_page(self._book, page_idx + 1, content=tail)
        self._events.emit("page.inserted", book=self._book, page_index=new_page.index)
        self._events.emit("page.flipped", book=self._book, direction=1)

        self._active_page = new_page.index
        self._active_cursor = 0
        if self._reference_session is not None:
            self._render_reference_spread(focus_manuscript=True)
        else:
            self._spread_left = (new_page.index // 2) * 2
            self._render_spread(focus_page=new_page.index, cursor_pos=0)
        self._events.emit(
            "page.changed",
            book=self._book,
            page_index=self._active_page,
            cursor_pos=0,
        )
        return new_page

    def flow_overflow_to_next_page(self, page_index: int | None = None) -> Page | None:
        """Move overflowing trailing paragraphs onto a newly inserted next page cleanly."""
        if self._book is None or self._flipping or self._note_session is not None:
            return None
        idx = self._active_page if page_index is None else page_index
        ed = (
            self.right_editor
            if self.right_editor.page_index == idx
            else (self.left_editor if self.left_editor.page_index == idx else None)
        )
        if ed is None or idx < 0 or idx >= self._book.page_count:
            return self.insert_page_after(idx)

        doc = ed.document()
        vp = ed.viewport()
        if doc is None or vp is None or vp.height() <= 0:
            return self.insert_page_after(idx)

        layout = doc.documentLayout()
        max_h = float(vp.height())
        blk = doc.begin()
        split_pos: int | None = None
        while blk.isValid():
            rect = layout.blockBoundingRect(blk)
            if rect.bottom() > max_h and blk.blockNumber() > 0:
                split_pos = blk.position()
                break
            blk = blk.next()

        if split_pos is None or split_pos <= 0:
            return self.insert_page_after(idx)

        full_text = ed.toPlainText()
        head = full_text[:split_pos].rstrip()
        tail = full_text[split_pos:].lstrip("\n")
        if not tail.strip():
            return self.insert_page_after(idx)

        self._repo.save_page(self._book, idx, head)
        self._events.emit("page.saved", book=self._book, page_index=idx, content=head)
        new_page = self._repo.insert_page(self._book, idx + 1, content=tail)
        self._events.emit("page.inserted", book=self._book, page_index=new_page.index)
        self._events.emit("page.flipped", book=self._book, direction=1)

        self._active_page = new_page.index
        self._active_cursor = len(tail)
        if self._reference_session is not None:
            self._render_reference_spread(focus_manuscript=True)
        else:
            self._spread_left = (new_page.index // 2) * 2
            self._render_spread(focus_page=new_page.index, cursor_pos=len(tail))
        self._events.emit(
            "page.changed",
            book=self._book,
            page_index=self._active_page,
            cursor_pos=self._active_cursor,
        )
        return new_page

    def create_note_card(self) -> int | None:
        """Create a new card inside the active back-of-book note section and focus it."""
        if self._book is None or self._note_session is None or self._flipping:
            return None
        session = self._note_session
        starter = session.on_create()
        session.contents.append(starter)
        new_idx = len(session.contents) - 1
        target_left = (new_idx // 2) * 2

        def _apply() -> None:
            self._note_spread_left = target_left
            self._note_active_index = new_idx
            self._render_note_spread(focus_index=new_idx, cursor_pos=len(starter))
            if session.on_changed is not None:
                session.on_changed()

        if target_left != self._note_spread_left and self.isVisible():
            self._run_flip(+1, _apply)
        else:
            self._events.emit("page.flipped", book=self._book, direction=1)
            _apply()
        return new_idx

    def delete_note_card(self, card_index: int | None = None, *, confirm: bool = False) -> bool:
        """Delete a card from the active back-of-book note section."""
        if self._book is None or self._note_session is None or self._flipping:
            return False
        session = self._note_session
        idx = self._note_active_index if card_index is None else card_index
        if idx < 0 or idx >= len(session.contents):
            return False
        if confirm and session.contents[idx].strip():
            ans = QMessageBox.question(
                self,
                tr("card.delete_confirm_title"),
                tr("card.delete_confirm_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False
        if not session.on_delete(idx):
            return False
        session.contents.pop(idx)
        if not session.contents:
            session.contents.append(session.on_create())
        next_idx = max(0, min(idx, len(session.contents) - 1))
        self._note_spread_left = (next_idx // 2) * 2
        self._note_active_index = next_idx
        self._render_note_spread(focus_index=next_idx)
        if session.on_changed is not None:
            session.on_changed()
        return True

    def toggle_ribbon_bookmark(self, page_index: int | None = None) -> int | None:
        """Pin, move, or unpin the fabric ribbon marker on the active (or specified) page."""
        if self._book is None or self._plugins.state.ribbon_bookmark is None:
            return None
        target = self._active_page if page_index is None else page_index
        result = self._plugins.state.ribbon_bookmark.toggle_pin(self._book, target)
        self._ribbon_overlay.sync_hotspots()
        self._ribbon_overlay.update()
        return result

    def jump_to_ribbon_bookmark(self) -> None:
        """Flip smoothly to the pinned ribbon page."""
        pinned = self.pinned_ribbon_page()
        if pinned is not None:
            self.go_to_page(pinned)

    def go_to_page(self, page_index: int, *, focus_editor: bool = True) -> None:
        """Flip smoothly to any existing page index in the open book."""
        if self._book is None or self._flipping:
            return
        if self._note_session is not None:
            self._note_session = None
            self._events.emit("book.mode_changed", book=self._book, section_key="story")
        clamped = max(0, min(page_index, self._book.page_count - 1))
        target_left = (clamped // 2) * 2
        if target_left == self._spread_left:
            self._active_page = clamped
            self._render_spread(focus_page=clamped if focus_editor else None)
            self._ribbon_overlay.setVisible(self.has_ribbon_feature())
            self._ribbon_overlay.raise_()
            self._ribbon_overlay.sync_hotspots()
            return

        direction = +1 if target_left > self._spread_left else -1

        def _swap() -> None:
            self._spread_left = target_left
            self._active_page = clamped
            self._active_cursor = 0
            self._render_spread(
                focus_page=clamped if focus_editor else None,
                cursor_pos=0 if focus_editor else None,
            )
            if self._book is not None:
                self._events.emit(
                    "page.changed",
                    book=self._book,
                    page_index=self._active_page,
                    cursor_pos=self._active_cursor,
                )

        self._run_flip(direction, _swap)

    def next_spread(self) -> None:
        """Flip forward one spread; if at the end of the book/section, create a new page/card."""
        if self._book is None or self._flipping:
            return

        if self._note_session is not None:
            session = self._note_session
            right_idx = self._note_spread_left + 1
            if right_idx >= len(session.contents):
                self.create_note_card()
                return
            target_left = self._note_spread_left + 2
            if target_left >= len(session.contents):
                self.create_note_card()
                return

            def _swap_note() -> None:
                self._note_spread_left = target_left
                self._note_active_index = target_left
                self._render_note_spread(focus_index=target_left)

            self._run_flip(+1, _swap_note)
            return

        if self._reference_session is not None:
            next_idx = self._active_page + 1
            created = False
            if next_idx >= self._book.page_count:
                page = self._repo.add_page(self._book, "")
                self._events.emit("page.created", book=self._book, page_index=page.index)
                created = True
            self._active_page = next_idx
            self._active_cursor = 0
            self._events.emit("page.flipped", book=self._book, direction=1)
            self._render_reference_spread(focus_manuscript=True)
            self._events.emit(
                "page.changed",
                book=self._book,
                page_index=self._active_page,
                cursor_pos=0,
                created=created,
            )
            return

        right_idx = self._spread_left + 1
        if right_idx >= self._book.page_count:
            self._create_right_page()
            return

        target_left = self._spread_left + 2
        created = False
        if target_left >= self._book.page_count:
            page = self._repo.add_page(self._book, "")
            self._events.emit("page.created", book=self._book, page_index=page.index)
            created = True

        def _swap() -> None:
            self._spread_left = target_left
            self._active_page = target_left
            self._active_cursor = 0
            self._render_spread(focus_page=target_left, cursor_pos=0)
            if self._book is not None:
                self._events.emit(
                    "page.changed",
                    book=self._book,
                    page_index=self._active_page,
                    cursor_pos=self._active_cursor,
                    created=created,
                )

        self._run_flip(+1, _swap)

    def prev_spread(self) -> None:
        """Flip backward one spread to view and edit earlier pages/cards."""
        if self._book is None or self._flipping:
            return

        if self._note_session is not None:
            if self._note_spread_left <= 0:
                return
            target_left = max(0, self._note_spread_left - 2)

            def _swap_note_prev() -> None:
                self._note_spread_left = target_left
                self._note_active_index = target_left
                self._render_note_spread(focus_index=target_left)

            self._run_flip(-1, _swap_note_prev)
            return

        if self._reference_session is not None:
            min_idx = 1 if (self._book.pages and self._book.pages[0].kind == "endpaper") else 0
            if self._active_page <= min_idx:
                return
            self._active_page -= 1
            self._active_cursor = 0
            self._events.emit("page.flipped", book=self._book, direction=-1)
            self._render_reference_spread(focus_manuscript=True)
            self._events.emit(
                "page.changed",
                book=self._book,
                page_index=self._active_page,
                cursor_pos=0,
            )
            return

        if self._spread_left <= 0:
            return

        target_left = max(0, self._spread_left - 2)

        def _swap() -> None:
            self._spread_left = target_left
            self._active_page = target_left
            self._active_cursor = 0
            self._render_spread(focus_page=target_left, cursor_pos=0)
            if self._book is not None:
                self._events.emit(
                    "page.changed",
                    book=self._book,
                    page_index=self._active_page,
                    cursor_pos=self._active_cursor,
                )

        self._run_flip(-1, _swap)

    def _create_right_page(self) -> None:
        if self._book is None:
            return
        if self._note_session is not None:
            self.create_note_card()
            return
        page = self._repo.add_page(self._book, "")
        self._events.emit("page.created", book=self._book, page_index=page.index)
        self._events.emit("page.flipped", book=self._book, direction=1)
        self._active_page = page.index
        self._active_cursor = 0
        self._render_spread(focus_page=page.index, cursor_pos=0)
        self._events.emit(
            "page.changed",
            book=self._book,
            page_index=self._active_page,
            cursor_pos=self._active_cursor,
        )

    def insert_page_after(self, page_index: int | None = None, *, content: str = "") -> Page | None:
        """Insert a new blank page immediately after `page_index` (inherits front_matter/body)."""
        if self._book is None or self._flipping:
            return None
        base_idx = self._active_page if page_index is None else page_index
        insert_idx = max(0, min(base_idx + 1, self._book.page_count))
        return self._insert_page_at(insert_idx, content=content)

    def insert_page_before(
        self,
        page_index: int | None = None,
        *,
        content: str = "",
    ) -> Page | None:
        """Insert a new blank page immediately before `page_index` (never before endpaper)."""
        if self._book is None or self._flipping:
            return None
        base_idx = self._active_page if page_index is None else page_index
        insert_idx = max(0, min(base_idx, self._book.page_count))
        return self._insert_page_at(insert_idx, content=content)

    def _insert_page_at(self, insert_idx: int, *, content: str = "") -> Page | None:
        if self._book is None:
            return None
        new_page = self._repo.insert_page(self._book, insert_idx, content=content)
        self._events.emit("page.inserted", book=self._book, page_index=new_page.index)
        self._events.emit("page.flipped", book=self._book, direction=1)

        self._spread_left = (new_page.index // 2) * 2
        self._active_page = new_page.index
        self._active_cursor = 0
        self._render_spread(focus_page=new_page.index, cursor_pos=0)
        self._events.emit(
            "page.changed",
            book=self._book,
            page_index=self._active_page,
            cursor_pos=self._active_cursor,
        )
        return new_page

    def delete_page(self, page_index: int | None = None, *, confirm: bool = False) -> bool:
        """Delete a writable page and shift subsequent pages, TOC, and ribbon cleanly."""
        if self._book is None or self._flipping:
            return False
        idx = self._active_page if page_index is None else page_index
        if idx < 0 or idx >= self._book.page_count:
            return False
        target = self._book.pages[idx]
        if target.kind == "endpaper":
            return False
        writable_count = sum(1 for pg in self._book.pages if pg.kind != "endpaper")
        if writable_count <= 1:
            return False

        if confirm and target.content.strip():
            ans = QMessageBox.question(
                self,
                tr("page.delete_confirm_title"),
                tr("page.delete_confirm_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        if not self._repo.delete_page(self._book, idx):
            return False

        self._events.emit("page.deleted", book=self._book, page_index=idx)
        next_idx = min(idx, self._book.page_count - 1)
        if self._book.pages[next_idx].kind == "endpaper" and self._book.page_count > 1:
            next_idx = 1
        self._spread_left = (next_idx // 2) * 2
        self._active_page = next_idx
        self._active_cursor = 0
        self._render_spread(focus_page=next_idx, cursor_pos=0)
        self._events.emit(
            "page.changed",
            book=self._book,
            page_index=self._active_page,
            cursor_pos=self._active_cursor,
        )
        return True

    def _insert_after_active_page(self) -> None:
        if self._book is None:
            return
        if self._note_session is not None:
            self.create_note_card()
            return
        if self.left_editor.hasFocus() and self.left_editor.page_index >= 0:
            self.insert_page_after(self.left_editor.page_index)
        elif self.right_editor.hasFocus() and self.right_editor.page_index >= 0:
            self.insert_page_after(self.right_editor.page_index)
        else:
            self.insert_page_after(self._active_page)

    def _extend_page_context_menu(self, menu: QMenu, editor: PageEditor) -> None:
        if self._book is None or editor.page_index < 0:
            return
        idx = editor.page_index
        if self._note_session is not None:
            new_act = menu.addAction(f"{tr('card.new')}\t{format_shortcut('Ctrl+Shift+N')}")
            new_act.triggered.connect(self.create_note_card)

            del_act = menu.addAction(tr("card.delete"))
            del_act.triggered.connect(
                lambda _chk=False, i=idx: self.delete_note_card(i, confirm=True)
            )

            back_act = menu.addAction(
                f"{tr('card.back_to_story')}\t{format_shortcut('Ctrl+Shift+B')}"
            )
            back_act.triggered.connect(lambda: self.exit_note_mode())
            return

        if self._reference_session is not None and editor is self.left_editor:
            unpin_act = menu.addAction(tr("reference.unpin"))
            unpin_act.triggered.connect(self.exit_reference_mode)
            return

        split_act = menu.addAction(
            f"{tr('page.split_at_cursor')}\t{format_shortcut('Ctrl+Shift+Return')}"
        )
        split_act.triggered.connect(lambda _chk=False, ed=editor: self.split_page_at_cursor(ed))

        after_act = menu.addAction(f"{tr('page.insert_after')}\t{format_shortcut('Ctrl+Shift+N')}")
        after_act.triggered.connect(lambda _chk=False, i=idx: self.insert_page_after(i))

        before_act = menu.addAction(tr("page.insert_before"))
        before_act.triggered.connect(lambda _chk=False, i=idx: self.insert_page_before(i))

        writable_count = sum(1 for pg in self._book.pages if pg.kind != "endpaper")
        can_del = (
            0 <= idx < self._book.page_count
            and self._book.pages[idx].kind != "endpaper"
            and writable_count > 1
        )
        del_act = menu.addAction(tr("page.delete"))
        del_act.setEnabled(can_del)
        del_act.triggered.connect(lambda _chk=False, i=idx: self.delete_page(i, confirm=True))

    def _on_toc_updated(self, book: Book, page_index: int, **_: Any) -> None:
        """Refresh visible TOC page editor live if it sits on the current open spread."""
        if self._book is None or book.id != self._book.id:
            return
        if page_index == self.left_editor.page_index and page_index < self._book.page_count:
            self.left_editor.load_page(page_index, self._book.pages[page_index].content)
        elif page_index == self.right_editor.page_index and page_index < self._book.page_count:
            self.right_editor.load_page(page_index, self._book.pages[page_index].content)

    def _run_flip(self, direction: int, swap_fn: Any) -> None:
        if self._book is not None:
            self._events.emit("page.flipped", book=self._book, direction=direction)
        animator = self._plugins.state.page_flip_animator
        if animator is None or not self.isVisible():
            swap_fn()
            return

        self._flipping = True
        self._ribbon_overlay.hide()
        self._ribbon_overlay.sync_hotspots()

        def _done() -> None:
            self._flipping = False
            self._ribbon_overlay.setVisible(self.has_ribbon_feature())
            self._ribbon_overlay.raise_()
            self._ribbon_overlay.sync_hotspots()
            self._ribbon_overlay.update()
            self.update()

        animator.animate_flip(self, direction, swap_fn, _done)

    def _apply_interior_chrome(
        self,
        design: BookDesign,
        left_idx: int,
        right_idx: int,
        has_right_page: bool,
    ) -> None:
        """Apply paper, margins, Novel typography, verso/recto headers, and Roman/Arabic numbers."""
        if self._book is None:
            return
        interior: InteriorDesign = design.interior
        self.left_editor.apply_interior_design(interior)
        self.right_editor.apply_interior_design(interior)

        # Margin presets (narrow, classic, generous)
        outer_pad = {"narrow": 10, "classic": 20, "generous": 34}.get(interior.margin_preset, 20)
        inner_pad = {"narrow": 20, "classic": 30, "generous": 42}.get(interior.margin_preset, 30)
        self._left_col.setContentsMargins(outer_pad, 20, inner_pad, 16)
        self._right_col.setContentsMargins(inner_pad, 20, outer_pad, 16)

        self._title_edit.setFont(QFont(interior.font_family, 17, QFont.Weight.Bold))
        pal = current_palette()
        dark = is_dark_theme()
        title_color = pal.ink if dark else interior.text_color
        self._title_edit.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {title_color};"
            " border: none; padding: 2px 0 8px 0; }"
        )

        # Running headers: Book Title on left verso, active Chapter on right recto
        h_font = QFont(interior.header_font_family, interior.header_size)
        hdr_color = pal.ink_muted if dark else interior.header_color
        h_style = f"color: {hdr_color}; background: transparent; padding-bottom: 2px;"

        def _header_align(is_left: bool) -> Qt.AlignmentFlag:
            if interior.header_align == "left":
                return Qt.AlignmentFlag.AlignLeft
            if interior.header_align == "right":
                return Qt.AlignmentFlag.AlignRight
            if interior.header_align == "center":
                return Qt.AlignmentFlag.AlignHCenter
            return Qt.AlignmentFlag.AlignLeft if is_left else Qt.AlignmentFlag.AlignRight

        def _is_opener_or_unnumbered(idx: int) -> bool:
            pg = self._book.pages[idx]
            if not pg.numbered:
                return True
            if interior.header_skip_first_page and idx == 0:
                return True
            first_line = pg.content.lstrip().splitlines()[0] if pg.content.strip() else ""
            return first_line.startswith(("# ", "#! ", "## ", "##! "))

        verso_text = (
            self._book.title
            if interior.header_mode == "alternating"
            else (interior.header_text.strip() or self._book.title)
        )
        recto_text = (
            self._book.chapter_title_at(right_idx)
            if (has_right_page and interior.header_mode == "alternating")
            else (interior.header_text.strip() or self._book.title)
        )

        show_left_hdr = interior.show_header and not _is_opener_or_unnumbered(left_idx)
        self._left_header.setFont(h_font)
        self._left_header.setStyleSheet(h_style)
        self._left_header.setAlignment(_header_align(True))
        self._left_header.setText(verso_text if show_left_hdr else "")
        self._left_header.setVisible(show_left_hdr)

        show_right_hdr = (
            interior.show_header and has_right_page and not _is_opener_or_unnumbered(right_idx)
        )
        self._right_header.setFont(h_font)
        self._right_header.setStyleSheet(h_style)
        self._right_header.setAlignment(_header_align(False))
        self._right_header.setText(recto_text if show_right_hdr else "")
        self._right_header.setVisible(show_right_hdr)

        # Print-accurate page numbers (Roman for front matter, Arabic from 1 for body)
        n_font = QFont(interior.header_font_family, interior.page_number_size)
        num_color = pal.ink_muted if dark else interior.page_number_color
        n_style = f"color: {num_color}; background: transparent;"
        pos = interior.page_number_position if interior.show_page_numbers else "none"

        left_num_str = (
            ""
            if (pos == "none" or (interior.page_number_skip_first_page and left_idx == 0))
            else self._book.display_page_number(
                left_idx, roman_front_matter=interior.front_matter_roman
            )
        )
        right_num_str = (
            ""
            if (pos == "none" or not has_right_page)
            else self._book.display_page_number(
                right_idx, roman_front_matter=interior.front_matter_roman
            )
        )

        is_top = pos in ("top_outer", "top_center")
        is_center = pos in ("top_center", "bottom_center")

        for lbl in (self._left_top_num, self._right_top_num, self._left_num, self._right_num):
            lbl.setFont(n_font)
            lbl.setStyleSheet(n_style)

        left_align = Qt.AlignmentFlag.AlignHCenter if is_center else Qt.AlignmentFlag.AlignLeft
        right_align = Qt.AlignmentFlag.AlignHCenter if is_center else Qt.AlignmentFlag.AlignRight

        self._left_top_num.setAlignment(left_align)
        self._right_top_num.setAlignment(right_align)
        self._left_num.setAlignment(left_align | Qt.AlignmentFlag.AlignBottom)
        self._right_num.setAlignment(right_align | Qt.AlignmentFlag.AlignBottom)

        self._left_top_num.setText(left_num_str if is_top else "")
        self._left_top_num.setVisible(bool(is_top and left_num_str))
        self._right_top_num.setText(right_num_str if is_top else "")
        self._right_top_num.setVisible(bool(is_top and right_num_str))

        self._left_num.setText(left_num_str if not is_top else "")
        self._left_num.setVisible(bool(not is_top and left_num_str))
        self._right_num.setText(right_num_str if not is_top else "")
        self._right_num.setVisible(bool(not is_top and right_num_str))

    def _render_spread(
        self,
        *,
        focus_page: int | None = None,
        cursor_pos: int | None = None,
    ) -> None:
        if self._book is None:
            return

        design = design_of(self._book)
        left_idx = self._spread_left
        right_idx = self._spread_left + 1
        has_right = right_idx < self._book.page_count

        left_page = self._book.pages[left_idx]
        is_endpaper = left_page.kind == "endpaper"
        # Only show inline top title bar on standalone 1-page books without front matter/title page
        is_nw_title_page = left_idx == 0 and left_page.content.lstrip().startswith("#! ")
        self._title_edit.setVisible(left_idx == 0 and not is_endpaper and not is_nw_title_page)
        if self._title_edit.isVisible():
            self._title_edit.blockSignals(True)
            self._title_edit.setText(self._book.title)
            self._title_edit.blockSignals(False)

        self._apply_interior_chrome(design, left_idx, right_idx, has_right)

        if is_endpaper:
            self.left_editor.clear_page()
            self.left_editor.hide()
            self._left_endpaper_spacer.show()
        else:
            self._left_endpaper_spacer.hide()
            self.left_editor.show()
            self.left_editor.load_page(
                left_idx,
                left_page.content,
                cursor_pos=cursor_pos if focus_page == left_idx else None,
            )

        if has_right:
            right_page = self._book.pages[right_idx]
            self._right_placeholder.hide()
            self.right_editor.show()
            self.right_editor.load_page(
                right_idx,
                right_page.content,
                cursor_pos=cursor_pos if focus_page == right_idx else None,
            )
        else:
            self.right_editor.clear_page()
            self.right_editor.hide()
            self._right_placeholder.show()

        self._left_edge.set_state(enabled=left_idx > 0)
        at_end = right_idx >= self._book.page_count - 1
        self._right_edge.set_state(enabled=True, is_new_page=at_end)

        if focus_page is not None:
            if focus_page == right_idx and right_idx < self._book.page_count:
                self.right_editor.setFocus()
            elif focus_page == left_idx and not is_endpaper:
                self.left_editor.setFocus()
            elif is_endpaper and has_right:
                self._active_page = right_idx
                self.right_editor.setFocus()

        self._ribbon_overlay.sync_hotspots()
        self._ribbon_overlay.update()
        self.update()

    def _render_note_spread(
        self,
        *,
        focus_index: int | None = None,
        cursor_pos: int | None = None,
    ) -> None:
        """Render two Story Bible / back-of-book note cards directly on the open book pages."""
        if self._book is None or self._note_session is None:
            return
        session = self._note_session
        design = design_of(self._book)
        interior = design.interior
        self.left_editor.apply_interior_design(interior)
        self.right_editor.apply_interior_design(interior)

        outer_pad = {"narrow": 10, "classic": 20, "generous": 34}.get(interior.margin_preset, 20)
        inner_pad = {"narrow": 20, "classic": 30, "generous": 42}.get(interior.margin_preset, 30)
        self._left_col.setContentsMargins(outer_pad, 20, inner_pad, 16)
        self._right_col.setContentsMargins(inner_pad, 20, outer_pad, 16)

        self._title_edit.hide()
        self._left_endpaper_spacer.hide()
        self._left_top_num.hide()
        self._right_top_num.hide()

        left_idx = self._note_spread_left
        right_idx = left_idx + 1
        total = len(session.contents)
        has_right = right_idx < total

        h_font = sans_font(9, bold=True)
        h_style = f"color: {session.accent_color}; background: transparent; letter-spacing: 1px;"
        self._left_header.setFont(h_font)
        self._left_header.setStyleSheet(h_style)
        self._left_header.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._left_header.setText(session.section_label)
        self._left_header.show()

        self._right_header.setFont(h_font)
        self._right_header.setStyleSheet(h_style)
        self._right_header.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._right_header.setText(session.section_label if has_right else "")
        self._right_header.setVisible(has_right)

        self.left_editor.show()
        self.left_editor.load_page(
            left_idx,
            session.contents[left_idx],
            cursor_pos=cursor_pos if focus_index == left_idx else None,
        )

        if has_right:
            self._right_placeholder.hide()
            self.right_editor.show()
            self.right_editor.load_page(
                right_idx,
                session.contents[right_idx],
                cursor_pos=cursor_pos if focus_index == right_idx else None,
            )
        else:
            self.right_editor.clear_page()
            self.right_editor.hide()
            self._right_placeholder.show()

        n_font = sans_font(10)
        n_style = f"color: {current_palette().ink_muted}; background: transparent;"
        self._left_num.setFont(n_font)
        self._left_num.setStyleSheet(n_style)
        self._left_num.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        self._left_num.setText(f"{left_idx + 1} / {total}")
        self._left_num.show()

        self._right_num.setFont(n_font)
        self._right_num.setStyleSheet(n_style)
        self._right_num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self._right_num.setText(f"{right_idx + 1} / {total}" if has_right else "")
        self._right_num.setVisible(has_right)

        self._left_edge.set_state(enabled=left_idx > 0)
        at_end = right_idx >= total - 1
        self._right_edge.set_state(enabled=True, is_new_page=at_end)

        if focus_index == right_idx and has_right:
            self.right_editor.setFocus()
        else:
            self.left_editor.setFocus()

        self.update()

    def _render_reference_spread(self, *, focus_manuscript: bool = True) -> None:
        """Render pinned Story Bible card on left page + active manuscript page on right page."""
        if self._book is None or self._reference_session is None:
            return
        ref = self._reference_session
        design = design_of(self._book)
        interior = design.interior
        self.left_editor.apply_interior_design(interior)
        self.right_editor.apply_interior_design(interior)

        outer_pad = {"narrow": 10, "classic": 20, "generous": 34}.get(interior.margin_preset, 20)
        inner_pad = {"narrow": 20, "classic": 30, "generous": 42}.get(interior.margin_preset, 30)
        self._left_col.setContentsMargins(outer_pad, 20, inner_pad, 16)
        self._right_col.setContentsMargins(inner_pad, 20, outer_pad, 16)

        self._title_edit.hide()
        self._left_endpaper_spacer.hide()
        self._left_top_num.hide()
        self._right_top_num.hide()

        # Left page: pinned Note / Story Bible card
        h_font = sans_font(9, bold=True)
        self._left_header.setFont(h_font)
        self._left_header.setStyleSheet(
            f"color: {ref.accent_color}; background: transparent; letter-spacing: 1px;"
        )
        self._left_header.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._left_header.setText(f"{ref.section_label} · {ref.title}".upper())
        self._left_header.show()

        self.left_editor.show()
        self.left_editor.load_page(0, ref.content)

        pal = current_palette()
        self._left_num.setFont(sans_font(10))
        self._left_num.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        self._left_num.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        self._left_num.setText(tr("reference.badge"))
        self._left_num.show()

        # Right page: active manuscript page
        page_idx = max(0, min(self._active_page, self._book.page_count - 1))
        self._active_page = page_idx
        pg = self._book.pages[page_idx]
        self._right_placeholder.hide()
        self.right_editor.show()
        self.right_editor.load_page(page_idx, pg.content, cursor_pos=self._active_cursor)

        hdr_color = pal.ink_muted if is_dark_theme() else interior.header_color
        self._right_header.setFont(QFont(interior.header_font_family, interior.header_size))
        self._right_header.setStyleSheet(
            f"color: {hdr_color}; background: transparent; padding-bottom: 2px;"
        )
        self._right_header.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._right_header.setText(self._book.chapter_title_at(page_idx))
        self._right_header.setVisible(interior.show_header)

        pnum = self._book.display_page_number(
            page_idx, roman_front_matter=interior.front_matter_roman
        )
        self._right_num.setFont(QFont(interior.header_font_family, interior.page_number_size))
        self._right_num.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        self._right_num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self._right_num.setText(pnum or f"#{page_idx + 1}")
        self._right_num.show()

        min_idx = 1 if (self._book.pages and self._book.pages[0].kind == "endpaper") else 0
        self._left_edge.set_state(enabled=page_idx > min_idx)
        self._right_edge.set_state(enabled=True, is_new_page=page_idx >= self._book.page_count - 1)

        if focus_manuscript:
            self.right_editor.setFocus()
        self.update()

    def _on_right_overflow(self, overflowing: bool) -> None:
        if overflowing != self._right_overflow:
            self._right_overflow = overflowing
            self.update()

    def _on_page_edited(self, page_index: int, content: str) -> None:
        if self._book is None:
            return
        if self._note_session is not None:
            if 0 <= page_index < len(self._note_session.contents):
                self._note_session.contents[page_index] = content
                self._note_session.on_save(page_index, content)
            return
        if self._reference_session is not None and self.sender() is self.left_editor:
            self._reference_session.content = content
            self._reference_session.on_save(content)
            return
        self._repo.save_page(self._book, page_index, content)
        # Sync book title from Title Page / Half-Title heading (#! Title)
        pg = self._book.pages[page_index]
        if page_index == 0 or pg.section in ("Half-Title Page", "Title Page"):
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.startswith("#! "):
                    heading_title = stripped[3:].strip()
                    if heading_title and heading_title != self._book.title:
                        self._repo.rename_book(
                            self._book,
                            heading_title,
                            skip_page_index=page_index,
                        )
                        self._events.emit("book.renamed", book=self._book)
                        self.bookTitleChanged.emit(self._book)
                    break
        self._events.emit("page.saved", book=self._book, page_index=page_index, content=content)

    def _on_cursor_moved(self, page_index: int, cursor_pos: int) -> None:
        if self._note_session is not None:
            self._note_active_index = page_index
            return
        if self._reference_session is not None and self.sender() is self.left_editor:
            return
        self._active_page = page_index
        self._active_cursor = cursor_pos

    def _on_title_edited(self) -> None:
        if self._book is None:
            return
        new_title = self._title_edit.text().strip() or tr("app.untitled")
        if new_title != self._book.title:
            self._repo.rename_book(self._book, new_title)
            self._events.emit("book.renamed", book=self._book)
            self.bookTitleChanged.emit(self._book)

    def keyPressEvent(self, event: QKeyEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        if event.key() == Qt.Key.Key_Escape:
            if self._note_session is not None:
                self.exit_note_mode()
                return
            if self._reference_session is not None:
                self.exit_reference_mode()
                return
            self.closeRequested.emit()
            return
        super().keyPressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None and self._right_overflow:
            s = self.spread_rect()
            dog_ear = QRectF(s.right() - 28, s.bottom() - 28, 32, 32)
            if dog_ear.contains(event.position()):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                return
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            s = self.spread_rect()
            # Interactive page-corner drag-to-flip hotspots on bottom-left / bottom-right corners
            bl_corner = QRectF(s.left() - 14, s.bottom() - 72, 64, 84)
            br_corner = QRectF(s.right() - 50, s.bottom() - 72, 64, 84)
            dog_ear = QRectF(s.right() - 28, s.bottom() - 28, 32, 32)
            if br_corner.contains(pos):
                self._corner_drag_side = "right"
                self._corner_drag_start = pos
                self._dog_ear_pressed = self._right_overflow and dog_ear.contains(pos)
                return
            if bl_corner.contains(pos):
                self._corner_drag_side = "left"
                self._corner_drag_start = pos
                self._dog_ear_pressed = False
                return
            if not s.contains(pos):
                self.closeRequested.emit()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None and self._corner_drag_side is not None:
            dx = event.position().x() - self._corner_drag_start.x()
            dy = event.position().y() - self._corner_drag_start.y()
            side = self._corner_drag_side
            dog_ear_click = self._dog_ear_pressed and abs(dx) < 12.0 and abs(dy) < 12.0
            self._corner_drag_side = None
            self._dog_ear_pressed = False
            if dog_ear_click and self._book is not None:
                right_idx = (
                    self._active_page
                    if self._reference_session is not None
                    else self._spread_left + 1
                )
                if right_idx < self._book.page_count:
                    self.flow_overflow_to_next_page(right_idx)
                    return
            if side == "right" and dx < -32.0:
                self.next_spread()
                return
            if side == "left" and dx > 32.0:
                self.prev_spread()
                return
        super().mouseReleaseEvent(event)

    def apply_theme(self) -> None:
        """Re-apply current Light/Dark palette to open book spread, editors, and chrome."""
        if self._book is not None:
            if self._note_session is not None:
                self._render_note_spread()
            elif self._reference_session is not None:
                self._render_reference_spread(focus_manuscript=False)
            else:
                self._render_spread()
        self._left_edge.update()
        self._right_edge.update()
        self._right_placeholder.update()
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = current_palette()
        dark = is_dark_theme()
        p.fillRect(self.rect(), QColor(pal.desk_bg))

        s = self.spread_rect()
        cx = s.center().x()

        # Soft feathered desk ambient + contact shadow beneath the open hardcover
        board_rect = s.adjusted(-11, -8, 11, 8)
        draw_soft_shadow(
            p,
            board_rect,
            radius=7.0,
            spread=34.0 if dark else 28.0,
            dx=0.0,
            dy=16.0 if dark else 14.0,
            opacity=0.62 if dark else 0.28,
        )

        # Cloth hardcover board overhanging the pages like a real bound book
        design = design_of(self._book) if self._book is not None else None
        board_color = (
            QColor(design.front.bg_color)
            if design is not None
            else QColor(pal.book_board_fallback)
        )
        if dark:
            board_color = board_color.darker(135)
        in_notes = self._note_session is not None
        if dark:
            paper_hex = pal.note_paper_bg if in_notes else pal.paper_bg
        else:
            paper_hex = (
                NOTE_PAPER_BG
                if in_notes
                else (design.interior.paper_color if design is not None else PAPER_BG)
            )
        p.setBrush(board_color)
        p.setPen(QPen(QColor(0, 0, 0, 48), 1.0))
        p.drawRoundedRect(board_rect, 6, 6)

        # Subtle cloth bevel sheen on hardcover board rim
        rim = QLinearGradient(
            board_rect.left(), board_rect.top(), board_rect.left(), board_rect.bottom()
        )
        rim.setColorAt(0.0, QColor(255, 255, 255, 28))
        rim.setColorAt(0.06, QColor(255, 255, 255, 0))
        rim.setColorAt(0.94, QColor(0, 0, 0, 0))
        rim.setColorAt(1.0, QColor(0, 0, 0, 42))
        p.fillRect(board_rect, rim)

        # Inner endpaper margin peeking cleanly inside the cloth board
        p.setBrush(QColor(pal.endpaper_bg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(s.adjusted(-6, -4, 6, 4), 4, 4)

        # Stepped ivory page-block stacks on left & right proportional to pages behind each side
        left_stack = min(7, max(1, self._spread_left // 2 + 1)) if self._spread_left > 0 else 0
        right_ahead = (
            max(0, (self._book.page_count - 1 - (self._spread_left + 1)) // 2)
            if self._book is not None
            else 0
        )
        right_stack = min(7, right_ahead + 1) if right_ahead > 0 else 1

        edge_color = (
            QColor(pal.page_edge_fallback)
            if dark
            else (
                QColor(design.interior.page_edge_color)
                if design is not None
                else QColor(pal.page_edge_fallback)
            )
        )
        if left_stack > 0:
            p.setBrush(edge_color)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(
                QRectF(s.left() - left_stack * 1.3, s.top() + 2, left_stack * 1.3, s.height() - 4)
            )
            p.setPen(QPen(QColor(0, 0, 0, 42), 0.8))
            for i in range(1, left_stack + 1):
                ox = s.left() - i * 1.3
                p.drawLine(QPointF(ox, s.top() + 2), QPointF(ox, s.bottom() - 2))

        if right_stack > 0:
            p.setBrush(edge_color)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(QRectF(s.right(), s.top() + 2, right_stack * 1.3, s.height() - 4))
            p.setPen(QPen(QColor(0, 0, 0, 42), 0.8))
            for i in range(1, right_stack + 1):
                ox = s.right() + i * 1.3
                p.drawLine(QPointF(ox, s.top() + 2), QPointF(ox, s.bottom() - 2))

        # Main open paper spread
        p.setBrush(QColor(paper_hex))
        p.setPen(QPen(QColor(pal.page_border), 1.0))
        p.drawRoundedRect(s, 3, 3)

        # Side-by-side reference mode tints only the left reference page as an index card
        if self._reference_session is not None:
            ref_bg = QColor(pal.note_paper_bg if dark else NOTE_PAPER_BG)
            p.fillRect(QRectF(s.left() + 1, s.top() + 1, s.width() / 2 - 1, s.height() - 2), ref_bg)
            ref_accent = QColor(self._reference_session.accent_color)
            ref_accent.setAlpha(170)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ref_accent)
            p.drawRect(QRectF(s.left() + 2, s.top() + 1, s.width() / 2 - 3, 2.5))

        # Render Spread 0 Left as the physical inside front hardcover (endpaper + cloth turn-in)
        left_is_endpaper = (
            not in_notes
            and self._book is not None
            and self._spread_left < self._book.page_count
            and self._book.pages[self._spread_left].kind == "endpaper"
        )
        if left_is_endpaper:
            left_half = QRectF(s.left(), s.top(), s.width() / 2.0, s.height())
            # Cloth cover turn-in margin around the inside front board
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(board_color.darker(108))
            p.drawRect(left_half)
            # Textured bookbinding endpaper pasted inside the front board
            paste = left_half.adjusted(10, 10, 0, -10)
            endpaper_tint = QColor(pal.endpaper_bg)
            p.setBrush(endpaper_tint)
            p.setPen(QPen(QColor(0, 0, 0, 28), 1.0))
            p.drawRect(paste)
            # Subtle laid-paper horizontal lines across the endpaper
            p.setPen(QPen(QColor(120, 105, 84, 18), 1.0))
            ey = paste.top() + 5.0
            while ey < paste.bottom() - 2.0:
                p.drawLine(QPointF(paste.left() + 1, ey), QPointF(paste.right() - 1, ey))
                ey += 5.0
            # Quiet decorative bookplate frame centered on the inside cover
            plate_w = min(150.0, paste.width() * 0.42)
            plate_h = min(185.0, paste.height() * 0.34)
            plate = QRectF(
                paste.center().x() - plate_w / 2.0,
                paste.center().y() - plate_h / 2.0,
                plate_w,
                plate_h,
            )
            p.setBrush(QColor(pal.endpaper_plate))
            p.setPen(QPen(QColor(145, 130, 110, 115), 1.0))
            p.drawRect(plate)
            p.setPen(QPen(QColor(145, 130, 110, 65), 0.8))
            p.drawRect(plate.adjusted(5, 5, -5, -5))
            p.setPen(QColor(135, 120, 100, 150))
            p.setFont(serif_font(10))
            p.drawText(
                QRectF(plate.left(), plate.top() + 18, plate.width(), 22),
                Qt.AlignmentFlag.AlignCenter,
                "EX LIBRIS",
            )
            p.drawText(
                QRectF(plate.left(), plate.center().y() - 10, plate.width(), 24),
                Qt.AlignmentFlag.AlignCenter,
                "❦",
            )

        # Subtle warm paper grain when enabled
        if design is not None and design.interior.paper_texture:
            p.setPen(QPen(QColor(120, 102, 78, 8), 1.0))
            gy = s.top() + 4.0
            while gy < s.bottom() - 2.0:
                p.drawLine(QPointF(s.left() + 2, gy), QPointF(s.right() - 2, gy))
                gy += 6.0

        # Subtle bottom-right dog-ear page-overflow cue when right page fills up
        if self._right_overflow:
            ear = QPainterPath()
            ear.moveTo(s.right() - 22, s.bottom())
            ear.lineTo(s.right(), s.bottom() - 22)
            ear.lineTo(s.right(), s.bottom())
            ear.closeSubpath()
            p.fillPath(ear, QColor(180, 152, 114, 70))

        # Subtle warm paper bevel on right side if it's still an uncreated page/card
        right_is_empty = (
            (self._note_spread_left + 1 >= len(self._note_session.contents))
            if self._note_session is not None
            else (self._book is not None and self._spread_left + 1 >= self._book.page_count)
        )
        if right_is_empty:
            right_half = QRectF(cx, s.top() + 1, s.width() / 2 - 1, s.height() - 2)
            p.fillRect(right_half, QColor(pal.paper_underside))

        # Thin colored archival divider stripe along top edge in back-of-book note mode
        if self._note_session is not None:
            p.setPen(Qt.PenStyle.NoPen)
            accent = QColor(self._note_session.accent_color)
            accent.setAlpha(150)
            p.setBrush(accent)
            p.drawRect(QRectF(s.left() + 2, s.top() + 1, s.width() - 4, 2.5))

        # Subtle physical page-curvature lighting across left and right pages
        left_curve = QLinearGradient(s.left(), 0, cx, 0)
        if dark:
            left_curve.setColorAt(0.0, QColor(0, 0, 0, 52))
            left_curve.setColorAt(0.10, QColor(255, 255, 255, 8))
            left_curve.setColorAt(0.76, QColor(0, 0, 0, 0))
            left_curve.setColorAt(0.91, QColor(0, 0, 0, 48))
            left_curve.setColorAt(1.0, QColor(0, 0, 0, 128))
        else:
            left_curve.setColorAt(0.0, QColor(42, 32, 22, 14))
            left_curve.setColorAt(0.08, QColor(255, 255, 255, 16))
            left_curve.setColorAt(0.75, QColor(255, 255, 255, 0))
            left_curve.setColorAt(0.92, QColor(42, 32, 22, 16))
            left_curve.setColorAt(1.0, QColor(32, 22, 12, 56))
        p.fillRect(QRectF(s.left() + 1, s.top() + 1, s.width() / 2 - 1, s.height() - 2), left_curve)

        right_curve = QLinearGradient(cx, 0, s.right(), 0)
        if dark:
            right_curve.setColorAt(0.0, QColor(0, 0, 0, 128))
            right_curve.setColorAt(0.09, QColor(0, 0, 0, 48))
            right_curve.setColorAt(0.24, QColor(0, 0, 0, 0))
            right_curve.setColorAt(0.90, QColor(255, 255, 255, 8))
            right_curve.setColorAt(1.0, QColor(0, 0, 0, 52))
        else:
            right_curve.setColorAt(0.0, QColor(32, 22, 12, 56))
            right_curve.setColorAt(0.08, QColor(42, 32, 22, 16))
            right_curve.setColorAt(0.25, QColor(255, 255, 255, 0))
            right_curve.setColorAt(0.92, QColor(255, 255, 255, 16))
            right_curve.setColorAt(1.0, QColor(42, 32, 22, 14))
        p.fillRect(QRectF(cx, s.top() + 1, s.width() / 2 - 1, s.height() - 2), right_curve)

        # Crisp center spine crease line + woven headband & tailband caps
        p.setPen(QPen(QColor(0, 0, 0, 145) if dark else QColor(80, 62, 44, 70), 1.0))
        p.drawLine(QPointF(cx, s.top() + 1), QPointF(cx, s.bottom() - 1))

        # Woven cloth headband (top) & tailband (bottom) at center spine
        headband_col = (
            QColor(design.spine.headband_color) if design is not None else QColor("#d6c7ae")
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(headband_col)
        p.drawRoundedRect(QRectF(cx - 10, s.top() - 4, 20, 5), 2, 2)
        p.drawRoundedRect(QRectF(cx - 10, s.bottom() - 1, 20, 5), 2, 2)

        p.end()
