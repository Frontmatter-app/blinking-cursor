"""Physical cardstock index tabs tucked along the right edge of the open hardcover book."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPoint, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QMouseEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from blinking_cursor.core.i18n import get_i18n, tr
from blinking_cursor.core.models import fnv1a_hash
from blinking_cursor.ui.theme import PAPER_BG, current_palette, get_theme, sans_font

# Default calm two-tab layout for any book: Book pages + flat Notes deck.
# Optional @type groups are appended dynamically when present on cards.
TAB_SPECS: tuple[tuple[str, str, str], ...] = (
    ("story", "bible.tab.story", PAPER_BG),
    ("notes", "bible.tab.notes", "#8c8274"),
)

# Warm muted bookbinding cardstock palette for dynamic @type group tabs
CARDSTOCK_PALETTE: tuple[str, ...] = (
    "#c47a5b",  # terracotta
    "#5f8a7f",  # sage teal
    "#b88f4c",  # ochre
    "#8b6a7c",  # dusty plum
    "#667c99",  # slate blue
    "#7c8c5e",  # olive
    "#a86a6a",  # rosewood
    "#8f745c",  # warm walnut
)

CATEGORY_ACCENTS: dict[str, str] = {key: color for key, _lbl, color in TAB_SPECS}


def group_accent_color(group_key: str) -> str:
    """Return a deterministic warm cardstock accent color for any section or @type group."""
    if group_key in CATEGORY_ACCENTS:
        return CATEGORY_ACCENTS[group_key]
    return CARDSTOCK_PALETTE[fnv1a_hash(group_key) % len(CARDSTOCK_PALETTE)]


ADD_TAB_KEY = "__add__"
TAB_HEIGHT = 32
TAB_ADD_HEIGHT = 26
TAB_GAP = 4
TAB_REST_W = 68
TAB_ADD_W = 36
TAB_ACTIVE_EXTRA = 6


class BookIndexTabs(QWidget):
    """Quiet cardstock index dividers peeking from the right rim of the open book.

    Always shows Book + Notes, any optional @type groups, and a quiet '+' tab to add one.
    """

    sectionSelected = pyqtSignal(str)  # "story" | "notes" | <group_key>
    addGroupRequested = pyqtSignal()
    groupContextMenuRequested = pyqtSignal(str, str, QPoint)  # group_key, label, global_pos

    def __init__(self, book_view: QWidget) -> None:
        super().__init__(book_view)
        self._book_view = book_view
        self._active_key: str = "story"
        self._hovered_key: str | None = None
        self._groups: list[tuple[str, str]] = []  # [(group_key, display_label), ...]
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._sync_size()
        self._unsub_i18n = get_i18n().subscribe(lambda _lang: self.update())
        self._unsub_theme = get_theme().subscribe(lambda _mode: self.update())
        self.reposition()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._unsub_i18n()
        self._unsub_theme()
        super().closeEvent(event)

    @property
    def active_key(self) -> str:
        return self._active_key

    @property
    def tab_keys(self) -> list[str]:
        return [key for key, _lbl, _col in self._all_specs()]

    def set_active_key(self, key: str) -> None:
        if key != self._active_key:
            self._active_key = key
            self.update()

    def set_groups(self, groups: list[tuple[str, str]]) -> None:
        """Update dynamic @type group tabs displayed beneath Notes."""
        cleaned = [(k, lbl) for k, lbl in groups if k and k not in ("story", "notes")]
        if cleaned == self._groups:
            return
        self._groups = cleaned
        self._sync_size()
        self.reposition()
        self.update()

    def _all_specs(self) -> list[tuple[str, str, str]]:
        specs: list[tuple[str, str, str]] = [
            (key, tr(label_key), color) for key, label_key, color in TAB_SPECS
        ]
        for gkey, glabel in self._groups:
            specs.append((gkey, glabel, group_accent_color(gkey)))
        return specs

    def _sync_size(self) -> None:
        count = len(TAB_SPECS) + len(self._groups)
        total_h = count * TAB_HEIGHT + count * TAB_GAP + TAB_ADD_HEIGHT + 8
        self.setFixedSize(TAB_REST_W + TAB_ACTIVE_EXTRA + 6, total_h)

    def reposition(self) -> None:
        """Pin flush against the right edge of the hardcover board."""
        if not hasattr(self._book_view, "spread_rect"):
            return
        s = self._book_view.spread_rect()
        x = min(int(s.right() + 10), max(0, self._book_view.width() - self.width() - 2))
        y = max(24, int(s.top() + 24))
        self.move(x, y)
        if self.isVisible():
            self.raise_()

    def _tab_rects(self) -> list[tuple[str, str, str, QRectF]]:
        out: list[tuple[str, str, str, QRectF]] = []
        y = 4.0
        for key, label, color in self._all_specs():
            is_active = key == self._active_key
            is_hover = key == self._hovered_key
            w = float(TAB_REST_W) + (
                float(TAB_ACTIVE_EXTRA) if is_active else (3.0 if is_hover else 0.0)
            )
            out.append((key, label, color, QRectF(0.0, y, w, float(TAB_HEIGHT))))
            y += TAB_HEIGHT + TAB_GAP
        add_hover = self._hovered_key == ADD_TAB_KEY
        add_w = float(TAB_ADD_W) + (3.0 if add_hover else 0.0)
        out.append((ADD_TAB_KEY, "+", PAPER_BG, QRectF(0.0, y, add_w, float(TAB_ADD_HEIGHT))))
        return out

    def _hit_key(self, pos: Any) -> str | None:
        for key, _lbl, _col, r in self._tab_rects():
            if r.contains(pos):
                return key
        return None

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        hit = self._hit_key(event.position())
        if hit != self._hovered_key:
            self._hovered_key = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        if self._hovered_key is not None:
            self._hovered_key = None
            self.update()

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_key(event.position())
            if hit == ADD_TAB_KEY:
                self.addGroupRequested.emit()
                event.accept()
            elif hit is not None:
                self.sectionSelected.emit(hit)
                event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            for key, label, _col, r in self._tab_rects():
                if r.contains(event.position()) and key not in ("story", "notes", ADD_TAB_KEY):
                    self.groupContextMenuRequested.emit(
                        key, label, event.globalPosition().toPoint()
                    )
                    event.accept()
                    return

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = sans_font(9, bold=True)
        p.setFont(font)
        fm = QFontMetrics(font)

        for key, label, color_hex, r in self._tab_rects():
            is_active = key == self._active_key
            is_hover = key == self._hovered_key

            # Right-rounded cardstock tab shape flush on the left edge
            rad = 6.0
            path = QPainterPath()
            path.moveTo(r.left(), r.top())
            path.lineTo(r.right() - rad, r.top())
            path.quadTo(r.right(), r.top(), r.right(), r.top() + rad)
            path.lineTo(r.right(), r.bottom() - rad)
            path.quadTo(r.right(), r.bottom(), r.right() - rad, r.bottom())
            path.lineTo(r.left(), r.bottom())
            path.closeSubpath()

            # Soft drop shadow
            p.save()
            p.translate(1.5, 2.0)
            sh_col = (
                QColor(0, 0, 0, 125 if is_active else 85)
                if current_palette().mode == "dark"
                else QColor(36, 26, 18, 36 if is_active else 20)
            )
            p.fillPath(path, sh_col)
            p.restore()

            pal = current_palette()
            is_paper = key in ("story", ADD_TAB_KEY)
            base = QColor(pal.paper_bg if is_paper else color_hex)
            if key == ADD_TAB_KEY:
                base.setAlpha(230 if is_hover else 175)
            elif not is_active and not is_hover:
                base.setAlpha(185 if not is_paper else 225)
            elif is_hover and not is_active:
                base.setAlpha(235)
            p.fillPath(path, base)

            border = QColor(0, 0, 0, 42 if is_active else 28)
            p.setPen(QPen(border, 1.0))
            p.drawPath(path)

            # High-contrast label text (elided cleanly for long user-chosen @type names)
            text_col = QColor(pal.ink) if is_paper else QColor("#faf7f0")
            if key == ADD_TAB_KEY:
                text_col.setAlpha(235 if is_hover else 160)
            elif not is_active and not is_hover:
                text_col.setAlpha(215)
            p.setPen(text_col)
            text_rect = r.adjusted(4, 0, -4, 0)
            if key == ADD_TAB_KEY:
                p.setFont(sans_font(12, bold=True))
                p.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, "+")
                p.setFont(font)
            else:
                elided = fm.elidedText(label, Qt.TextElideMode.ElideRight, int(text_rect.width()))
                p.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, elided)

        p.end()
