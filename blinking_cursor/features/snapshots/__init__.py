"""Pluggable Snapshots & Version History (Ctrl+Shift+S): local editions, diff view, and restore."""

from __future__ import annotations

import difflib
import html
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book, Page, PageKind
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import atomic_write_text
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.theme import current_palette, sans_font, serif_font

_RX_SLUG = re.compile(r"[^a-zA-Z0-9]+")


@dataclass(frozen=True)
class SnapshotInfo:
    """Metadata and path for a saved manuscript snapshot."""

    id: str
    label: str
    created_at: str
    word_count: int
    page_count: int
    path: Path


class SnapshotStore:
    """Stores timestamped JSON snapshots under books/<book_id>/snapshots/."""

    def __init__(self, repository: BookRepository) -> None:
        self._repo = repository

    def snapshots_dir(self, book_id: str) -> Path:
        return self._repo.root / book_id / "snapshots"

    def create_snapshot(self, book: Book, label: str = "") -> SnapshotInfo:
        snap_dir = self.snapshots_dir(book.id)
        snap_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(UTC)
        stamp = now.strftime("%Y%m%d_%H%M%S_%f")
        clean_label = label.strip() or now.strftime("%Y-%m-%d %H:%M")
        slug = _RX_SLUG.sub("-", clean_label.lower()).strip("-")[:28] or "snapshot"
        snap_id = f"{stamp}_{slug}"
        path = snap_dir / f"{snap_id}.json"

        word_count = sum(
            len(pg.content.split()) for pg in book.pages if pg.kind != "endpaper"
        )
        payload = {
            "id": snap_id,
            "label": clean_label,
            "created_at": now.isoformat(timespec="seconds"),
            "title": book.title,
            "size": book.size,
            "word_count": word_count,
            "pages": [
                {
                    "index": pg.index,
                    "kind": pg.kind,
                    "section": pg.section,
                    "numbered": pg.numbered,
                    "content": pg.content,
                }
                for pg in book.pages
            ],
        }
        atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return SnapshotInfo(
            id=snap_id,
            label=clean_label,
            created_at=payload["created_at"],
            word_count=word_count,
            page_count=len(book.pages),
            path=path,
        )

    def list_snapshots(self, book: Book) -> list[SnapshotInfo]:
        snap_dir = self.snapshots_dir(book.id)
        if not snap_dir.is_dir():
            return []
        items: list[SnapshotInfo] = []
        for f in sorted(snap_dir.glob("*.json"), reverse=True):
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
                items.append(
                    SnapshotInfo(
                        id=str(raw.get("id") or f.stem),
                        label=str(raw.get("label") or f.stem),
                        created_at=str(raw.get("created_at") or ""),
                        word_count=int(raw.get("word_count") or 0),
                        page_count=len(raw.get("pages") or ()),
                        path=f,
                    )
                )
            except Exception:
                continue
        return items

    def load_snapshot_pages(self, snapshot: SnapshotInfo) -> list[Page]:
        raw = json.loads(snapshot.path.read_text(encoding="utf-8"))
        pages: list[Page] = []
        for idx, item in enumerate(raw.get("pages") or ()):
            raw_kind = item.get("kind")
            kind: PageKind = (
                "endpaper"
                if raw_kind == "endpaper"
                else ("front_matter" if raw_kind == "front_matter" else "body")
            )
            pages.append(
                Page(
                    index=idx,
                    content=str(item.get("content") or ""),
                    kind=kind,
                    section=str(item.get("section") or ""),
                    numbered=bool(item.get("numbered", True)),
                )
            )
        return pages

    def diff_against_book(self, book: Book, snapshot: SnapshotInfo) -> list[tuple[int, str]]:
        """Return list of (page_index, unified_diff) comparing snapshot -> current book."""
        snap_pages = self.load_snapshot_pages(snapshot)
        max_len = max(len(book.pages), len(snap_pages))
        diffs: list[tuple[int, str]] = []
        for idx in range(max_len):
            old_txt = snap_pages[idx].content if idx < len(snap_pages) else ""
            new_txt = book.pages[idx].content if idx < len(book.pages) else ""
            if old_txt == new_txt:
                continue
            pnum = (
                book.display_page_number(idx)
                if idx < len(book.pages)
                else f"#{idx + 1}"
            ) or f"#{idx + 1}"
            diff_lines = list(
                difflib.unified_diff(
                    old_txt.splitlines(),
                    new_txt.splitlines(),
                    fromfile=f"{snapshot.label} (p. {pnum})",
                    tofile=f"Current (p. {pnum})",
                    lineterm="",
                )
            )
            if diff_lines:
                diffs.append((idx, "\n".join(diff_lines)))
        return diffs

    def restore_snapshot(
        self,
        book: Book,
        snapshot: SnapshotInfo,
        *,
        create_safety_backup: bool = True,
    ) -> bool:
        if not snapshot.path.is_file():
            return False
        if create_safety_backup:
            self.create_snapshot(book, label=tr("snapshots.before_restore"))
        pages = self.load_snapshot_pages(snapshot)
        if not pages:
            return False
        book.pages = pages
        self._repo.save_book(book)
        return True

    def delete_snapshot(self, snapshot: SnapshotInfo) -> bool:
        if snapshot.path.is_file():
            snapshot.path.unlink()
            return True
        return False


def _render_diff_html(diffs: list[tuple[int, str]]) -> str:
    pal = current_palette()
    if not diffs:
        return f"<p style='color:{pal.ink_muted};'>{html.escape(tr('snapshots.no_changes'))}</p>"
    blocks: list[str] = []
    for _idx, text in diffs:
        lines_html: list[str] = []
        for ln in text.splitlines():
            esc = html.escape(ln)
            if ln.startswith(("+++", "---", "@@")):
                lines_html.append(
                    f"<div style='color:{pal.ink_muted}; font-weight:600;'>{esc}</div>"
                )
            elif ln.startswith("+"):
                lines_html.append(f"<div style='color:#2f7a4b;'>{esc}</div>")
            elif ln.startswith("-"):
                lines_html.append(f"<div style='color:#b83a2d;'>{esc}</div>")
            else:
                lines_html.append(f"<div style='color:{pal.ink};'>{esc}</div>")
        blocks.append(
            "<div style='font-family:monospace; font-size:11px; margin-bottom:12px;'>"
            + "".join(lines_html)
            + "</div>"
        )
    return "".join(blocks)


class SnapshotsDialog(QDialog):
    """Warm-paper Snapshots & Version History dialog with unified diff preview and restore."""

    def __init__(
        self,
        book: Book,
        store: SnapshotStore,
        manager: PluginManager,
        book_view: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._book = book
        self._store = store
        self._manager = manager
        self._book_view = book_view
        self._snapshots: list[SnapshotInfo] = []
        self.restored = False

        self.setWindowTitle(tr("snapshots.window_title", title=book.title))
        self.setModal(True)
        self.resize(780, 520)

        pal = current_palette()
        self.setStyleSheet(
            f"""
            QDialog {{ background: {pal.studio_bg}; color: {pal.ink}; }}
            QListWidget, QTextBrowser {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 6px;
            }}
            QListWidget::item {{ padding: 6px 8px; border-radius: 4px; }}
            QListWidget::item:selected {{ background: {pal.selection_bg}; color: {pal.ink}; }}
            QPushButton {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 5px;
                padding: 5px 10px;
            }}
            QPushButton:hover {{ background: {pal.surface_elevated}; }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QLabel(book.title, self)
        hdr.setFont(serif_font(16, bold=True))
        hdr.setStyleSheet(f"color: {pal.ink}; background: transparent;")
        root.addWidget(hdr)

        split = QHBoxLayout()
        split.setSpacing(12)

        left = QVBoxLayout()
        self.snap_list = QListWidget(self)
        self.snap_list.setFont(sans_font(11))
        self.snap_list.currentRowChanged.connect(self._on_selected)
        left.addWidget(self.snap_list, 1)

        btn_row = QHBoxLayout()
        self.save_btn = QPushButton(tr("snapshots.save_new"), self)
        self.save_btn.setFont(sans_font(11, bold=True))
        self.save_btn.clicked.connect(self._on_save_new)
        btn_row.addWidget(self.save_btn)

        self.restore_btn = QPushButton(tr("snapshots.restore"), self)
        self.restore_btn.setFont(sans_font(11))
        self.restore_btn.clicked.connect(self._on_restore)
        btn_row.addWidget(self.restore_btn)

        self.delete_btn = QPushButton(tr("app.delete"), self)
        self.delete_btn.setFont(sans_font(11))
        self.delete_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(self.delete_btn)
        left.addLayout(btn_row)

        split.addLayout(left, 2)

        self.diff_browser = QTextBrowser(self)
        self.diff_browser.setFont(sans_font(11))
        split.addWidget(self.diff_browser, 3)

        root.addLayout(split, 1)
        self._reload()

    def _reload(self) -> None:
        self._snapshots = self._store.list_snapshots(self._book)
        self.snap_list.clear()
        for snap in self._snapshots:
            ts = snap.created_at.replace("T", " ").replace("+00:00", " UTC")
            text = f"{snap.label}\n{ts}  ·  {tr('focus.word_count', count=f'{snap.word_count:,}')}"
            self.snap_list.addItem(QListWidgetItem(text))
        has_any = bool(self._snapshots)
        self.restore_btn.setEnabled(has_any)
        self.delete_btn.setEnabled(has_any)
        if has_any:
            self.snap_list.setCurrentRow(0)
        else:
            self.diff_browser.setHtml(
                f"<p style='color:{current_palette().ink_muted};'>"
                f"{html.escape(tr('snapshots.empty'))}</p>"
            )

    def _selected_snapshot(self) -> SnapshotInfo | None:
        row = self.snap_list.currentRow()
        if 0 <= row < len(self._snapshots):
            return self._snapshots[row]
        return None

    def _on_selected(self, _row: int) -> None:
        snap = self._selected_snapshot()
        if snap is None:
            return
        diffs = self._store.diff_against_book(self._book, snap)
        self.diff_browser.setHtml(_render_diff_html(diffs))

    def _on_save_new(self) -> None:
        label, ok = QInputDialog.getText(
            self,
            tr("snapshots.new_title"),
            tr("snapshots.new_prompt"),
        )
        if ok:
            self._store.create_snapshot(self._book, label=label)
            self._reload()

    def _on_restore(self) -> None:
        snap = self._selected_snapshot()
        if snap is None:
            return
        ans = QMessageBox.question(
            self,
            tr("snapshots.restore"),
            tr("snapshots.restore_confirm", label=snap.label),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        if self._store.restore_snapshot(self._book, snap, create_safety_backup=True):
            self.restored = True
            self._manager.events.emit("book.restored", book=self._book)
            self._manager.events.emit("page.inserted", book=self._book, page_index=0)
            if self._book_view is not None and getattr(self._book_view, "book", None) is not None:
                self._book_view.open_book(self._book)
            self._reload()

    def _on_delete(self) -> None:
        snap = self._selected_snapshot()
        if snap is not None and self._store.delete_snapshot(snap):
            self._reload()


class SnapshotsPlugin:
    """Provides named local manuscript snapshots, diff viewer, and safe restore."""

    name = "snapshots"

    def __init__(self) -> None:
        self._manager: PluginManager | None = None
        self._store: SnapshotStore | None = None

    @property
    def store(self) -> SnapshotStore:
        assert self._store is not None
        return self._store

    def create_snapshot(self, book: Book, label: str = "") -> SnapshotInfo | None:
        if self._store is None:
            return None
        return self._store.create_snapshot(book, label=label)

    def quick_snapshot(self, parent: Any, book: Book) -> SnapshotInfo | None:
        label, ok = QInputDialog.getText(
            parent,
            tr("snapshots.new_title"),
            tr("snapshots.new_prompt"),
        )
        if ok:
            return self.create_snapshot(book, label=label)
        return None

    def open_dialog(self, parent: Any, book: Book, *, book_view: Any = None) -> bool:
        if self._manager is None or self._store is None:
            return False
        fresh = self._manager.repository.load_book(book.id) or book
        dlg = SnapshotsDialog(fresh, self._store, self._manager, book_view=book_view, parent=parent)
        dlg.exec()
        return dlg.restored

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        book_view = editor.parentWidget().parentWidget() if editor.parentWidget() else None
        sc = QShortcut(QKeySequence("Ctrl+Shift+S"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.quick_snapshot(book_view, book))

        def _cleanup() -> None:
            sc.setEnabled(False)
            sc.deleteLater()

        return _cleanup

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        self._store = SnapshotStore(manager.repository)
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)

    def unregister(self, manager: PluginManager) -> None:
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._store = None
        self._manager = None


def create_plugin() -> SnapshotsPlugin:
    return SnapshotsPlugin()
