"""Pluggable draw-book-out-of-shelf -> show front cover -> hinged open -> riffle animation."""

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
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QWidget

from blinking_cursor.core.design import design_of
from blinking_cursor.core.models import Book, look_of
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.ui.book_renderer import (
    AssetResolver,
    draw_ribbon_tail,
    draw_soft_shadow,
    render_cover_pixmap,
    render_spine_pixmap,
)
from blinking_cursor.ui.theme import current_palette, is_dark_theme


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4 * t * t * t if t < 0.5 else 1.0 - ((-2 * t + 2) ** 3) / 2.0


def _ease_in_out_sine(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 * (1.0 - math.cos(math.pi * t))


class ShelfPullOverlay(QWidget):
    """Silky 60fps open/close sequence using pre-rendered HiDPI cover/spine pixmaps
    and C1-continuous board/spread geometry matching BookView to the exact pixel.
    """

    def __init__(
        self,
        parent: QWidget,
        spine_rect: QRectF,
        target_rect: QRectF,
        book: Book,
        *,
        target_page: int = 0,
        reverse: bool = False,
        duration_ms: int = 1350,
        spread_snapshot: QPixmap | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(parent.rect())

        self._spine_rect = spine_rect
        self._target_rect = target_rect
        self._book = book
        self._look = look_of(book.id, book.page_count, book.size)
        self._design = design_of(book)
        repo = getattr(parent, "repository", None)
        self._asset_resolver: AssetResolver | None = (
            repo.resolve_book_asset if repo is not None else None
        )
        self._target_page = max(0, target_page)
        self._has_ribbon = book.metadata.get("ribbon_page") is not None
        self._reverse = reverse
        self._progress = 1.0 if reverse else 0.0
        self._spread_snapshot = spread_snapshot
        self._on_finished = on_finished

        # Detect if book was clicked while already turned face-front on hover
        self._started_front = (not reverse) and (spine_rect.width() > self._look.width * 1.45)

        # Riffle pages if opening past spread 0
        self._riffle_count = (
            min(4, max(1, self._target_page // 2))
            if (not reverse and self._target_page >= 2)
            else 0
        )

        # Hardcover board dimensions matching BookView.paintEvent (s.adjusted(-11, -8, 11, 8))
        half_w = target_rect.width() / 2.0
        self._board_w = half_w + 11.0
        self._board_h = target_rect.height() + 16.0

        # Pre-render spine and front cover ONCE into HiDPI pixmaps -> < 1ms/frame!
        dpr = max(1.0, float(parent.devicePixelRatioF()))
        self._spine_pm = render_spine_pixmap(
            book,
            max(8, int(round(self._look.width))),
            max(24, int(round(self._look.height))),
            dpr=dpr,
            design=self._design,
        )
        self._cover_pm = render_cover_pixmap(
            book,
            max(24, int(round(self._board_w))),
            max(36, int(round(self._board_h))),
            dpr=dpr,
            design=self._design,
            asset_resolver=self._asset_resolver,
            show_page_edge=False,
            show_ribbon_peek=False,
        )

        effective_duration = duration_ms
        if reverse:
            effective_duration = max(40, int(duration_ms * 0.78))
        elif self._riffle_count > 0:
            effective_duration = max(40, int(duration_ms * 1.22))

        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(1.0 if reverse else 0.0)
        self._anim.setEndValue(0.0 if reverse else 1.0)
        self._anim.setDuration(effective_duration)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._anim.valueChanged.connect(self._on_tick)
        self._anim.finished.connect(self._finish)

    def start(self) -> None:
        self.show()
        self.raise_()
        self._anim.start()

    def _on_tick(self, value: float) -> None:
        self._progress = float(value)
        self.update()

    def _finish(self) -> None:
        # Run handoff callback BEFORE hiding the opaque overlay so the live BookView / ShelfView
        # is already painted underneath with zero flash or frame gap.
        cb = self._on_finished
        self._on_finished = None
        if cb is not None:
            cb()
        self.hide()
        self.deleteLater()

    def _blit_spine(self, p: QPainter, rect: QRectF) -> None:
        if rect.width() <= 0.5 or rect.height() <= 0.5:
            return
        pm = self._spine_pm
        p.drawPixmap(rect, pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))

    def _blit_cover(self, p: QPainter, rect: QRectF) -> None:
        if rect.width() <= 0.5 or rect.height() <= 0.5:
            return
        pm = self._cover_pm
        p.drawPixmap(rect, pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))

    def _blit_snapshot_half(
        self,
        p: QPainter,
        target: QRectF,
        *,
        side: str,
        opacity: float = 1.0,
    ) -> bool:
        """Blit left or right half of the real BookView spread snapshot into target."""
        snap = self._spread_snapshot
        if snap is None or snap.isNull() or target.width() <= 1.0 or opacity <= 0.01:
            return False
        sw = float(snap.width())
        sh = float(snap.height())
        half_sw = sw / 2.0
        src = QRectF(0.0, 0.0, half_sw, sh) if side == "left" else QRectF(half_sw, 0.0, half_sw, sh)
        if opacity < 0.999:
            p.save()
            p.setOpacity(opacity)
            p.drawPixmap(target, snap, src)
            p.restore()
        else:
            p.drawPixmap(target, snap, src)
        return True

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        t = max(0.0, min(1.0, self._progress))
        s = self._target_rect
        closed_board = QRectF(
            s.center().x() - self._board_w / 2.0,
            s.top() - 8.0,
            self._board_w,
            self._board_h,
        )

        # Desk backdrop fades in smoothly to opaque (matches BookView desk_bg in Light & Dark)
        pal = current_palette()
        bg_alpha = int(255 * _ease_in_out_cubic(min(1.0, t / 0.30)))
        desk_col = QColor(pal.desk_bg)
        desk_col.setAlpha(bg_alpha)
        p.fillRect(self.rect(), desk_col)

        # Continuous choreography timeline (zero boundary discontinuities):
        # 0.00 -> 0.28 : pull from shelf & rotate smoothly onto closed_board
        # 0.28 -> 0.44 : calm beat admiring closed front cover (0.37 on close)
        # 0.44 -> 0.77 : hinged front cover swings 0° -> 180° around spine (1.0 when no riffle)
        # 0.77 -> 1.00 : crisp staggered page riffles to target/bookmarked spread
        t_pull_end = 0.28
        t_cover_hold_end = 0.44 if not self._reverse else 0.37
        t_open_end = 0.77 if self._riffle_count > 0 else 1.0

        if t <= t_pull_end:
            self._paint_pull_to_cover(p, t / t_pull_end, closed_board)
        elif t <= t_cover_hold_end:
            hold_u = (t - t_pull_end) / max(0.001, t_cover_hold_end - t_pull_end)
            # Subtle breathing lift that starts & ends at exact 0.000px so boundaries are seamless
            lift_y = -math.sin(hold_u * math.pi) * 2.5
            r = closed_board.translated(0.0, lift_y)
            self._paint_closed_cover_shadow(p, r, 1.0)
            self._blit_cover(p, r)
        elif t <= t_open_end:
            u = _ease_in_out_sine(
                (t - t_cover_hold_end) / max(0.001, t_open_end - t_cover_hold_end)
            )
            self._paint_cover_opening(p, u, closed_board, s)
        else:
            u = (t - t_open_end) / max(0.001, 1.0 - t_open_end)
            self._paint_page_riffle(p, u, s)

        p.end()

    def _paint_pull_to_cover(self, p: QPainter, u: float, closed_board: QRectF) -> None:
        if self._started_front:
            k = _ease_in_out_cubic(u)
            arc_y = -math.sin(k * math.pi) * 18.0
            rect = QRectF(
                _lerp(self._spine_rect.x(), closed_board.x(), k),
                _lerp(self._spine_rect.y(), closed_board.y(), k) + arc_y,
                _lerp(self._spine_rect.width(), closed_board.width(), k),
                _lerp(self._spine_rect.height(), closed_board.height(), k),
            )
            self._paint_closed_cover_shadow(p, rect, 0.72 + 0.28 * k)
            self._blit_cover(p, rect)
            return

        # 0..0.30: gently draw straight up out of the shelf slot
        # 0.30..1.0: glide along an arc to center while rotating smoothly from spine -> front cover
        if u < 0.30:
            k = _ease_out_cubic(u / 0.30)
            rect = QRectF(
                self._spine_rect.x(),
                self._spine_rect.y() - 28.0 * k,
                self._spine_rect.width(),
                self._spine_rect.height(),
            )
            self._paint_closed_cover_shadow(p, rect, 0.35 + 0.35 * k)
            self._blit_spine(p, rect)
            return

        k = _ease_in_out_cubic((u - 0.30) / 0.70)
        lifted = QRectF(
            self._spine_rect.x(),
            self._spine_rect.y() - 28.0,
            self._spine_rect.width(),
            self._spine_rect.height(),
        )
        arc_y = -math.sin(k * math.pi) * 20.0
        cx = _lerp(lifted.center().x(), closed_board.center().x(), k)
        cy = _lerp(lifted.center().y(), closed_board.center().y(), k) + arc_y
        h = _lerp(lifted.height(), closed_board.height(), k)

        angle = k * (math.pi / 2.0)
        spine_w = max(0.0, lifted.width() * math.cos(angle))
        front_w = max(0.0, closed_board.width() * math.sin(angle))
        total_w = spine_w + front_w

        left_x = cx - total_w / 2.0
        top_y = cy - h / 2.0
        full_rect = QRectF(left_x, top_y, total_w, h)
        self._paint_closed_cover_shadow(p, full_rect, 0.70 + 0.30 * k)

        if spine_w > 0.75:
            self._blit_spine(p, QRectF(left_x, top_y, spine_w, h))
        if front_w > 0.75:
            self._blit_cover(p, QRectF(left_x + spine_w, top_y, front_w, h))

    def _paint_closed_cover_shadow(self, p: QPainter, rect: QRectF, strength: float) -> None:
        draw_soft_shadow(
            p,
            rect,
            radius=6.0,
            spread=24.0 * strength,
            dx=2.0 * strength,
            dy=14.0 * strength,
            opacity=0.28 * strength,
        )

    def _paint_cover_opening(
        self,
        p: QPainter,
        u: float,
        closed_board: QRectF,
        spread_rect: QRectF,
    ) -> None:
        """Swing front cover 0 -> 180 deg around the spine with pixel-exact board alignment."""
        half_w = spread_rect.width() / 2.0
        h = spread_rect.height()
        top_y = spread_rect.top()
        board_w = self._board_w
        board_h = self._board_h
        board_top = top_y - 8.0

        pal = current_palette()
        dark = is_dark_theme()
        board_col = QColor(self._design.front.bg_color)
        if dark:
            board_col = board_col.darker(135)
        paper_col = QColor(pal.paper_bg if dark else self._design.interior.paper_color)
        edge_col = QColor(pal.page_edge_fallback if dark else self._design.interior.page_edge_color)
        endpaper_col = QColor(pal.endpaper_bg)
        page_border_col = QColor(pal.page_border)

        # Spine glides smoothly from closed_board.left() -> spread_rect.center().x()
        spine_x = _lerp(closed_board.left(), spread_rect.center().x(), u)

        right_page = QRectF(spine_x, top_y, half_w, h)
        right_board = QRectF(spine_x, board_top, board_w, board_h)

        angle = u * math.pi
        cos_a = math.cos(angle)  # +1 -> 0 -> -1
        sin_a = math.sin(angle)
        edge_x = spine_x + board_w * cos_a
        lift = sin_a * min(16.0, h * 0.025)

        # Soft desk shadow expands continuously from closed_board shadow -> full open book shadow
        shadow_left = min(spine_x, edge_x)
        shadow_rect = QRectF(
            shadow_left,
            board_top,
            (spine_x + board_w) - shadow_left,
            board_h,
        )
        draw_soft_shadow(
            p,
            shadow_rect,
            radius=6.5,
            spread=_lerp(24.0, 28.0, u),
            dx=_lerp(2.0, 0.0, u),
            dy=14.0,
            opacity=0.28,
        )

        # Right hardcover board (matches BookView board_rect color & exact footprint at u=0)
        p.setBrush(board_col)
        p.setPen(QPen(QColor(0, 0, 0, 46), 1.0))
        p.drawRoundedRect(right_board, 6, 6)

        # Inner endpaper margin + stepped right page-edge stack
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(endpaper_col)
        p.drawRoundedRect(right_page.adjusted(0, -4, 6, 4), 4, 4)
        p.setBrush(edge_col)
        p.drawRect(QRectF(right_page.right(), top_y + 2, 5.0, h - 4))

        # Right ivory page (shows real target spread right half when landing on this spread!)
        p.setBrush(paper_col)
        p.setPen(QPen(page_border_col, 1.0))
        p.drawRoundedRect(right_page, 3, 3)

        show_real_spread = self._riffle_count == 0 or self._reverse
        if show_real_spread:
            self._blit_snapshot_half(p, right_page, side="right")
        else:
            # Soft spine curvature shade on right page
            rc = QLinearGradient(spine_x, 0, right_page.right(), 0)
            rc.setColorAt(0.0, QColor(32, 22, 12, 56))
            rc.setColorAt(0.10, QColor(42, 32, 22, 14))
            rc.setColorAt(0.28, QColor(255, 255, 255, 0))
            p.fillRect(right_page.adjusted(0, 1, -1, -1), rc)

        if cos_a >= 0.0:
            # 0° -> 90°: Pre-rendered front cover foreshortens smoothly around the spine
            cw = max(1.0, edge_x - spine_x)
            cover_r = QRectF(spine_x, board_top - lift * 0.30, cw, board_h)
            self._blit_cover(p, cover_r)

            # Soft shadow cast by the rising front cover onto the revealed right page
            sh_w = max(10.0, half_w * 0.26 * sin_a)
            sh_grad = QLinearGradient(edge_x, 0, edge_x + sh_w, 0)
            sh_grad.setColorAt(0.0, QColor(30, 22, 14, int(96 * sin_a)))
            sh_grad.setColorAt(1.0, QColor(30, 22, 14, 0))
            p.fillRect(QRectF(edge_x, top_y, sh_w, h).intersected(right_page), sh_grad)
        else:
            # 90° -> 180°: Inside front hardcover lands smoothly onto the left side of the desk
            open_board_w = max(1.0, spine_x - edge_x)
            left_board = QRectF(edge_x, board_top, open_board_w, board_h)
            p.setBrush(board_col)
            p.setPen(QPen(QColor(0, 0, 0, 46), 1.0))
            p.drawRoundedRect(left_board, 6, 6)

            # Left page / inside endpaper surface foreshortening smoothly with the opening cover
            open_page_w = max(1.0, half_w * (-cos_a))
            page_edge_x = spine_x - open_page_w
            left_page = QRectF(page_edge_x, top_y, open_page_w, h)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(endpaper_col)
            p.drawRoundedRect(left_page.adjusted(-6 * (-cos_a), -4, 0, 4), 4, 4)

            leaf_path = QPainterPath()
            leaf_path.moveTo(spine_x, top_y)
            leaf_path.lineTo(page_edge_x, top_y - lift * 0.30)
            leaf_path.lineTo(page_edge_x, top_y + h - lift * 0.14)
            leaf_path.lineTo(spine_x, top_y + h)
            leaf_path.closeSubpath()

            inside_fill = paper_col if self._reverse else endpaper_col
            p.fillPath(leaf_path, inside_fill)
            if show_real_spread and open_page_w > 3.0:
                p.save()
                p.setClipPath(leaf_path)
                self._blit_snapshot_half(
                    p,
                    QRectF(page_edge_x, top_y - lift * 0.22, open_page_w, h),
                    side="left",
                )
                p.restore()

            p.setPen(QPen(page_border_col, 1.0))
            p.drawPath(leaf_path)

            # Turning cover shadow softens smoothly to 0 as cover settles flat on the desk
            fold = QLinearGradient(page_edge_x, 0, spine_x, 0)
            fold.setColorAt(0.0, QColor(255, 255, 255, int(22 * sin_a)))
            fold.setColorAt(0.84, QColor(40, 30, 20, int(12 * sin_a)))
            fold.setColorAt(1.0, QColor(30, 20, 12, int(48 * sin_a)))
            p.fillPath(leaf_path, fold)

            # Center spine headband & tailband forming cleanly
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._design.spine.headband_color))
            p.drawRoundedRect(QRectF(spine_x - 10, top_y - 4, 20, 5), 2, 2)
            p.drawRoundedRect(QRectF(spine_x - 10, top_y + h - 1, 20, 5), 2, 2)

        if self._has_ribbon and u > 0.72 and self._riffle_count == 0 and not show_real_spread:
            ribbon_u = (u - 0.72) / 0.28
            draw_ribbon_tail(
                p,
                spine_x - 5,
                top_y - 2,
                top_y + (h + 24) * ribbon_u,
                width=10.0,
                color_hex=self._design.spine.ribbon_color,
            )

    def _paint_page_riffle(self, p: QPainter, u: float, s: QRectF) -> None:
        """Crisp multi-page riffle transitioning smoothly from endpaper -> real target spread."""
        spine_x = s.center().x()
        half_w = s.width() / 2.0
        top_y = s.top()
        bot_y = s.bottom()
        h = s.height()
        pal = current_palette()
        dark = is_dark_theme()
        board_col = QColor(self._design.front.bg_color)
        if dark:
            board_col = board_col.darker(135)
        paper_col = QColor(pal.paper_bg if dark else self._design.interior.paper_color)
        edge_col = QColor(pal.page_edge_fallback if dark else self._design.interior.page_edge_color)
        endpaper_col = QColor(pal.endpaper_bg)
        page_border_col = QColor(pal.page_border)
        board_rect = s.adjusted(-11, -8, 11, 8)

        dark = is_dark_theme()
        draw_soft_shadow(
            p,
            board_rect,
            radius=6.5,
            spread=34.0 if dark else 28.0,
            dx=0.0,
            dy=16.0 if dark else 14.0,
            opacity=0.62 if dark else 0.28,
        )

        p.setBrush(board_col)
        p.setPen(QPen(QColor(0, 0, 0, 46), 1.0))
        p.drawRoundedRect(board_rect, 6, 6)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(endpaper_col)
        p.drawRoundedRect(s.adjusted(-6, -4, 6, 4), 4, 4)

        # Left page-edge stack grows continuously from 0 -> 5px as pages flip onto the left
        left_edge_w = 5.0 * _ease_out_cubic(min(1.0, u * 1.4))
        p.setBrush(edge_col)
        if left_edge_w > 0.3:
            p.drawRect(QRectF(s.left() - left_edge_w, top_y + 2, left_edge_w, h - 4))
        p.drawRect(QRectF(s.right(), top_y + 2, 5.0, h - 4))

        # Base open paper spread
        p.setBrush(paper_col)
        p.setPen(QPen(page_border_col, 1.0))
        p.drawRoundedRect(s, 3, 3)

        left_half = QRectF(s.left(), top_y, half_w, h)
        right_half = QRectF(spine_x, top_y, half_w, h)

        n = max(1, self._riffle_count)
        first_mid = (0.0 + 0.5 * 1.55) / (n + 0.7)
        last_start = (n - 1) / (n + 0.7)
        last_mid = (n - 1 + 0.5 * 1.55) / (n + 0.7)

        # Left side stays endpaper until the first riffling page lands on it (zero snap!)
        if u < first_mid:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(endpaper_col)
            p.drawRect(left_half.adjusted(1, 1, 0, -1))
        elif u >= last_mid:
            self._blit_snapshot_half(p, left_half, side="left")

        # Right side reveals the real target page as soon as the final turning leaf lifts off it
        if u >= last_start:
            self._blit_snapshot_half(p, right_half, side="right")

        gutter = QLinearGradient(spine_x - 28, 0, spine_x + 28, 0)
        gutter.setColorAt(0.0, QColor(42, 32, 22, 0))
        gutter.setColorAt(0.5, QColor(32, 22, 12, 56))
        gutter.setColorAt(1.0, QColor(42, 32, 22, 0))
        p.fillRect(QRectF(spine_x - 28, top_y + 1, 56, h - 2), gutter)

        # Overlapping turning leaves riffling smoothly across the spine
        for i in range(n):
            start_u = i / (n + 0.7)
            span = 1.55 / (n + 0.7)
            local = (u - start_u) / span
            if local <= 0.0 or local >= 1.0:
                continue
            angle = _ease_in_out_sine(local) * math.pi
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            edge_x = spine_x + half_w * cos_a
            lift = sin_a * min(20.0, h * 0.032)

            sh_w = max(10.0, half_w * 0.22 * sin_a)
            sh_r = (
                QRectF(edge_x, top_y, sh_w, h)
                if edge_x >= spine_x
                else QRectF(edge_x - sh_w, top_y, sh_w, h)
            )
            sh_grad = QLinearGradient(edge_x, 0, edge_x + (sh_w if edge_x >= spine_x else -sh_w), 0)
            sh_grad.setColorAt(0.0, QColor(30, 22, 14, int(80 * sin_a)))
            sh_grad.setColorAt(1.0, QColor(30, 22, 14, 0))
            p.fillRect(sh_r.intersected(s), sh_grad)

            leaf = QPainterPath()
            leaf.moveTo(QPointF(spine_x, top_y))
            leaf.lineTo(QPointF(edge_x, top_y - lift))
            leaf.lineTo(QPointF(edge_x, bot_y - lift * 0.45))
            leaf.lineTo(QPointF(spine_x, bot_y))
            leaf.closeSubpath()

            p.fillPath(leaf, paper_col if local < 0.5 else paper_col.darker(102))

            # Render the real left target page on the underside of the final landing leaf
            if i == n - 1 and local >= 0.5:
                leaf_w = abs(edge_x - spine_x)
                if leaf_w > 2.0:
                    p.save()
                    p.setClipPath(leaf)
                    self._blit_snapshot_half(
                        p,
                        QRectF(min(spine_x, edge_x), top_y - lift * 0.5, leaf_w, h),
                        side="left",
                    )
                    p.restore()

            light = QLinearGradient(spine_x, 0, edge_x, 0)
            light.setColorAt(0.0, QColor(30, 22, 14, int(64 * sin_a + 14)))
            light.setColorAt(0.38, QColor(255, 255, 255, int(44 * sin_a)))
            light.setColorAt(1.0, QColor(40, 30, 20, int(34 * sin_a)))
            p.fillPath(leaf, light)
            p.setPen(QPen(QColor(145, 132, 114, int(105 + 55 * sin_a)), 1.0))
            p.drawPath(leaf)

        # Headband & tailband matching BookView
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._design.spine.headband_color))
        p.drawRoundedRect(QRectF(spine_x - 10, top_y - 4, 20, 5), 2, 2)
        p.drawRoundedRect(QRectF(spine_x - 10, bot_y - 1, 20, 5), 2, 2)

        if self._has_ribbon:
            ribbon_u = _ease_out_cubic(min(1.0, u * 1.15))
            draw_ribbon_tail(
                p,
                spine_x - 5,
                top_y - 2,
                top_y + (h + 24) * ribbon_u,
                width=10.0,
                color_hex=self._design.spine.ribbon_color,
            )


class ShelfAnimationPlugin:
    """Provides smooth, tactile cover-first open -> endpaper -> riffle and close animations."""

    name = "shelf_animation"

    def __init__(self, duration_ms: int = 1350) -> None:
        self.duration_ms = duration_ms
        self._active: ShelfPullOverlay | None = None

    def animate_open(
        self,
        host: Any,
        spine_rect: QRectF,
        book: Book,
        on_finished: Callable[[], None],
        *,
        target_page: int = 0,
        spread_snapshot: QPixmap | None = None,
    ) -> None:
        self._run(
            host,
            spine_rect,
            book,
            target_page=target_page,
            reverse=False,
            spread_snapshot=spread_snapshot,
            on_finished=on_finished,
        )

    def animate_close(
        self,
        host: Any,
        spine_rect: QRectF,
        book: Book,
        on_finished: Callable[[], None],
        *,
        spread_snapshot: QPixmap | None = None,
    ) -> None:
        self._run(
            host,
            spine_rect,
            book,
            target_page=0,
            reverse=True,
            spread_snapshot=spread_snapshot,
            on_finished=on_finished,
        )

    def _run(
        self,
        host: Any,
        spine_rect: QRectF,
        book: Book,
        *,
        target_page: int,
        reverse: bool,
        spread_snapshot: QPixmap | None,
        on_finished: Callable[[], None],
    ) -> None:
        if self._active is not None:
            on_finished()
            return
        try:
            target = host.expected_book_rect(book)
        except TypeError:
            target = host.expected_book_rect()
        if spine_rect.width() <= 1 or target.width() <= 1:
            on_finished()
            return

        def _done() -> None:
            self._active = None
            on_finished()

        overlay = ShelfPullOverlay(
            parent=host,
            spine_rect=spine_rect,
            target_rect=target,
            book=book,
            target_page=target_page,
            reverse=reverse,
            duration_ms=self.duration_ms,
            spread_snapshot=spread_snapshot,
            on_finished=_done,
        )
        self._active = overlay
        overlay.start()

    def register(self, manager: PluginManager) -> None:
        manager.state.shelf_animator = self

    def unregister(self, manager: PluginManager) -> None:
        if manager.state.shelf_animator is self:
            manager.state.shelf_animator = None


def create_plugin() -> ShelfAnimationPlugin:
    return ShelfAnimationPlugin()
