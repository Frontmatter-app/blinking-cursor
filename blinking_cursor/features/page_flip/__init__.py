"""Pluggable real page-flip animation overlay for the open two-page book spread."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PyQt6.QtWidgets import QWidget

from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.ui.theme import current_palette, is_dark_theme


class PageFlipOverlay(QWidget):
    """Paints a realistic turning page leaf with foreshortening, curl, and cast shadow."""

    def __init__(
        self,
        parent: QWidget,
        spread_rect: QRectF,
        before_pixmap: QPixmap,
        direction: int,
        duration_ms: int = 360,
        after_pixmap: QPixmap | None = None,
        on_midpoint: Callable[[], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(parent.rect())

        self._spread = spread_rect
        self._before = before_pixmap
        self._after: QPixmap | None = after_pixmap
        self._direction = 1 if direction >= 0 else -1
        self._progress = 0.0
        self._swapped = after_pixmap is not None
        self._on_midpoint = on_midpoint
        self._on_finished = on_finished

        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(duration_ms)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._anim.valueChanged.connect(self._on_tick)
        self._anim.finished.connect(self._finish)

    def start(self) -> None:
        self.show()
        self.raise_()
        self._anim.start()

    def _on_tick(self, value: float) -> None:
        self._progress = float(value)
        if not self._swapped and self._progress >= 0.5:
            self._swapped = True
            if self._on_midpoint is not None:
                self._on_midpoint()
            parent = self.parentWidget()
            if parent is not None:
                self.hide()
                self._after = parent.grab(self._spread.toRect())
                self.show()
                self.raise_()
        self.update()

    def _finish(self) -> None:
        cb = self._on_finished
        self._on_finished = None
        if cb is not None:
            cb()
        self.hide()
        self.deleteLater()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        s = self._spread
        spine_x = s.center().x()
        half_w = s.width() / 2.0
        top_y = s.top()
        bot_y = s.bottom()
        h = s.height()

        # Angle sweeps 0 -> pi across the spine
        t = max(0.0, min(1.0, self._progress))
        angle = t * math.pi
        cos_a = math.cos(angle)  # +1 -> 0 -> -1
        sin_a = math.sin(angle)  # 0 -> +1 -> 0 (peaks at vertical midpoint)

        # Subtle vertical lift at the outer edge as the page arcs through the air
        lift = sin_a * min(18.0, h * 0.032)

        # Determine which side is turning
        # direction == +1: turning right page -> left page
        # direction == -1: turning left page -> right page
        edge_x = spine_x + (self._direction * half_w * cos_a)

        # 1) Paint static halves beneath the turning leaf so there is never a midpoint flash
        if self._before and not self._before.isNull():
            bw = self._before.width()
            bh = self._before.height()
            half_bw = bw // 2

            if self._direction == 1:
                # Left half stays "before" until leaf passes spine and settles onto it
                p.drawPixmap(
                    QRectF(s.left(), top_y, half_w, h),
                    self._before,
                    QRectF(0, 0, half_bw, bh),
                )
            else:
                p.drawPixmap(
                    QRectF(spine_x, top_y, half_w, h),
                    self._before,
                    QRectF(half_bw, 0, bw - half_bw, bh),
                )

        if self._after and not self._after.isNull():
            aw = self._after.width()
            ah = self._after.height()
            half_aw = aw // 2
            if self._direction == 1:
                # Right half is already revealed as the new "after" page underneath the lifting leaf
                p.drawPixmap(
                    QRectF(spine_x, top_y, half_w, h),
                    self._after,
                    QRectF(half_aw, 0, aw - half_aw, ah),
                )
            else:
                p.drawPixmap(
                    QRectF(s.left(), top_y, half_w, h),
                    self._after,
                    QRectF(0, 0, half_aw, ah),
                )

        # 2) Cast shadow onto the underlying page being revealed/covered
        shadow_w = max(14.0, half_w * 0.24 * sin_a)
        shadow_rect = (
            QRectF(edge_x, top_y, shadow_w, h)
            if edge_x >= spine_x
            else QRectF(edge_x - shadow_w, top_y, shadow_w, h)
        )
        shadow_grad = QLinearGradient(
            edge_x,
            0,
            edge_x + (shadow_w if edge_x >= spine_x else -shadow_w),
            0,
        )
        shadow_grad.setColorAt(0.0, QColor(30, 22, 14, int(95 * sin_a)))
        shadow_grad.setColorAt(1.0, QColor(30, 22, 14, 0))
        p.fillRect(shadow_rect.intersected(s), shadow_grad)

        # 3) Draw the curling turning leaf polygon
        leaf_path = QPainterPath()
        leaf_path.moveTo(QPointF(spine_x, top_y))
        leaf_path.lineTo(QPointF(edge_x, top_y - lift))
        leaf_path.lineTo(QPointF(edge_x, bot_y - lift * 0.45))
        leaf_path.lineTo(QPointF(spine_x, bot_y))
        leaf_path.closeSubpath()

        # Paper base tone matching Light or Dark theme
        pal = current_palette()
        dark = is_dark_theme()
        paper_color = QColor(pal.paper_bg) if t < 0.5 else QColor(pal.paper_underside)
        p.fillPath(leaf_path, paper_color)

        # Render page content compressed onto the turning leaf
        leaf_left = min(spine_x, edge_x)
        leaf_w = abs(edge_x - spine_x)
        if leaf_w > 2.0:
            p.save()
            p.setClipPath(leaf_path)
            target = QRectF(leaf_left, top_y - lift * 0.5, leaf_w, h)
            if t < 0.5 and self._before and not self._before.isNull():
                bw, bh = self._before.width(), self._before.height()
                src = (
                    QRectF(bw // 2, 0, bw - bw // 2, bh)
                    if self._direction == 1
                    else QRectF(0, 0, bw // 2, bh)
                )
                p.drawPixmap(target, self._before, src)
            elif t >= 0.5 and self._after and not self._after.isNull():
                aw, ah = self._after.width(), self._after.height()
                src = (
                    QRectF(0, 0, aw // 2, ah)
                    if self._direction == 1
                    else QRectF(aw // 2, 0, aw - aw // 2, ah)
                )
                p.drawPixmap(target, self._after, src)

            # Curved paper lighting gradient across the leaf
            hi_scale = 0.25 if dark else 1.0
            light = QLinearGradient(spine_x, 0, edge_x, 0)
            light.setColorAt(0.0, QColor(20, 14, 10, int(68 * sin_a + 18)))
            light.setColorAt(0.35, QColor(255, 255, 255, int(48 * sin_a * hi_scale)))
            light.setColorAt(0.85, QColor(255, 255, 255, int(18 * sin_a * hi_scale)))
            light.setColorAt(1.0, QColor(20, 14, 10, int(42 * sin_a)))
            p.fillPath(leaf_path, light)
            p.restore()

        # Subtle crisp outer paper edge
        edge_pen_col = QColor(pal.page_border)
        edge_pen_col.setAlpha(int(90 + 70 * sin_a))
        p.setPen(edge_pen_col)
        p.drawPath(leaf_path)
        p.end()


class PageFlipPlugin:
    """Provides real animated page flipping for the open book spread."""

    name = "page_flip"

    def __init__(self, duration_ms: int = 460) -> None:
        self.duration_ms = duration_ms
        self._active: PageFlipOverlay | None = None

    def animate_flip(
        self,
        book_view: Any,
        direction: int,
        on_midpoint: Callable[[], None],
        on_finished: Callable[[], None],
    ) -> None:
        if self._active is not None:
            on_midpoint()
            on_finished()
            return

        spread_rect = book_view.spread_rect()
        if spread_rect.width() <= 4 or spread_rect.height() <= 4:
            on_midpoint()
            on_finished()
            return

        before = book_view.grab(spread_rect.toRect())
        # Perform the page swap and capture 'after' BEFORE showing the overlay, eliminating
        # the mid-animation hide/grab/show stutter completely!
        on_midpoint()
        after = book_view.grab(spread_rect.toRect())

        def _done() -> None:
            self._active = None
            on_finished()

        overlay = PageFlipOverlay(
            parent=book_view,
            spread_rect=spread_rect,
            before_pixmap=before,
            after_pixmap=after,
            direction=direction,
            duration_ms=self.duration_ms,
            on_midpoint=None,
            on_finished=_done,
        )
        self._active = overlay
        overlay.start()

    def cancel(self) -> None:
        if self._active is not None:
            active = self._active
            self._active = None
            active._anim.stop()
            active._on_finished = None
            active.hide()
            active.deleteLater()

    def register(self, manager: PluginManager) -> None:
        manager.state.page_flip_animator = self

    def unregister(self, manager: PluginManager) -> None:
        if manager.state.page_flip_animator is self:
            manager.state.page_flip_animator = None


def create_plugin() -> PageFlipPlugin:
    return PageFlipPlugin()
