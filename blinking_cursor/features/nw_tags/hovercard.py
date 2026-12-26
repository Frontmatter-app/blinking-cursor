"""Floating hover card for @tag / @char / @location / ... story references."""

from __future__ import annotations

import contextlib
import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PyQt6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QEnterEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QWheelEvent,
)
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.nw_tags.parser import NW_TAG_KEY, NW_VALID_KEYS, RX_TAG_LINE, TagIndex
from blinking_cursor.ui.book_renderer import draw_soft_shadow
from blinking_cursor.ui.theme import current_palette, sans_font

_RX_BOLD = re.compile(r"\*\*(.+?)\*\*")
_RX_ITALIC = re.compile(r"(?<!\w)_(.+?)_(?!\w)")


@dataclass(frozen=True)
class ResolvedTagCard:
    """Data rendered inside the floating hover card for a hovered @tag reference."""

    tag_key: str
    title: str
    badge: str
    body_html: str
    action_label: str = "Open"
    on_open: Callable[[], None] | None = None
    on_pin_side: Callable[[], None] | None = None
    references: tuple[tuple[str, int], ...] = ()
    on_jump_page: Callable[[int], None] | None = None


def extract_tag_at_column(line: str, col: int) -> tuple[str, str] | None:
    """Return (keyword, tag_value) under character column `col` on a markdown line, if any."""
    leading = len(line) - len(line.lstrip())
    stripped = line[leading:]
    if not stripped.startswith("@"):
        return None
    m = RX_TAG_LINE.match(stripped)
    if not m:
        return None
    keyword = m.group(1).lower()
    if keyword not in NW_VALID_KEYS:
        return None

    val_start = leading + m.start(2)
    val_text = m.group(2)
    if not val_text.strip():
        return None

    if keyword == NW_TAG_KEY:
        pipe = val_text.find("|")
        tag_part = (val_text[:pipe] if pipe >= 0 else val_text).strip()
        if not tag_part or col < leading:
            return None
        return (keyword, tag_part)

    # Comma-separated references: "@char: Barikat, Daniel"
    parts = val_text.split(",")
    non_empty = [p.strip() for p in parts if p.strip()]
    if not non_empty:
        return None

    # Hovering over "@char: " on a single-tag line resolves that tag seamlessly
    if col < val_start:
        if len(non_empty) == 1 and col >= leading:
            return (keyword, non_empty[0])
        return None

    rel = col - val_start
    pos = 0
    for part in parts:
        end = pos + len(part)
        if pos <= rel <= end:
            token = part.strip()
            return (keyword, token) if token else None
        pos = end + 1
    return None


def _format_inline_html(text: str) -> str:
    escaped = html.escape(text)
    escaped = _RX_BOLD.sub(r"<strong>\1</strong>", escaped)
    escaped = _RX_ITALIC.sub(r"<em>\1</em>", escaped)
    return escaped


def build_card_body_html(markdown_text: str) -> str:
    """Format a Story Bible card or manuscript excerpt into compact HTML."""
    pal = current_palette()
    paras: list[str] = []
    relations: list[str] = []
    char_budget = 420
    used = 0

    for raw in markdown_text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("#") or s.startswith("%"):
            continue
        if s.lower().startswith("@relation:"):
            val = s.split(":", 1)[1].strip()
            if "|" in val:
                target, desc = (p.strip() for p in val.split("|", 1))
                relations.append(
                    f'<span style="color:{pal.tag_value};">{html.escape(target)}</span>'
                    f' <span style="color:{pal.ink_muted};">({html.escape(desc)})</span>'
                )
            elif val:
                relations.append(f'<span style="color:{pal.tag_value};">{html.escape(val)}</span>')
            continue
        if s.startswith("@"):
            continue

        remaining = char_budget - used
        if remaining <= 0:
            break
        snippet = s if len(s) <= remaining else s[: max(0, remaining - 1)].rstrip() + "…"
        paras.append(
            f'<p style="margin:3px 0; color:{pal.ink};">{_format_inline_html(snippet)}</p>'
        )
        used += len(snippet)

    if relations:
        rel_lbl = html.escape(tr("hover.relations"))
        paras.append(
            f'<p style="margin:5px 0 2px 0; color:{pal.ink_muted};">'
            f'<strong style="color:{pal.tag_keyword};">{rel_lbl}</strong> '
            + ", ".join(relations)
            + "</p>"
        )

    return "".join(paras)


class TagHoverCard(QFrame):
    """Floating hover card anchored inside BookView (reliable on HiDPI displays)."""

    HIDE_DELAY_MS = 220
    SHADOW_PAD = 10

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self.setObjectName("TagHoverCard")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFrameStyle(QFrame.Shape.NoFrame)

        pal = current_palette()
        self._back_color = QColor(pal.paper_bg)
        self._border_color = QColor(pal.border_subtle)
        self._on_open: Callable[[], None] | None = None
        self._on_pin_side: Callable[[], None] | None = None
        self._on_jump_page: Callable[[int], None] | None = None
        self._current_key: str = ""

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(self.HIDE_DELAY_MS)
        self._hide_timer.timeout.connect(self.hide)

        self._label = QLabel(self)
        self._label.setTextFormat(Qt.TextFormat.RichText)
        self._label.setWordWrap(True)
        self._label.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        self._label.setFont(sans_font(11))

        self._refs_label = QLabel(self)
        self._refs_label.setTextFormat(Qt.TextFormat.RichText)
        self._refs_label.setWordWrap(True)
        self._refs_label.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        self._refs_label.setFont(sans_font(10))
        self._refs_label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self._refs_label.linkActivated.connect(self._handle_ref_link)
        self._refs_label.hide()

        self._separator = QWidget(self)
        self._separator.setFixedHeight(1)
        self._separator.setStyleSheet(f"background-color: {pal.border_subtle};")

        self._open_btn = QPushButton(tr("hover.open"), self)
        self._open_btn.setFlat(True)
        self._open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_btn.setFont(sans_font(10, bold=True))
        self._open_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: transparent;
                color: {pal.ink_muted};
                border: none;
                padding: 2px 4px;
                text-align: left;
            }}
            QPushButton:hover {{
                color: {pal.ink};
            }}
            """
        )
        self._open_btn.clicked.connect(self._handle_open)

        self._pin_btn = QPushButton(tr("hover.pin_side"), self)
        self._pin_btn.setFlat(True)
        self._pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pin_btn.setFont(sans_font(10, bold=True))
        self._pin_btn.setStyleSheet(self._open_btn.styleSheet())
        self._pin_btn.clicked.connect(self._handle_pin_side)
        self._pin_btn.hide()

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(10)
        btn_row.addWidget(self._open_btn)
        btn_row.addWidget(self._pin_btn)
        btn_row.addStretch(1)

        pad = self.SHADOW_PAD
        layout = QVBoxLayout(self)
        layout.setContentsMargins(pad + 12, pad + 10, pad + 12, pad + 8)
        layout.setSpacing(6)
        layout.addWidget(self._label)
        layout.addWidget(self._refs_label)
        layout.addWidget(self._separator)
        layout.addLayout(btn_row)

        self.hide()

    @property
    def current_key(self) -> str:
        return self._current_key

    def set_card(self, card: ResolvedTagCard) -> None:
        pal = current_palette()
        self._back_color = QColor(pal.paper_bg)
        self._border_color = QColor(pal.border_subtle)
        self._label.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        self._refs_label.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        self._separator.setStyleSheet(f"background-color: {pal.border_subtle};")
        btn_css = (
            f"QPushButton {{ background: transparent; color: {pal.ink_muted}; border: none;"
            f" padding: 2px 4px; text-align: left; }}"
            f"QPushButton:hover {{ color: {pal.ink}; }}"
        )
        self._open_btn.setStyleSheet(btn_css)
        self._pin_btn.setStyleSheet(btn_css)
        self._current_key = card.tag_key.lower()
        self._on_open = card.on_open
        self._on_pin_side = card.on_pin_side
        self._on_jump_page = card.on_jump_page
        tag_txt = html.escape(card.tag_key)
        header = (
            f'<p style="margin:0 0 2px 0;">'
            f'<span style="color:{pal.tag_value}; font-weight:600;">@{tag_txt}</span>'
            f'<span style="color:{pal.ink_muted};"> &nbsp;·&nbsp; {html.escape(card.badge)}</span>'
            f"</p>"
            f'<p style="margin:2px 0 4px 0; font-family:Georgia,serif; font-size:13pt; '
            f'font-weight:600; color:{pal.ink};">{html.escape(card.title)}</p>'
        )
        self._label.setText(header + card.body_html)

        if card.references:
            links = " &nbsp;".join(
                f'<a href="page:{idx}" style="color:{pal.tag_value}; text-decoration:none; '
                f'font-weight:600;">{html.escape(lbl)}</a>'
                for lbl, idx in card.references[:8]
            )
            extra = (
                f' <span style="color:{pal.ink_muted};">+{len(card.references) - 8}</span>'
                if len(card.references) > 8
                else ""
            )
            self._refs_label.setText(
                f'<span style="color:{pal.ink_muted};">{html.escape(tr("hover.appears_on"))}</span>'
                f" &nbsp;{links}{extra}"
            )
            self._refs_label.show()
        else:
            self._refs_label.clear()
            self._refs_label.hide()

        has_action = card.on_open is not None or card.on_pin_side is not None
        self._open_btn.setText(card.action_label)
        self._pin_btn.setText(tr("hover.pin_side"))
        self._separator.setVisible(has_action)
        self._open_btn.setVisible(card.on_open is not None)
        self._pin_btn.setVisible(card.on_pin_side is not None)

    def show_at_host_pos(self, host_pos: QPoint) -> None:
        """Position cleanly inside host (BookView) right beneath the hovered tag."""
        self._label.setMaximumWidth(330)
        self._refs_label.setMaximumWidth(330)
        self._hide_timer.stop()
        self.adjustSize()

        x = host_pos.x() - self.SHADOW_PAD
        y = host_pos.y() - self.SHADOW_PAD + 4
        hw = max(self.width(), self._host.width())
        hh = max(self.height(), self._host.height())

        x = max(4, min(x, hw - self.width() - 4))
        if y + self.height() > hh - 4:
            y = max(4, host_pos.y() - self.height() - 22)

        self.move(x, y)
        self.show()
        self.raise_()

    def schedule_hide(self) -> None:
        if self.isVisible():
            self._hide_timer.start()

    def enterEvent(self, event: QEnterEvent | None) -> None:  # noqa: N802
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent | None) -> None:  # noqa: N802
        self.hide()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is not None:
            event.accept()

    def paintEvent(self, event: QPaintEvent | None) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pad = float(self.SHADOW_PAD)
        card_rect = QRectF(self.rect()).adjusted(pad, pad, -pad, -pad)

        draw_soft_shadow(p, card_rect, radius=7.0, spread=9.0, dx=0.0, dy=4.0, opacity=0.22)

        path = QPainterPath()
        path.addRoundedRect(card_rect, 7.0, 7.0)
        p.fillPath(path, self._back_color)
        p.setPen(QPen(self._border_color, 1.0))
        p.drawPath(path)
        p.end()

    def _handle_open(self) -> None:
        cb = self._on_open
        self.hide()
        if cb is not None:
            cb()

    def _handle_pin_side(self) -> None:
        cb = self._on_pin_side
        self.hide()
        if cb is not None:
            cb()

    def _handle_ref_link(self, href: str) -> None:
        if href.startswith("page:"):
            with contextlib.suppress(ValueError):
                page_idx = int(href.split(":", 1)[1])
                cb = self._on_jump_page
                self.hide()
                if cb is not None:
                    cb(page_idx)


def _collect_back_references(
    book: Book,
    index: TagIndex,
    tag_key: str,
    *,
    alt_title: str = "",
) -> tuple[tuple[str, int], ...]:
    pages = index.reference_pages(book.id, tag_key, alt_title=alt_title)
    out: list[tuple[str, int]] = []
    for p_idx in pages:
        if 0 <= p_idx < book.page_count:
            pnum = book.display_page_number(p_idx) or f"#{p_idx + 1}"
            out.append((f"p. {pnum}", p_idx))
    return tuple(out)


def resolve_tag_card(
    book: Book,
    tag_value: str,
    index: TagIndex,
    plugins: PluginManager,
    book_view: Any,
    *,
    keyword: str = "@char",
) -> ResolvedTagCard | None:
    """Resolve a hovered @tag from Story Bible cards, manuscript @tag defs, or offer creation."""
    bible = plugins.state.services.get("story_bible")

    def _jump_page(idx: int) -> None:
        if book_view is not None and hasattr(book_view, "go_to_page"):
            book_view.go_to_page(idx)

    # 1) Prefer Note card if story_bible plugin is active
    if bible is not None and hasattr(bible, "find_by_tag"):
        card = bible.find_by_tag(book, tag_value)
        if card is not None:
            cat_badge = card.group or tr("bible.tab.notes")
            body = build_card_body_html(card.content)
            refs = _collect_back_references(book, index, card.tag_key, alt_title=card.title)

            def _open_bible_card(c: Any = card) -> None:
                if book_view is not None and hasattr(bible, "open_for_book_view"):
                    bible.open_for_book_view(book_view, book, card=c, animate=True)

            def _pin_bible_card(c: Any = card) -> None:
                if book_view is not None and hasattr(bible, "pin_card_side_by_side"):
                    bible.pin_card_side_by_side(book_view, book, c)

            return ResolvedTagCard(
                tag_key=card.tag_key,
                title=card.title,
                badge=cat_badge,
                body_html=body,
                action_label=tr("hover.open"),
                on_open=_open_bible_card if book_view is not None else None,
                on_pin_side=_pin_bible_card if book_view is not None else None,
                references=refs,
                on_jump_page=_jump_page if book_view is not None else None,
            )

    # 2) Fallback: @tag definition written directly on a manuscript page
    defined = index.defined_tags(book.id).get(tag_value.lower())
    if defined is not None and 0 <= defined.page_index < book.page_count:
        pg = book.pages[defined.page_index]
        title = defined.display_name or defined.value
        for line in pg.content.splitlines():
            s = line.strip()
            if s.startswith("#"):
                heading = s.lstrip("#!").strip()
                if heading:
                    title = heading
                    break
        pnum = book.display_page_number(pg.index) or f"#{pg.index + 1}"
        body = build_card_body_html(pg.content)
        refs = _collect_back_references(book, index, defined.value, alt_title=title)

        return ResolvedTagCard(
            tag_key=defined.value,
            title=title,
            badge=tr("quick_jump.page_prefix", num=pnum),
            body_html=body,
            action_label=tr("hover.open"),
            on_open=(lambda idx=pg.index: _jump_page(idx)) if book_view is not None else None,
            references=refs,
            on_jump_page=_jump_page if book_view is not None else None,
        )

    # 3) Unlinked reference: offer one-click flat Note card creation
    if bible is not None and hasattr(bible, "store") and book_view is not None:
        refs = _collect_back_references(book, index, tag_value)

        def _create_and_open() -> None:
            new_card = bible.store.create_card(book, "", tag_value)
            bible._on_bible_changed(book)
            bible.open_for_book_view(book_view, book, card=new_card, animate=True)

        return ResolvedTagCard(
            tag_key=tag_value,
            title=tag_value,
            badge=tr("bible.tab.notes"),
            body_html="",
            action_label=tr("hover.create_card"),
            on_open=_create_and_open,
            references=refs,
            on_jump_page=_jump_page,
        )

    return None


class TagHoverController(QObject):
    """Tracks mouse hover & Cmd/Ctrl+Click on @tag values inside a PageEditor."""

    def __init__(
        self,
        editor: Any,
        book: Book,
        index: TagIndex,
        plugins: PluginManager,
    ) -> None:
        super().__init__(editor)
        self._editor = editor
        self._book = book
        self._index = index
        self._plugins = plugins
        self._detached = False
        self._book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        host = self._book_view if self._book_view is not None else editor
        self.card = TagHoverCard(host)

        editor.setMouseTracking(True)
        vp = editor.viewport()
        if vp is not None:
            vp.setMouseTracking(True)
            vp.installEventFilter(self)
        editor.installEventFilter(self)

    def detach(self) -> None:
        self._detached = True
        with contextlib.suppress(RuntimeError):
            vp = self._editor.viewport()
            if vp is not None:
                vp.removeEventFilter(self)
        with contextlib.suppress(RuntimeError):
            self._editor.removeEventFilter(self)
        with contextlib.suppress(RuntimeError):
            self.card.hide()
            self.card.deleteLater()

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if event is None or self._detached:
            return super().eventFilter(obj, event)
        etype = event.type()
        if etype not in (
            QEvent.Type.MouseMove,
            QEvent.Type.Leave,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
            QEvent.Type.KeyPress,
        ):
            return super().eventFilter(obj, event)

        try:
            vp = self._editor.viewport()
        except RuntimeError:
            self._detached = True
            return False

        if obj is vp:
            if etype == QEvent.Type.MouseMove and isinstance(event, QMouseEvent):
                self._handle_hover(event.position().toPoint())
            elif etype == QEvent.Type.Leave:
                self.card.schedule_hide()
            elif etype == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
                if (
                    event.button() == Qt.MouseButton.LeftButton
                    and event.modifiers()
                    & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
                    and self._follow_at(event.position().toPoint())
                ):
                    return True
                self.card.hide()
            elif etype == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
                self.card.hide()
        elif obj is self._editor and etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            self.card.hide()

        return super().eventFilter(obj, event)

    def resolve_at_pos(self, vp_pos: QPoint) -> ResolvedTagCard | None:
        cursor = self._editor.cursorForPosition(vp_pos)
        block_text = cursor.block().text()
        col = cursor.positionInBlock()
        found = extract_tag_at_column(block_text, col)
        if found is None:
            return None
        kw, val = found
        # Ignore mouse floating far to the right of the line's actual text
        line_end = self._editor.cursorForPosition(vp_pos)
        line_end.movePosition(line_end.MoveOperation.EndOfLine)
        end_rect = self._editor.cursorRect(line_end)
        if vp_pos.x() > end_rect.right() + 18:
            return None
        return resolve_tag_card(
            self._book,
            val,
            self._index,
            self._plugins,
            self._book_view,
            keyword=kw,
        )

    def _handle_hover(self, vp_pos: QPoint) -> None:
        resolved = self.resolve_at_pos(vp_pos)
        if resolved is None:
            self.card.schedule_hide()
            return
        self.card.set_card(resolved)
        cursor = self._editor.cursorForPosition(vp_pos)
        rect = self._editor.cursorRect(cursor)
        vp = self._editor.viewport()
        if vp is not None:
            host = self._book_view if self._book_view is not None else self._editor
            anchor = vp.mapTo(host, QPoint(rect.left(), rect.bottom() + 4))
            self.card.show_at_host_pos(anchor)

    def _follow_at(self, vp_pos: QPoint) -> bool:
        resolved = self.resolve_at_pos(vp_pos)
        if resolved is not None and resolved.on_open is not None:
            self.card.hide()
            resolved.on_open()
            return True
        return False


def attach_tag_hover_card(
    editor: Any,
    book: Book,
    index: TagIndex,
    plugins: PluginManager,
) -> Callable[[], None]:
    controller = TagHoverController(editor, book, index, plugins)
    editor._tag_hover_controller = controller
    return controller.detach
