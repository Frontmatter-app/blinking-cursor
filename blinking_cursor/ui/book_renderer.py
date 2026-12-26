"""Shared physical book renderer: shadows, materials, shapes, foil, ornaments, covers, spines."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from blinking_cursor.core.design import (
    AlignKey,
    BookDesign,
    CanvasShapeItem,
    CoverSideDesign,
    MaterialKey,
    PatternKey,
    TextBoxItem,
    design_of,
)
from blinking_cursor.core.models import Book
from blinking_cursor.ui.theme import is_dark_theme

AssetResolver = Callable[[Book, str], Path | None]

_PIXMAP_CACHE: dict[tuple[str, float], QPixmap] = {}


def _load_pixmap(path: Path | None) -> QPixmap | None:
    if path is None or not path.is_file():
        return None
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    key = (str(path), mtime)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(str(path))
    if pm.isNull():
        return None
    if len(_PIXMAP_CACHE) > 48:
        _PIXMAP_CACHE.clear()
    _PIXMAP_CACHE[key] = pm
    return pm


def _qt_align(align: AlignKey) -> Qt.AlignmentFlag:
    if align == "left":
        return Qt.AlignmentFlag.AlignLeft
    if align == "right":
        return Qt.AlignmentFlag.AlignRight
    return Qt.AlignmentFlag.AlignHCenter


def draw_soft_shadow(
    p: QPainter,
    rect: QRectF,
    *,
    radius: float = 6.0,
    spread: float = 20.0,
    dx: float = 0.0,
    dy: float = 10.0,
    opacity: float = 0.24,
) -> None:
    """Paint a fast, smooth 5-ring feathered ambient + tight contact shadow."""
    if rect.width() < 2 or rect.height() < 2 or opacity <= 0.0:
        return

    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    dark = is_dark_theme()
    rgb = (0, 0, 0) if dark else (28, 20, 12)
    contact_rgb = (0, 0, 0) if dark else (24, 17, 10)
    eff_opacity = min(0.95, opacity * (1.75 if dark else 1.0))

    rings = (
        ((1.15, 0.08), (0.82, 0.14), (0.50, 0.22), (0.24, 0.34))
        if dark
        else ((1.0, 0.06), (0.72, 0.10), (0.46, 0.16), (0.24, 0.24))
    )
    for frac, weight in rings:
        pad = spread * frac
        alpha = min(215, int(255 * eff_opacity * weight))
        if alpha <= 0:
            continue
        r = rect.translated(dx * frac, dy * frac).adjusted(-pad * 0.7, -pad * 0.3, pad * 0.7, pad)
        p.setBrush(QColor(*rgb, alpha))
        p.drawRoundedRect(r, radius + pad * 0.45, radius + pad * 0.45)

    contact_cap = 195 if dark else 88
    contact_alpha = int(255 * eff_opacity * (0.78 if dark else 0.62))
    p.setBrush(QColor(*contact_rgb, min(contact_cap, contact_alpha)))
    p.drawRoundedRect(
        rect.translated(dx * 0.15, max(2.0, dy * 0.28)).adjusted(-1.5, 0, 1.5, 2.5),
        radius,
        radius,
    )
    p.restore()


_MATERIAL_TILE_CACHE: dict[MaterialKey, QPixmap] = {}


def _get_material_tile(material: MaterialKey) -> QPixmap | None:
    """Return a small tiled texture pixmap for instant O(1) brush fills (zero per-frame loops)."""
    if material == "matte":
        return None
    cached = _MATERIAL_TILE_CACHE.get(material)
    if cached is not None:
        return cached

    size = 32
    tile = QPixmap(size, size)
    tile.fill(Qt.GlobalColor.transparent)
    tp = QPainter(tile)
    if material == "cloth":
        tp.setPen(QPen(QColor(255, 255, 255, 11), 1.0))
        for y in range(0, size, 3):
            tp.drawLine(0, y, size, y)
    elif material == "linen":
        tp.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
        for y in range(0, size, 3):
            tp.drawLine(0, y, size, y)
        tp.setPen(QPen(QColor(0, 0, 0, 14), 1.0))
        for x in range(0, size, 4):
            tp.drawLine(x, 0, x, size)
    elif material == "leather":
        tp.setPen(Qt.PenStyle.NoPen)
        tp.setBrush(QColor(0, 0, 0, 12))
        for row, y in enumerate(range(2, size, 6)):
            offset = 0 if row % 2 == 0 else 4
            for x in range(offset, size, 8):
                tp.drawEllipse(QPointF(x + 2, y + 1), 1.4, 1.0)
    elif material == "kraft":
        tp.setPen(QPen(QColor(70, 48, 26, 16), 1.0))
        for y in range(3, size, 8):
            tp.drawLine(0, y, size, y + 1)
    tp.end()
    _MATERIAL_TILE_CACHE[material] = tile
    return tile


def draw_material_texture(p: QPainter, rect: QRectF, material: MaterialKey) -> None:
    """Apply subtle tactile bookbinding material texture using cached tiled QPixmap (O(1) speed)."""
    if material == "matte" or rect.width() < 6 or rect.height() < 6:
        return

    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(rect, 3, 3)
    p.setClipPath(clip)

    if material == "leather":
        vig = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        vig.setColorAt(0.0, QColor(255, 255, 255, 18))
        vig.setColorAt(0.45, QColor(0, 0, 0, 0))
        vig.setColorAt(1.0, QColor(0, 0, 0, 48))
        p.fillRect(rect, vig)

    tile = _get_material_tile(material)
    if tile is not None:
        p.drawTiledPixmap(rect.toRect(), tile)

    p.restore()


def draw_pattern(
    p: QPainter,
    rect: QRectF,
    pattern: PatternKey,
    accent_hex: str,
) -> None:
    """Paint a subtle physical bookbinding pattern clipped to rect."""
    if pattern == "none" or rect.width() < 4 or rect.height() < 4:
        return

    accent = QColor(accent_hex)
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(rect, 3, 3)
    p.setClipPath(clip)

    if pattern == "linen":
        pen_h = QPen(QColor(accent.red(), accent.green(), accent.blue(), 22), 1.0)
        pen_v = QPen(QColor(accent.red(), accent.green(), accent.blue(), 16), 1.0)
        p.setPen(pen_h)
        y = rect.top()
        while y < rect.bottom():
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += 4.0
        p.setPen(pen_v)
        x = rect.left()
        while x < rect.right():
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += 5.0
    elif pattern == "stripes":
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 34), 3.0))
        step = 14.0
        x = rect.left() - rect.height()
        while x < rect.right() + rect.height():
            p.drawLine(
                QPointF(x, rect.top()),
                QPointF(x + rect.height() * 0.65, rect.bottom()),
            )
            x += step
    elif pattern == "dots":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 42))
        step = 13.0
        y = rect.top() + 7.0
        row = 0
        while y < rect.bottom():
            x = rect.left() + (7.0 if row % 2 == 0 else 13.5)
            while x < rect.right():
                p.drawEllipse(QPointF(x, y), 1.6, 1.6)
                x += step
            y += step
            row += 1
    elif pattern == "diamonds":
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 34), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        step = 20.0
        y = rect.top()
        while y < rect.bottom() + step:
            x = rect.left()
            while x < rect.right() + step:
                path = QPainterPath()
                path.moveTo(x, y - 8)
                path.lineTo(x + 8, y)
                path.lineTo(x, y + 8)
                path.lineTo(x - 8, y)
                path.closeSubpath()
                p.drawPath(path)
                x += step
            y += step
    elif pattern == "waves":
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 34), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        y = rect.top() + 10.0
        while y < rect.bottom() + 12.0:
            path = QPainterPath()
            x = rect.left()
            path.moveTo(x, y)
            while x < rect.right() + 16.0:
                path.quadTo(x + 6.0, y - 5.0, x + 12.0, y)
                path.quadTo(x + 18.0, y + 5.0, x + 24.0, y)
                x += 24.0
            p.drawPath(path)
            y += 16.0
    elif pattern == "frame":
        inset = min(14.0, rect.width() * 0.1)
        r1 = rect.adjusted(inset, inset, -inset, -inset)
        r2 = r1.adjusted(4, 4, -4, -4)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 75), 1.4))
        p.drawRect(r1)
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 42), 0.9))
        p.drawRect(r2)

    p.restore()


def draw_ribbon_tail(
    p: QPainter,
    x: float,
    top_y: float,
    bottom_y: float,
    width: float = 9.0,
    color_hex: str = "#b83a2d",
) -> None:
    """Draw a tactile grosgrain ribbon in custom color with a swallowtail V-notch."""
    notch = min(6.0, max(1.5, (bottom_y - top_y) * 0.35))
    path = QPainterPath()
    path.moveTo(x, top_y)
    path.lineTo(x + width, top_y)
    path.lineTo(x + width, bottom_y)
    path.lineTo(x + width / 2.0, bottom_y - notch)
    path.lineTo(x, bottom_y)
    path.closeSubpath()

    base = QColor(color_hex)
    grad = QLinearGradient(x, 0, x + width, 0)
    grad.setColorAt(0.0, base.darker(135))
    grad.setColorAt(0.32, base.lighter(116))
    grad.setColorAt(0.68, base)
    grad.setColorAt(1.0, base.darker(150))
    p.fillPath(path, grad)


def item_rect_in_surface(item: TextBoxItem | CanvasShapeItem, surface: QRectF) -> QRectF:
    """Map an item's normalized 0..1 coordinates into a surface QRectF."""
    return QRectF(
        surface.left() + item.x * surface.width(),
        surface.top() + item.y * surface.height(),
        item.w * surface.width(),
        item.h * surface.height(),
    )


def _draw_shape_item(p: QPainter, surface: QRectF, item: CanvasShapeItem) -> None:
    r = item_rect_in_surface(item, surface)
    col = QColor(item.color)
    p.save()
    p.setOpacity(item.opacity)
    if abs(item.rotation) > 0.1:
        p.translate(r.center())
        p.rotate(item.rotation)
        p.translate(-r.center())

    if item.kind == "line":
        pen = QPen(col, item.stroke_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
    elif item.kind == "double_line":
        pen = QPen(col, max(1.0, item.stroke_width * 0.75))
        p.setPen(pen)
        gap = max(2.2, min(5.0, r.height() * 0.35))
        cy = r.center().y()
        p.drawLine(QPointF(r.left(), cy - gap / 2.0), QPointF(r.right(), cy - gap / 2.0))
        p.drawLine(QPointF(r.left(), cy + gap / 2.0), QPointF(r.right(), cy + gap / 2.0))
    elif item.kind == "rect":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(r, 2, 2)
    elif item.kind == "outline_rect":
        p.setPen(QPen(col, item.stroke_width))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 2, 2)
    elif item.kind == "circle":
        p.setPen(QPen(col, item.stroke_width))
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 42))
        p.drawEllipse(r)
    p.restore()


def _draw_styled_text(p: QPainter, r: QRectF, item: TextBoxItem, flags: Qt.AlignmentFlag) -> None:
    """Draw text with optional metallic foil, deboss, or emboss bookbinding finish."""
    if item.finish == "deboss":
        p.setPen(QColor(255, 255, 255, 55))
        p.drawText(r.translated(0, 1.2), flags, item.text)
        p.setPen(QColor(0, 0, 0, 145))
        p.drawText(r.translated(0, -0.8), flags, item.text)
        p.setPen(QColor(item.color))
        p.drawText(r, flags, item.text)
    elif item.finish == "emboss":
        p.setPen(QColor(0, 0, 0, 95))
        p.drawText(r.translated(1.0, 1.4), flags, item.text)
        p.setPen(QColor(255, 255, 255, 85))
        p.drawText(r.translated(-0.6, -0.6), flags, item.text)
        p.setPen(QColor(item.color))
        p.drawText(r, flags, item.text)
    elif item.finish in ("foil_gold", "foil_silver"):
        p.setPen(QColor(0, 0, 0, 75))
        p.drawText(r.translated(0.8, 1.0), flags, item.text)
        foil_grad = QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
        if item.finish == "foil_gold":
            foil_grad.setColorAt(0.0, QColor("#f5e2a8"))
            foil_grad.setColorAt(0.45, QColor("#d9b45b"))
            foil_grad.setColorAt(0.7, QColor("#fbf0c4"))
            foil_grad.setColorAt(1.0, QColor("#b38a34"))
        else:
            foil_grad.setColorAt(0.0, QColor("#f2f4f7"))
            foil_grad.setColorAt(0.45, QColor("#b8c0cc"))
            foil_grad.setColorAt(0.7, QColor("#ffffff"))
            foil_grad.setColorAt(1.0, QColor("#8c95a3"))
        pen = QPen()
        pen.setBrush(foil_grad)
        p.setPen(pen)
        p.drawText(r, flags, item.text)
    else:
        p.setPen(QColor(item.color))
        p.drawText(r, flags, item.text)


def _draw_cover_layers(
    p: QPainter,
    surface: QRectF,
    shapes: list[CanvasShapeItem],
    texts: list[TextBoxItem],
    *,
    hidden_item_id: str | None = None,
) -> None:
    if surface.width() < 42.0 or surface.height() < 40.0:
        return
    scale = max(0.38, min(1.6, surface.height() / 360.0))
    layers: list[tuple[int, str, Any]] = [
        *((s.z_index, "shape", s) for s in shapes),
        *((t.z_index, "text", t) for t in texts),
    ]
    layers.sort(key=lambda entry: entry[0])

    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(surface, 3, 3)
    p.setClipPath(clip)

    for _, kind, item in layers:
        if kind == "shape":
            _draw_shape_item(p, surface, item)
        else:
            if item.id == hidden_item_id or not item.text:
                continue
            r = item_rect_in_surface(item, surface)
            font = QFont(item.font_family)
            font.setPointSizeF(max(7.0, item.font_size * scale))
            font.setBold(item.bold)
            font.setItalic(item.italic)
            p.save()
            p.setOpacity(item.opacity)
            if abs(item.rotation) > 0.1:
                p.translate(r.center())
                p.rotate(item.rotation)
                p.translate(-r.center())
            p.setFont(font)
            flags = _qt_align(item.align) | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
            _draw_styled_text(p, r, item, flags)
            p.restore()

    p.restore()


def _draw_cover_image(
    p: QPainter,
    rect: QRectF,
    side: CoverSideDesign,
    pm: QPixmap,
) -> None:
    if side.image_fit == "cover":
        target = rect
    elif side.image_fit == "top":
        target = QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.56)
    else:
        pad_x = max(12.0, rect.width() * 0.14)
        pad_top = max(16.0, rect.height() * 0.10)
        target = QRectF(
            rect.left() + pad_x,
            rect.top() + pad_top,
            rect.width() - 2 * pad_x,
            rect.height() * 0.44,
        )

    if target.width() < 8 or target.height() < 8:
        return

    p.save()
    p.setOpacity(side.image_opacity)
    rad = 3 if side.image_fit == "framed" else 4
    clip = QPainterPath()
    clip.addRoundedRect(target, rad, rad)
    p.setClipPath(clip)

    src_ratio = pm.width() / max(1, pm.height())
    dst_ratio = target.width() / max(1.0, target.height())
    if src_ratio > dst_ratio:
        src_h = pm.height()
        src_w = src_h * dst_ratio
        src_x = (pm.width() - src_w) / 2.0
        src_y = 0.0
    else:
        src_w = pm.width()
        src_h = src_w / dst_ratio
        src_x = 0.0
        src_y = (pm.height() - src_h) / 2.0

    p.drawPixmap(target, pm, QRectF(src_x, src_y, src_w, src_h))

    if side.image_fit == "cover":
        scrim = QLinearGradient(0, target.top(), 0, target.bottom())
        scrim.setColorAt(0.0, QColor(0, 0, 0, 40))
        scrim.setColorAt(0.55, QColor(0, 0, 0, 12))
        scrim.setColorAt(1.0, QColor(0, 0, 0, 100))
        p.fillRect(target, scrim)
    p.restore()

    if side.image_fit == "framed":
        p.setPen(QPen(QColor(0, 0, 0, 45), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(target, 3, 3)


def draw_spine(
    p: QPainter,
    rect: QRectF,
    book: Book,
    *,
    design: BookDesign | None = None,
    lift: float = 0.0,
    hidden_item_id: str | None = None,
    draw_shadow: bool = True,
) -> None:
    """Render a book's cloth/leather spine with raised hubs, ribbon color, shapes, and text."""
    if rect.width() < 1.5 or rect.height() < 4.0:
        return

    d = design or design_of(book)
    sp = d.spine

    if draw_shadow:
        draw_soft_shadow(
            p,
            rect,
            radius=2.0,
            spread=6.0 + lift * 0.45,
            dx=2.0 + lift * 0.2,
            dy=2.0 + lift * 0.35,
            opacity=0.22 + min(0.14, lift * 0.008),
        )

    base = QColor(sp.bg_color)
    if lift > 1.0:
        base = base.lighter(104)
    p.setBrush(base)
    p.setPen(QPen(QColor(0, 0, 0, 34), 1.0))
    p.drawRoundedRect(rect, 2, 2)

    draw_material_texture(p, rect, sp.material)
    draw_pattern(p, rect, sp.pattern, sp.accent_color)

    cloth_grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
    cloth_grad.setColorAt(0.0, QColor(0, 0, 0, 62))
    cloth_grad.setColorAt(0.15, QColor(255, 255, 255, 34))
    cloth_grad.setColorAt(0.32, QColor(255, 255, 255, 10))
    cloth_grad.setColorAt(0.58, QColor(0, 0, 0, 0))
    cloth_grad.setColorAt(1.0, QColor(0, 0, 0, 50))
    p.fillRect(rect, cloth_grad)

    if rect.width() < 12.0:
        return

    # Raised leather spine hubs/bands
    if sp.raised_bands:
        for frac in (0.10, 0.24, 0.76, 0.90):
            by = rect.top() + rect.height() * frac
            hub = QLinearGradient(0, by - 3.5, 0, by + 3.5)
            hub.setColorAt(0.0, QColor(0, 0, 0, 60))
            hub.setColorAt(0.35, QColor(255, 255, 255, 55))
            hub.setColorAt(0.75, QColor(0, 0, 0, 35))
            hub.setColorAt(1.0, QColor(0, 0, 0, 75))
            p.fillRect(QRectF(rect.left() + 1, by - 3.5, rect.width() - 2, 7.0), hub)

    accent = QColor(sp.accent_color)
    if sp.style == "bands":
        band_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 145), 1.5)
        p.setPen(band_pen)
        for by in (rect.top() + 14, rect.top() + 21, rect.bottom() - 28, rect.bottom() - 21):
            p.drawLine(QPointF(rect.left() + 2, by), QPointF(rect.right() - 2, by))
    elif sp.style == "foil":
        p.setPen(QColor("#ecd391"))
        p.setFont(QFont("Georgia", 8))
        p.drawText(
            QRectF(rect.left(), rect.top() + 8, rect.width(), 16),
            Qt.AlignmentFlag.AlignCenter,
            "◆",
        )

    has_ribbon = book.metadata.get("ribbon_page") is not None
    has_text = has_ribbon or any(pg.content.strip() for pg in book.pages)
    if has_text:
        rw = min(7.0, rect.width() * 0.28)
        draw_ribbon_tail(
            p,
            rect.center().x() - rw / 2.0,
            rect.top(),
            rect.top() + (16.0 if has_ribbon else 12.0),
            width=rw,
            color_hex=sp.ribbon_color,
        )

    label_rect: QRectF | None = None
    if sp.style == "label" and rect.width() >= 28:
        label_rect = QRectF(
            rect.left() + 4,
            rect.top() + max(24.0, rect.height() * 0.12),
            rect.width() - 8,
            min(rect.height() * 0.72, rect.height() - 48.0),
        )
        p.setBrush(QColor("#f4ecda"))
        p.setPen(QPen(QColor(0, 0, 0, 36), 1.0))
        p.drawRoundedRect(label_rect, 1, 1)

    for sh in sp.shape_items:
        _draw_shape_item(p, rect, sh)

    scale = max(0.55, min(1.3, rect.height() / 320.0))
    for item in sp.text_items:
        if item.id == hidden_item_id or not item.text:
            continue
        r = item_rect_in_surface(item, rect)
        if label_rect is not None and item.role == "title":
            r = label_rect.adjusted(2, 8, -2, -8)
        font = QFont(item.font_family)
        pt = max(
            7.5,
            min(
                item.font_size * scale,
                rect.width() * 0.38 if r.height() > r.width() else item.font_size * scale,
            ),
        )
        font.setPointSizeF(pt)
        font.setBold(item.bold)
        font.setItalic(item.italic)
        p.save()
        p.setOpacity(item.opacity)
        p.setFont(font)

        if r.height() > r.width() * 1.15:
            fm = QFontMetricsF(font)
            elided = fm.elidedText(item.text, Qt.TextElideMode.ElideRight, max(12.0, r.height()))
            ink = (
                QColor("#2a2520")
                if (sp.style == "label" and item.role == "title")
                else QColor(item.color)
            )
            p.setPen(ink)
            p.translate(r.center())
            p.rotate(90 + item.rotation)
            p.drawText(
                QRectF(-r.height() / 2.0, -r.width() / 2.0, r.height(), r.width()),
                _qt_align(item.align) | Qt.AlignmentFlag.AlignVCenter,
                elided,
            )
        else:
            if abs(item.rotation) > 0.1:
                p.translate(r.center())
                p.rotate(item.rotation)
                p.translate(-r.center())
            flags = _qt_align(item.align) | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
            _draw_styled_text(p, r, item, flags)
        p.restore()


def draw_front_cover(
    p: QPainter,
    rect: QRectF,
    book: Book,
    *,
    design: BookDesign | None = None,
    asset_resolver: AssetResolver | None = None,
    show_page_edge: bool = True,
    show_ribbon_peek: bool = False,
    hidden_item_id: str | None = None,
) -> None:
    """Render the closed book's front cover with material, pattern, artwork, shapes, and text."""
    if rect.width() < 2.0 or rect.height() < 2.0:
        return

    d = design or design_of(book)
    front = d.front

    if show_ribbon_peek and rect.width() > 40:
        draw_ribbon_tail(
            p,
            rect.left() + rect.width() * 0.24,
            rect.bottom() - 4,
            rect.bottom() + 20,
            color_hex=d.spine.ribbon_color,
        )

    if show_page_edge and rect.width() > 24:
        edge_w = min(9.0, max(3.0, rect.width() * 0.025))
        edge_rect = QRectF(rect.right() - 2, rect.top() + 5, edge_w, rect.height() - 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(d.interior.page_edge_color))
        p.drawRoundedRect(edge_rect, 1, 1)
        p.setPen(QPen(QColor(0, 0, 0, 35), 0.8))
        for offset in (2.2, 4.4, 6.6):
            if offset < edge_w:
                p.drawLine(
                    QPointF(edge_rect.left() + offset, edge_rect.top() + 1),
                    QPointF(edge_rect.left() + offset, edge_rect.bottom() - 1),
                )

    p.setBrush(QColor(front.bg_color))
    p.setPen(QPen(QColor(0, 0, 0, 42), 1.0))
    p.drawRoundedRect(rect, 4, 4)

    draw_material_texture(p, rect, front.material)
    draw_pattern(p, rect, front.pattern, front.accent_color)

    pm = _load_pixmap(asset_resolver(book, front.image_path) if asset_resolver else None)
    if pm is not None:
        _draw_cover_image(p, rect, front, pm)

    sheen = QLinearGradient(rect.left(), 0, rect.right(), 0)
    sheen.setColorAt(0.0, QColor(0, 0, 0, 56))
    sheen.setColorAt(0.05, QColor(255, 255, 255, 28))
    sheen.setColorAt(0.10, QColor(0, 0, 0, 26))
    sheen.setColorAt(0.14, QColor(255, 255, 255, 14))
    sheen.setColorAt(0.85, QColor(0, 0, 0, 0))
    sheen.setColorAt(1.0, QColor(0, 0, 0, 32))
    p.fillRect(rect, sheen)

    if rect.width() < 48:
        return

    hinge_x = rect.left() + max(8.0, rect.width() * 0.065)
    p.setPen(QPen(QColor(0, 0, 0, 46), 1.2))
    p.drawLine(QPointF(hinge_x, rect.top() + 2), QPointF(hinge_x, rect.bottom() - 2))
    p.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
    p.drawLine(QPointF(hinge_x + 1.5, rect.top() + 2), QPointF(hinge_x + 1.5, rect.bottom() - 2))

    accent = QColor(front.accent_color)
    frame_rect = rect.adjusted(hinge_x - rect.left() + 14, 18, -16, -18)
    if front.show_frame and frame_rect.width() > 28 and frame_rect.height() > 44:
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 85), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(frame_rect)

    _draw_cover_layers(p, rect, front.shape_items, front.text_items, hidden_item_id=hidden_item_id)


def draw_back_cover(
    p: QPainter,
    rect: QRectF,
    book: Book,
    *,
    design: BookDesign | None = None,
    asset_resolver: AssetResolver | None = None,
    hidden_item_id: str | None = None,
) -> None:
    """Render the back cover with material, pattern, artwork, shapes, and text."""
    if rect.width() < 2.0 or rect.height() < 2.0:
        return

    d = design or design_of(book)
    back = d.back

    p.setBrush(QColor(back.bg_color))
    p.setPen(QPen(QColor(0, 0, 0, 42), 1.0))
    p.drawRoundedRect(rect, 4, 4)

    draw_material_texture(p, rect, back.material)
    draw_pattern(p, rect, back.pattern, back.accent_color)

    pm = _load_pixmap(asset_resolver(book, back.image_path) if asset_resolver else None)
    if pm is not None:
        _draw_cover_image(p, rect, back, pm)

    sheen = QLinearGradient(rect.left(), 0, rect.right(), 0)
    sheen.setColorAt(0.0, QColor(0, 0, 0, 32))
    sheen.setColorAt(0.86, QColor(255, 255, 255, 14))
    sheen.setColorAt(0.90, QColor(0, 0, 0, 26))
    sheen.setColorAt(0.95, QColor(255, 255, 255, 28))
    sheen.setColorAt(1.0, QColor(0, 0, 0, 56))
    p.fillRect(rect, sheen)

    hinge_x = rect.right() - max(8.0, rect.width() * 0.065)
    p.setPen(QPen(QColor(0, 0, 0, 46), 1.2))
    p.drawLine(QPointF(hinge_x, rect.top() + 2), QPointF(hinge_x, rect.bottom() - 2))

    accent = QColor(back.accent_color)
    frame_rect = rect.adjusted(16, 18, -(rect.right() - hinge_x + 14), -18)
    if back.show_frame and frame_rect.width() > 28 and frame_rect.height() > 44:
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 85), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(frame_rect)

    _draw_cover_layers(p, rect, back.shape_items, back.text_items, hidden_item_id=hidden_item_id)


def render_spine_pixmap(
    book: Book,
    width: int,
    height: int,
    *,
    dpr: float = 2.0,
    design: BookDesign | None = None,
) -> QPixmap:
    """Render a book spine once into a crisp HiDPI QPixmap (no shadow, for fast blitting)."""
    pad = 0
    pm = QPixmap(max(2, int(round(width * dpr))), max(2, int(round(height * dpr))))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    draw_spine(p, QRectF(pad, pad, width, height), book, design=design, lift=0.0, draw_shadow=False)
    p.end()
    return pm


def render_cover_pixmap(
    book: Book,
    width: int,
    height: int,
    *,
    dpr: float = 2.0,
    design: BookDesign | None = None,
    asset_resolver: AssetResolver | None = None,
    show_page_edge: bool = True,
    show_ribbon_peek: bool = False,
) -> QPixmap:
    """Render a book's front cover once into a crisp HiDPI QPixmap for 60fps animation."""
    extra_r = 10 if show_page_edge else 0
    extra_b = 22 if show_ribbon_peek else 0
    pm = QPixmap(
        max(2, int(round((width + extra_r) * dpr))),
        max(2, int(round((height + extra_b) * dpr))),
    )
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    draw_front_cover(
        p,
        QRectF(0, 0, width, height),
        book,
        design=design,
        asset_resolver=asset_resolver,
        show_page_edge=show_page_edge,
        show_ribbon_peek=show_ribbon_peek,
    )
    p.end()
    return pm


def cover_width_for_height(height: float, page_aspect: float) -> float:
    """Compute natural closed front-cover width from height and trim aspect ratio."""
    return max(108.0, round(height * page_aspect))


def spine_and_cover_widths(
    spine_w: float,
    cover_w: float,
    face_t: float,
) -> tuple[float, float]:
    """3D Y-rotation foreshortening from spine (face_t=0) to front cover (face_t=1)."""
    t = max(0.0, min(1.0, face_t))
    angle = t * (math.pi / 2.0)
    return max(0.0, spine_w * math.cos(angle)), max(0.0, cover_w * math.sin(angle))
