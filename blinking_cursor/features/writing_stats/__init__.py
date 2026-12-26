"""Pluggable Writing Stats, Goals, Daily History, and Quiet Sprint Timer (F6)."""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.nw_tags.parser import parse_tag_line
from blinking_cursor.ui.theme import current_palette, sans_font, serif_font

_RX_SHORTCODE = re.compile(r"\[[^\]]+\]")


@dataclass
class BookStats:
    """Computed manuscript statistics, goals, and daily history for a book."""

    total_words: int = 0
    body_words: int = 0
    front_matter_words: int = 0
    page_count: int = 0
    body_page_count: int = 0
    chapter_count: int = 0
    reading_minutes: int = 0
    session_delta: int = 0
    book_word_goal: int = 0
    daily_word_goal: int = 0
    today_words: int = 0
    streak_days: int = 0
    daily_history: list[tuple[str, int]] = field(default_factory=list)
    chapters: list[tuple[str, int]] = field(default_factory=list)
    pov_counts: list[tuple[str, int]] = field(default_factory=list)
    char_counts: list[tuple[str, int]] = field(default_factory=list)
    location_counts: list[tuple[str, int]] = field(default_factory=list)


def _count_prose_words(text: str) -> int:
    total = 0
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith(("%", "@")):
            continue
        if s.startswith("#"):
            s = s.lstrip("#!").strip()
        cleaned = _RX_SHORTCODE.sub("", s)
        total += len(cleaned.split())
    return total


def get_book_goals(book: Book) -> tuple[int, int]:
    """Return (book_word_goal, daily_word_goal) from book metadata."""
    raw = book.metadata.get("goals")
    if isinstance(raw, dict):
        bw = max(0, int(raw.get("book_words", 0) or 0))
        dw = max(0, int(raw.get("daily_words", 0) or 0))
        return bw, dw
    return 0, 0


def set_book_goals(
    book: Book,
    repository: BookRepository | None,
    *,
    book_words: int,
    daily_words: int,
) -> tuple[int, int]:
    """Persist book & daily word-count targets into book metadata."""
    bw = max(0, int(book_words))
    dw = max(0, int(daily_words))
    book.metadata["goals"] = {"book_words": bw, "daily_words": dw}
    if repository is not None:
        repository.save_metadata(book)
    return bw, dw


def get_daily_log(book: Book) -> dict[str, int]:
    raw = book.metadata.get("daily_log")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for k, v in raw.items():
        with contextlib.suppress(TypeError, ValueError):
            out[str(k)] = max(0, int(v))
    return out


def compute_streak(daily_log: dict[str, int], *, today: date | None = None) -> int:
    """Count consecutive writing days ending today (or yesterday if not yet written today)."""
    cur = today or datetime.now(UTC).date()
    if daily_log.get(cur.isoformat(), 0) <= 0:
        cur = cur - timedelta(days=1)
    streak = 0
    while daily_log.get(cur.isoformat(), 0) > 0:
        streak += 1
        cur = cur - timedelta(days=1)
    return streak


def compute_book_stats(book: Book, *, session_delta: int = 0) -> BookStats:
    """Compute word counts, chapter breakdown, reading time, goals, streak, and @tags."""
    book_goal, daily_goal = get_book_goals(book)
    daily_log = get_daily_log(book)
    today = datetime.now(UTC).date()
    today_iso = today.isoformat()
    history_14 = [
        (
            (today - timedelta(days=i)).isoformat(),
            daily_log.get((today - timedelta(days=i)).isoformat(), 0),
        )
        for i in range(13, -1, -1)
    ]

    stats = BookStats(
        session_delta=session_delta,
        book_word_goal=book_goal,
        daily_word_goal=daily_goal,
        today_words=daily_log.get(today_iso, 0),
        streak_days=compute_streak(daily_log, today=today),
        daily_history=history_14,
    )
    povs: Counter[str] = Counter()
    chars: Counter[str] = Counter()
    locs: Counter[str] = Counter()

    current_chapter: str | None = None
    chapter_words = 0

    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        stats.page_count += 1
        words = _count_prose_words(pg.content)
        stats.total_words += words

        if pg.kind == "front_matter":
            stats.front_matter_words += words
        else:
            stats.body_page_count += 1
            stats.body_words += words

            page_heading: str | None = None
            for raw in pg.content.splitlines():
                s = raw.strip()
                if s.startswith(("# ", "#! ", "## ", "##! ")) and page_heading is None:
                    h = s.lstrip("#!").strip()
                    if h:
                        page_heading = h
                elif s.startswith("@"):
                    for occ in parse_tag_line(s, page_index=pg.index):
                        if occ.keyword == "@pov":
                            povs[occ.value] += 1
                            chars[occ.value] += 1
                        elif occ.keyword in ("@char", "@focus"):
                            chars[occ.value] += 1
                        elif occ.keyword in ("@location", "@entity"):
                            locs[occ.value] += 1

            if page_heading is not None:
                if current_chapter is not None:
                    stats.chapters.append((current_chapter, chapter_words))
                current_chapter = page_heading
                chapter_words = words
            else:
                if current_chapter is None:
                    current_chapter = tr("stats.body_fallback")
                chapter_words += words

    if current_chapter is not None:
        stats.chapters.append((current_chapter, chapter_words))

    stats.chapter_count = len(stats.chapters)
    stats.reading_minutes = max(1, round(stats.body_words / 250)) if stats.body_words > 0 else 0
    stats.pov_counts = povs.most_common(8)
    stats.char_counts = chars.most_common(10)
    stats.location_counts = locs.most_common(8)
    return stats


class _DailyBarsWidget(QWidget):
    """Minimal 14-day writing activity sparkline."""

    def __init__(self, history: list[tuple[str, int]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._history = history
        self.setFixedHeight(52)

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = current_palette()
        n = max(1, len(self._history))
        peak = max((val for _, val in self._history), default=1) or 1
        gap = 5.0
        bar_w = max(4.0, (self.width() - gap * (n - 1)) / n)
        max_h = max(8.0, self.height() - 10.0)
        for i, (_day, val) in enumerate(self._history):
            x = i * (bar_w + gap)
            h = max(3.0, (val / peak) * max_h) if val > 0 else 3.0
            y = self.height() - h - 4.0
            col = QColor(pal.syn_synopsis_key if val > 0 else pal.border_subtle)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(int(x), int(y), int(bar_w), int(h), 2, 2)
        p.end()


class _ResizeWatcher(QObject):
    def __init__(self, target: QObject, on_resize: Callable[[], None]) -> None:
        super().__init__(target)
        self._on_resize = on_resize

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if event is not None and event.type() == QEvent.Type.Resize:
            self._on_resize()
        return super().eventFilter(obj, event)


class WritingSprintPill(QFrame):
    """Quiet desk-corner countdown pill displayed while a writing sprint is active."""

    def __init__(self, book_view: Any, on_stop: Callable[[], None]) -> None:
        super().__init__(book_view)
        self._book_view = book_view
        self._on_stop = on_stop
        self.setObjectName("SprintPill")

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 8, 4)
        row.setSpacing(8)

        self.label = QLabel("", self)
        self.label.setFont(sans_font(11, medium=True))
        row.addWidget(self.label)

        self.stop_btn = QPushButton("×", self)
        self.stop_btn.setFlat(True)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setFixedSize(18, 18)
        self.stop_btn.clicked.connect(self._on_stop)
        row.addWidget(self.stop_btn)

        self.apply_theme()
        self.hide()

    def apply_theme(self) -> None:
        pal = current_palette()
        self.setStyleSheet(
            f"QFrame#SprintPill {{ background: {pal.paper_bg};"
            f" border: 1px solid {pal.border_subtle}; border-radius: 12px; }}"
            f"QLabel {{ color: {pal.ink}; background: transparent; }}"
            f"QPushButton {{ color: {pal.ink_muted}; background: transparent; border: none; }}"
            f"QPushButton:hover {{ color: {pal.ink}; }}"
        )

    def reposition(self) -> None:
        self.adjustSize()
        pw = self._book_view.width()
        ph = self._book_view.height()
        self.move(max(12, pw - self.width() - 18), max(12, ph - self.height() - 14))
        if self.isVisible():
            self.raise_()


class SprintTimerDialog(QDialog):
    """Simple quiet Writing Sprint launcher (10 / 15 / 25 / 45 min presets)."""

    def __init__(
        self,
        plugin: WritingStatsPlugin,
        book_view: Any,
        book: Book,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._plugin = plugin
        self._book_view = book_view
        self._book = book
        self.setWindowTitle(tr("sprint.title"))
        self.setModal(True)
        self.resize(340, 175)

        pal = current_palette()
        self.setStyleSheet(
            f"QDialog {{ background: {pal.studio_bg}; color: {pal.ink}; }}"
            f"QPushButton {{ background: {pal.paper_bg}; color: {pal.ink};"
            f" border: 1px solid {pal.border_subtle}; border-radius: 6px; padding: 6px 12px; }}"
            f"QPushButton:hover {{ background: {pal.surface_elevated}; }}"
            f"QSpinBox {{ background: {pal.paper_bg}; color: {pal.ink};"
            f" border: 1px solid {pal.border_subtle}; border-radius: 5px; padding: 4px 8px; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        presets = QHBoxLayout()
        presets.setSpacing(6)
        for mins in (10, 15, 25, 45):
            btn = QPushButton(tr("sprint.preset_min", minutes=mins), self)
            btn.setFont(sans_font(11))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, m=mins: self._start_and_close(m))
            presets.addWidget(btn)
        root.addLayout(presets)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)
        self.minutes_spin = QSpinBox(self)
        self.minutes_spin.setRange(1, 180)
        self.minutes_spin.setValue(25)
        self.minutes_spin.setSuffix(f" {tr('sprint.min_unit')}")
        self.minutes_spin.setFont(sans_font(11))
        custom_row.addWidget(self.minutes_spin, 1)

        start_btn = QPushButton(tr("sprint.start"), self)
        start_btn.setFont(sans_font(11, bold=True))
        start_btn.clicked.connect(lambda: self._start_and_close(self.minutes_spin.value()))
        custom_row.addWidget(start_btn)

        if plugin.sprint_active:
            stop_btn = QPushButton(tr("sprint.stop"), self)
            stop_btn.setFont(sans_font(11))
            stop_btn.clicked.connect(self._stop_and_close)
            custom_row.addWidget(stop_btn)
        root.addLayout(custom_row)

    def _start_and_close(self, minutes: int) -> None:
        self._plugin.start_sprint(self._book_view, self._book, minutes=minutes)
        self.accept()

    def _stop_and_close(self) -> None:
        self._plugin.stop_sprint()
        self.accept()


class WritingStatsDialog(QDialog):
    """Minimalistic warm-paper manuscript statistics, goals, and streak dialog (F6)."""

    def __init__(
        self,
        book: Book,
        stats: BookStats,
        parent: QWidget | None = None,
        *,
        repository: BookRepository | None = None,
        on_start_sprint: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._book = book
        self._repository = repository
        self._on_start_sprint = on_start_sprint
        self.setWindowTitle(tr("stats.window_title", title=book.title))
        self.setModal(True)
        self.resize(560, 580)
        self.stats = stats

        pal = current_palette()
        self.setStyleSheet(
            f"""
            QDialog {{
                background: {pal.studio_bg};
                color: {pal.ink};
            }}
            QFrame[tile="true"] {{
                background: {pal.paper_bg};
                border: 1px solid {pal.border_subtle};
                border-radius: 8px;
            }}
            QScrollArea {{
                background: transparent;
                border: none;
            }}
            QSpinBox {{
                background: {pal.studio_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 4px;
                padding: 2px 6px;
            }}
            QPushButton {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 5px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{ background: {pal.surface_elevated}; }}
            QProgressBar {{
                background: {pal.surface_elevated};
                border: none;
                border-radius: 3px;
                height: 6px;
            }}
            QProgressBar::chunk {{
                background: {pal.syn_synopsis_key};
                border-radius: 3px;
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        hdr_row = QHBoxLayout()
        title_lbl = QLabel(book.title, self)
        title_lbl.setFont(serif_font(18, bold=True))
        title_lbl.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        hdr_row.addWidget(title_lbl, 1)

        if on_start_sprint is not None:
            sprint_btn = QPushButton(tr("sprint.title"), self)
            sprint_btn.setFont(sans_font(11))
            sprint_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            sprint_btn.clicked.connect(on_start_sprint)
            hdr_row.addWidget(sprint_btn)
        root.addLayout(hdr_row)

        # Top KPI tile row
        tiles_row = QHBoxLayout()
        tiles_row.setSpacing(10)
        kpi_items = [
            (f"{stats.body_words:,}", tr("stats.kpi.words")),
            (f"{stats.body_page_count}", tr("stats.kpi.pages")),
            (f"{stats.chapter_count}", tr("stats.kpi.chapters")),
            (tr("stats.kpi.read_min", minutes=stats.reading_minutes), tr("stats.kpi.read")),
        ]
        if stats.session_delta != 0:
            sign = "+" if stats.session_delta > 0 else ""
            kpi_items.append((f"{sign}{stats.session_delta:,}", tr("stats.kpi.session")))
        if stats.streak_days > 0:
            kpi_items.append((f"{stats.streak_days}d", tr("stats.kpi.streak")))

        for val, lbl in kpi_items:
            tile = QFrame(self)
            tile.setProperty("tile", "true")
            tl = QVBoxLayout(tile)
            tl.setContentsMargins(12, 10, 12, 10)
            tl.setSpacing(2)
            v_lbl = QLabel(val, tile)
            v_lbl.setFont(serif_font(16, bold=True))
            v_lbl.setStyleSheet(f"color: {pal.ink}; background: transparent;")
            k_lbl = QLabel(lbl, tile)
            k_lbl.setFont(sans_font(10))
            k_lbl.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
            tl.addWidget(v_lbl)
            tl.addWidget(k_lbl)
            tiles_row.addWidget(tile, 1)
        root.addLayout(tiles_row)

        # Scrollable breakdown body
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        body_w = QWidget()
        body_w.setStyleSheet("background: transparent;")
        body = QVBoxLayout(body_w)
        body.setContentsMargins(0, 0, 4, 0)
        body.setSpacing(12)

        self._add_goals_card(body)
        if any(v > 0 for _, v in stats.daily_history):
            self._add_history_card(body)

        if stats.chapters:
            self._add_bar_section(
                body, tr("stats.section.chapters"), stats.chapters, suffix=tr("stats.suffix.words")
            )
        if stats.char_counts:
            self._add_bar_section(
                body,
                tr("stats.section.characters"),
                stats.char_counts,
                suffix=tr("stats.suffix.scenes"),
            )
        if stats.pov_counts:
            self._add_bar_section(
                body, tr("stats.section.pov"), stats.pov_counts, suffix=tr("stats.suffix.scenes")
            )
        if stats.location_counts:
            self._add_bar_section(
                body,
                tr("stats.section.locations"),
                stats.location_counts,
                suffix=tr("stats.suffix.scenes"),
            )

        body.addStretch(1)
        scroll.setWidget(body_w)
        root.addWidget(scroll, 1)

    def _add_goals_card(self, parent_layout: QVBoxLayout) -> None:
        pal = current_palette()
        card = QFrame(self)
        card.setProperty("tile", "true")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        h_lbl = QLabel(tr("stats.section.goals"), card)
        h_lbl.setFont(sans_font(11, bold=True))
        h_lbl.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        cl.addWidget(h_lbl)

        # Book word goal row
        book_row = QHBoxLayout()
        b_lbl = QLabel(tr("stats.goal_book"), card)
        b_lbl.setFont(sans_font(11))
        b_lbl.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        book_row.addWidget(b_lbl)

        self.book_goal_spin = QSpinBox(card)
        self.book_goal_spin.setRange(0, 1_000_000)
        self.book_goal_spin.setSingleStep(1000)
        self.book_goal_spin.setValue(self.stats.book_word_goal)
        self.book_goal_spin.valueChanged.connect(self._on_goals_changed)
        book_row.addWidget(self.book_goal_spin)

        self._book_goal_bar = QProgressBar(card)
        self._book_goal_bar.setTextVisible(False)
        book_row.addWidget(self._book_goal_bar, 1)

        self._book_goal_pct = QLabel("", card)
        self._book_goal_pct.setFont(sans_font(10))
        self._book_goal_pct.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        self._book_goal_pct.setMinimumWidth(44)
        self._book_goal_pct.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        book_row.addWidget(self._book_goal_pct)
        cl.addLayout(book_row)

        # Daily word goal row
        daily_row = QHBoxLayout()
        d_lbl = QLabel(tr("stats.goal_daily"), card)
        d_lbl.setFont(sans_font(11))
        d_lbl.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        daily_row.addWidget(d_lbl)

        self.daily_goal_spin = QSpinBox(card)
        self.daily_goal_spin.setRange(0, 100_000)
        self.daily_goal_spin.setSingleStep(100)
        self.daily_goal_spin.setValue(self.stats.daily_word_goal)
        self.daily_goal_spin.valueChanged.connect(self._on_goals_changed)
        daily_row.addWidget(self.daily_goal_spin)

        self._daily_goal_bar = QProgressBar(card)
        self._daily_goal_bar.setTextVisible(False)
        daily_row.addWidget(self._daily_goal_bar, 1)

        self._daily_goal_pct = QLabel("", card)
        self._daily_goal_pct.setFont(sans_font(10))
        self._daily_goal_pct.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        self._daily_goal_pct.setMinimumWidth(44)
        self._daily_goal_pct.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        daily_row.addWidget(self._daily_goal_pct)
        cl.addLayout(daily_row)

        self._sync_goal_bars()
        parent_layout.addWidget(card)

    def _on_goals_changed(self) -> None:
        bw, dw = set_book_goals(
            self._book,
            self._repository,
            book_words=self.book_goal_spin.value(),
            daily_words=self.daily_goal_spin.value(),
        )
        self.stats.book_word_goal = bw
        self.stats.daily_word_goal = dw
        self._sync_goal_bars()

    def _sync_goal_bars(self) -> None:
        bw = self.stats.book_word_goal
        if bw > 0:
            self._book_goal_bar.setRange(0, bw)
            self._book_goal_bar.setValue(min(bw, self.stats.body_words))
            self._book_goal_pct.setText(f"{min(999, round(self.stats.body_words * 100 / bw))}%")
        else:
            self._book_goal_bar.setRange(0, 1)
            self._book_goal_bar.setValue(0)
            self._book_goal_pct.setText("—")

        dw = self.stats.daily_word_goal
        if dw > 0:
            self._daily_goal_bar.setRange(0, dw)
            self._daily_goal_bar.setValue(min(dw, self.stats.today_words))
            self._daily_goal_pct.setText(f"{min(999, round(self.stats.today_words * 100 / dw))}%")
        else:
            self._daily_goal_bar.setRange(0, 1)
            self._daily_goal_bar.setValue(0)
            self._daily_goal_pct.setText("—")

    def _add_history_card(self, parent_layout: QVBoxLayout) -> None:
        pal = current_palette()
        card = QFrame(self)
        card.setProperty("tile", "true")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(6)

        h_lbl = QLabel(tr("stats.section.history"), card)
        h_lbl.setFont(sans_font(11, bold=True))
        h_lbl.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        cl.addWidget(h_lbl)
        cl.addWidget(_DailyBarsWidget(self.stats.daily_history, card))
        parent_layout.addWidget(card)

    def _add_bar_section(
        self,
        parent_layout: QVBoxLayout,
        heading: str,
        rows: list[tuple[str, int]],
        *,
        suffix: str,
    ) -> None:
        card = QFrame(self)
        card.setProperty("tile", "true")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        pal = current_palette()
        h_lbl = QLabel(heading, card)
        h_lbl.setFont(sans_font(11, bold=True))
        h_lbl.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
        cl.addWidget(h_lbl)

        peak = max((v for _, v in rows), default=1) or 1
        for name, count in rows:
            r_row = QHBoxLayout()
            r_row.setSpacing(8)
            n_lbl = QLabel(name, card)
            n_lbl.setFont(sans_font(11))
            n_lbl.setStyleSheet(f"color: {pal.ink}; background: transparent;")
            n_lbl.setMinimumWidth(140)
            r_row.addWidget(n_lbl)

            bar = QProgressBar(card)
            bar.setTextVisible(False)
            bar.setRange(0, peak)
            bar.setValue(count)
            r_row.addWidget(bar, 1)

            c_lbl = QLabel(f"{count:,}{suffix}", card)
            c_lbl.setFont(sans_font(10))
            c_lbl.setStyleSheet(f"color: {pal.ink_muted}; background: transparent;")
            c_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            c_lbl.setMinimumWidth(78)
            r_row.addWidget(c_lbl)
            cl.addLayout(r_row)

        parent_layout.addWidget(card)


class WritingStatsPlugin:
    """Provides Writing Stats, Goals, Daily History, and Sprint Timer (F6 / Shelf menu)."""

    name = "writing_stats"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None
        self._session_baseline: dict[str, int] = {}
        self._last_body_words: dict[str, int] = {}

        # Sprint timer state
        self._sprint_timer: QTimer | None = None
        self._sprint_remaining: int = 0
        self._sprint_start_words: int = 0
        self._sprint_book: Book | None = None
        self._sprint_pill: WritingSprintPill | None = None
        self._sprint_watcher: _ResizeWatcher | None = None

    @property
    def sprint_active(self) -> bool:
        return self._sprint_timer is not None and self._sprint_timer.isActive()

    @property
    def sprint_remaining_seconds(self) -> int:
        return self._sprint_remaining

    def stats_for_book(self, book: Book) -> BookStats:
        fresh = (
            self._manager.repository.load_book(book.id) or book
            if self._manager is not None
            else book
        )
        raw = compute_book_stats(fresh)
        baseline = self._session_baseline.get(fresh.id)
        if baseline is not None:
            raw.session_delta = raw.body_words - baseline
        return raw

    def open_dialog(self, parent: Any, book: Book, *, book_view: Any = None) -> BookStats:
        stats = self.stats_for_book(book)
        repo = self._manager.repository if self._manager is not None else None

        def _launch_sprint() -> None:
            if book_view is not None:
                self.open_sprint_dialog(parent, book_view, book)

        dlg = WritingStatsDialog(
            book,
            stats,
            parent=parent,
            repository=repo,
            on_start_sprint=_launch_sprint if book_view is not None else None,
        )
        dlg.exec()
        return stats

    def open_sprint_dialog(self, parent: Any, book_view: Any, book: Book) -> None:
        dlg = SprintTimerDialog(self, book_view, book, parent=parent)
        dlg.exec()

    def start_sprint(self, book_view: Any, book: Book, *, minutes: int = 25) -> None:
        self.stop_sprint()
        self._sprint_book = book
        self._sprint_remaining = max(1, int(minutes)) * 60
        self._sprint_start_words = compute_book_stats(book).body_words

        if book_view is not None:
            pill = WritingSprintPill(book_view, self.stop_sprint)
            watcher = _ResizeWatcher(book_view, pill.reposition)
            book_view.installEventFilter(watcher)
            self._sprint_pill = pill
            self._sprint_watcher = watcher
            self._update_sprint_pill()
            pill.show()
            pill.reposition()

        timer = QTimer()
        timer.setInterval(1000)
        timer.timeout.connect(self._on_sprint_tick)
        timer.start()
        self._sprint_timer = timer

    def stop_sprint(self) -> None:
        if self._sprint_timer is not None:
            self._sprint_timer.stop()
            self._sprint_timer.deleteLater()
            self._sprint_timer = None
        if self._sprint_watcher is not None:
            with contextlib.suppress(RuntimeError):
                parent = self._sprint_watcher.parent()
                if parent is not None:
                    parent.removeEventFilter(self._sprint_watcher)
                self._sprint_watcher.deleteLater()
            self._sprint_watcher = None
        if self._sprint_pill is not None:
            with contextlib.suppress(RuntimeError):
                self._sprint_pill.hide()
                self._sprint_pill.deleteLater()
            self._sprint_pill = None
        self._sprint_remaining = 0
        self._sprint_book = None

    def _update_sprint_pill(self) -> None:
        if self._sprint_pill is None or self._sprint_book is None:
            return
        mins, secs = divmod(max(0, self._sprint_remaining), 60)
        delta = compute_book_stats(self._sprint_book).body_words - self._sprint_start_words
        sign = "+" if delta >= 0 else ""
        self._sprint_pill.label.setText(f"{mins:02d}:{secs:02d}  ·  {sign}{delta}")
        self._sprint_pill.reposition()

    def _on_sprint_tick(self) -> None:
        self._sprint_remaining = max(0, self._sprint_remaining - 1)
        self._update_sprint_pill()
        if self._sprint_remaining <= 0:
            if self._manager is not None:
                self._manager.events.emit("sprint.finished", book=self._sprint_book)
            self.stop_sprint()

    def _on_book_opened(self, book: Book, **_: Any) -> None:
        words = compute_book_stats(book).body_words
        self._session_baseline[book.id] = words
        self._last_body_words[book.id] = words

    def _on_page_saved(self, book: Book, **_: Any) -> None:
        current = compute_book_stats(book).body_words
        prev = self._last_body_words.get(book.id, current)
        delta = current - prev
        self._last_body_words[book.id] = current
        if delta > 0 and self._manager is not None:
            today_iso = datetime.now(UTC).date().isoformat()
            log = get_daily_log(book)
            log[today_iso] = log.get(today_iso, 0) + delta
            book.metadata["daily_log"] = log
            self._manager.repository.save_metadata(book)
        if self._sprint_book is not None and self._sprint_book.id == book.id:
            self._update_sprint_pill()

    def _on_theme_changed(self, **_: Any) -> None:
        if self._sprint_pill is not None:
            with contextlib.suppress(RuntimeError):
                self._sprint_pill.apply_theme()

    def _on_book_closed(self, **_: Any) -> None:
        self.stop_sprint()

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        sc = QShortcut(QKeySequence("F6"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.open_dialog(book_view, book, book_view=book_view))

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_book_context_action(self.name, lambda: tr("stats.menu"), self.open_dialog)
        manager.add_editor_enhancer(self.name, self._attach_editor)
        manager.subscribe_for(self.name, "book.opened", self._on_book_opened)
        manager.subscribe_for(self.name, "page.saved", self._on_page_saved)
        manager.subscribe_for(self.name, "book.closed", self._on_book_closed)
        manager.subscribe_for(self.name, "app.theme_changed", self._on_theme_changed)

    def unregister(self, manager: PluginManager) -> None:
        self.stop_sprint()
        self._session_baseline.clear()
        self._last_body_words.clear()
        manager.state.book_context_actions.pop(self.name, None)
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> WritingStatsPlugin:
    return WritingStatsPlugin()
