"""Pluggable Story Matrix & Character Relationship Map (Ctrl+Shift+M)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence, QMouseEvent, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.features.nw_tags.parser import parse_tag_line
from blinking_cursor.ui.theme import current_palette, sans_font, serif_font


@dataclass(frozen=True)
class MatrixRow:
    """One scene/page row in the Story Matrix."""

    page_index: int
    label: str
    povs: frozenset[str]
    chars: frozenset[str]
    locations: frozenset[str]
    plots: frozenset[str]


@dataclass(frozen=True)
class StoryRelation:
    """Directional relation parsed from `@relation: Target | description`."""

    source: str
    target: str
    description: str


def build_story_matrix(book: Book) -> tuple[list[MatrixRow], dict[str, list[str]]]:
    """Compute (rows, columns_by_kind) across all writable book pages."""
    rows: list[MatrixRow] = []
    all_chars: set[str] = set()
    all_locs: set[str] = set()
    all_plots: set[str] = set()

    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        povs: set[str] = set()
        chars: set[str] = set()
        locs: set[str] = set()
        plots: set[str] = set()
        heading = ""

        for raw in pg.content.splitlines():
            s = raw.strip()
            if not heading and s.startswith("#"):
                heading = s.lstrip("#!").strip()
            if s.startswith("@"):
                for occ in parse_tag_line(s, page_index=pg.index):
                    if occ.keyword == "@pov":
                        povs.add(occ.value)
                        chars.add(occ.value)
                    elif occ.keyword in ("@char", "@focus"):
                        chars.add(occ.value)
                    elif occ.keyword in ("@location", "@entity"):
                        locs.add(occ.value)
                    elif occ.keyword in ("@plot", "@story", "@timeline"):
                        plots.add(occ.value)

        if povs or chars or locs or plots or heading:
            pnum = book.display_page_number(pg.index) or f"#{pg.index + 1}"
            sec = heading or pg.section or tr("stats.body_fallback")
            lbl = f"{sec} ({tr('quick_jump.page_prefix', num=pnum)})"
            rows.append(
                MatrixRow(
                    page_index=pg.index,
                    label=lbl,
                    povs=frozenset(povs),
                    chars=frozenset(chars),
                    locations=frozenset(locs),
                    plots=frozenset(plots),
                )
            )
            all_chars.update(chars)
            all_locs.update(locs)
            all_plots.update(plots)

    cols = {
        "characters": sorted(all_chars, key=str.lower),
        "locations": sorted(all_locs, key=str.lower),
        "plots": sorted(all_plots, key=str.lower),
    }
    return rows, cols


def extract_relations(book: Book, manager: PluginManager) -> list[StoryRelation]:
    """Parse `@relation: Target | description` edges from Story Bible cards."""
    relations: list[StoryRelation] = []
    bible = manager.state.services.get("story_bible")
    if bible is None or not hasattr(bible, "list_cards"):
        return relations
    for card in bible.list_cards(book):
        source = card.title or card.tag_key
        for raw in card.content.splitlines():
            s = raw.strip()
            if s.lower().startswith("@relation:"):
                val = s.split(":", 1)[1].strip()
                if not val:
                    continue
                if "|" in val:
                    target, desc = (p.strip() for p in val.split("|", 1))
                else:
                    target, desc = val, ""
                if target:
                    relations.append(StoryRelation(source=source, target=target, description=desc))
    return relations


class _RelationshipCanvas(QWidget):
    """Warm-paper circular node-and-edge relationship diagram (clickable nodes)."""

    nodeClicked = pyqtSignal(str)

    def __init__(self, relations: list[StoryRelation], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._relations = relations
        self._node_rects: dict[str, QRectF] = {}
        self.setMinimumHeight(260)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent | None) -> None:  # noqa: N802
        if event is None or event.button() != Qt.MouseButton.LeftButton:
            return
        pt = event.position()
        for name, rect in self._node_rects.items():
            if rect.contains(pt):
                self.nodeClicked.emit(name)
                return

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = current_palette()
        p.fillRect(self.rect(), QColor(pal.paper_bg))

        nodes: list[str] = []
        seen: set[str] = set()
        for rel in self._relations:
            for name in (rel.source, rel.target):
                if name not in seen:
                    seen.add(name)
                    nodes.append(name)

        self._node_rects.clear()
        if not nodes:
            p.setPen(QColor(pal.ink_muted))
            p.setFont(sans_font(12))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("matrix.no_relations"))
            p.end()
            return

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        radius = max(55.0, min(self.width(), self.height()) * 0.34)
        positions: dict[str, QPointF] = {}
        for i, name in enumerate(nodes):
            ang = (2.0 * math.pi * i / len(nodes)) - math.pi / 2.0
            positions[name] = QPointF(cx + radius * math.cos(ang), cy + radius * math.sin(ang))

        # Draw edges + labels
        for rel in self._relations:
            p1 = positions[rel.source]
            p2 = positions[rel.target]
            p.setPen(QPen(QColor(pal.tag_keyword), 1.4))
            p.drawLine(p1, p2)
            if rel.description:
                mid = QPointF((p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0)
                p.setFont(sans_font(9))
                p.setPen(QColor(pal.ink_muted))
                p.drawText(
                    QRectF(mid.x() - 65, mid.y() - 10, 130, 20),
                    Qt.AlignmentFlag.AlignCenter,
                    rel.description[:22],
                )

        # Draw node pills
        p.setFont(sans_font(10, bold=True))
        fm = p.fontMetrics()
        for name, pos in positions.items():
            w = max(72.0, min(140.0, fm.horizontalAdvance(name) + 22.0))
            h = 28.0
            rect = QRectF(pos.x() - w / 2.0, pos.y() - h / 2.0, w, h)
            self._node_rects[name] = rect
            p.setBrush(QColor(pal.studio_bg))
            p.setPen(QPen(QColor(pal.tag_value), 1.4))
            p.drawRoundedRect(rect, 14.0, 14.0)
            p.setPen(QColor(pal.ink))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name[:18])

        p.end()


class StoryMatrixDialog(QDialog):
    """Scene × Tag Matrix and Character Relationship Map dialog."""

    def __init__(
        self,
        book: Book,
        manager: PluginManager,
        book_view: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._book = book
        self._manager = manager
        self._book_view = book_view
        self._rows, self._cols = build_story_matrix(book)
        self._relations = extract_relations(book, manager)
        self._active_kind = "characters"
        self.jumped_page: int | None = None

        self.setWindowTitle(tr("matrix.window_title", title=book.title))
        self.setModal(True)
        self.resize(820, 560)

        pal = current_palette()
        self.setStyleSheet(
            f"""
            QDialog {{ background: {pal.studio_bg}; color: {pal.ink}; }}
            QTabWidget::pane {{
                border: 1px solid {pal.border_subtle};
                background: {pal.paper_bg};
                border-radius: 6px;
            }}
            QTabBar::tab {{
                background: {pal.studio_bg};
                color: {pal.ink_muted};
                padding: 6px 14px;
                border: 1px solid {pal.border_subtle};
                border-bottom: none;
                border-top-left-radius: 5px;
                border-top-right-radius: 5px;
            }}
            QTabBar::tab:selected {{ background: {pal.paper_bg}; color: {pal.ink}; }}
            QTableWidget, QListWidget {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: none;
                gridline-color: {pal.border_subtle};
            }}
            QHeaderView::section {{
                background: {pal.studio_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                padding: 4px 8px;
            }}
            QPushButton {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 5px;
                padding: 4px 10px;
            }}
            QPushButton[active="true"] {{
                background: {pal.ink};
                color: {pal.paper_bg};
                border-color: {pal.ink};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title_lbl = QLabel(book.title, self)
        title_lbl.setFont(serif_font(16, bold=True))
        title_lbl.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        root.addWidget(title_lbl)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_matrix_tab(), tr("matrix.tab.scenes"))
        self.tabs.addTab(self._build_relations_tab(), tr("matrix.tab.relations"))
        root.addWidget(self.tabs, 1)

    def _build_matrix_tab(self) -> QWidget:
        tab = QWidget(self)
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._kind_btns: dict[str, QPushButton] = {}
        for key, lbl_key in (
            ("characters", "stats.section.characters"),
            ("locations", "stats.section.locations"),
            ("plots", "matrix.filter_plots"),
        ):
            btn = QPushButton(tr(lbl_key), tab)
            btn.setFont(sans_font(11))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._set_matrix_kind(k))
            self._kind_btns[key] = btn
            bar.addWidget(btn)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.table = QTableWidget(tab)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._on_cell_activated)
        hdr = self.table.horizontalHeader()
        if hdr is not None:
            hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.table, 1)

        self._set_matrix_kind("characters")
        return tab

    def _set_matrix_kind(self, kind: str) -> None:
        self._active_kind = kind
        for k, btn in self._kind_btns.items():
            btn.setProperty("active", "true" if k == kind else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        columns = self._cols.get(kind, [])
        self.table.clear()
        self.table.setRowCount(len(self._rows))
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels(columns)
        self.table.setVerticalHeaderLabels([r.label for r in self._rows])

        for r_idx, row in enumerate(self._rows):
            for c_idx, col_name in enumerate(columns):
                marker = ""
                if kind == "characters":
                    if col_name in row.povs:
                        marker = "★"
                    elif col_name in row.chars:
                        marker = "●"
                elif (
                    kind == "locations"
                    and col_name in row.locations
                    or kind == "plots"
                    and col_name in row.plots
                ):
                    marker = "●"
                item = QTableWidgetItem(marker)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r_idx, c_idx, item)

    def _on_cell_activated(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._rows):
            page_idx = self._rows[row].page_index
            self.jumped_page = page_idx
            if self._book_view is not None and hasattr(self._book_view, "go_to_page"):
                self._book_view.go_to_page(page_idx)
            self.accept()

    def _build_relations_tab(self) -> QWidget:
        tab = QWidget(self)
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.canvas = _RelationshipCanvas(self._relations, tab)
        self.canvas.nodeClicked.connect(self._open_card_by_name)
        lay.addWidget(self.canvas, 3)

        self.rel_list = QListWidget(tab)
        self.rel_list.setFont(sans_font(11))
        for rel in self._relations:
            txt = f"{rel.source}  →  {rel.target}"
            if rel.description:
                txt += f"   ({rel.description})"
            self.rel_list.addItem(QListWidgetItem(txt))
        lay.addWidget(self.rel_list, 1)
        return tab

    def _open_card_by_name(self, name: str) -> None:
        bible = self._manager.state.services.get("story_bible")
        if bible is None or self._book_view is None:
            return
        card = bible.find_by_tag(self._book, name)
        if card is not None:
            bible.open_for_book_view(self._book_view, self._book, card=card, animate=True)
            self.accept()


class StoryMatrixPlugin:
    """Adds Story Matrix & Relationship Map (Ctrl+Shift+M) to Tools."""

    name = "story_matrix"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None

    def open_dialog(self, parent: Any, book: Book, *, book_view: Any = None) -> int | None:
        if self._manager is None:
            return None
        fresh = self._manager.repository.load_book(book.id) or book
        dlg = StoryMatrixDialog(fresh, self._manager, book_view=book_view, parent=parent)
        dlg.exec()
        return dlg.jumped_page

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        sc = QShortcut(QKeySequence("Ctrl+Shift+M"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.open_dialog(book_view, book, book_view=book_view))

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> StoryMatrixPlugin:
    return StoryMatrixPlugin()
