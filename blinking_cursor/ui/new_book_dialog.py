"""Minimalistic dialog to name a new book and choose its practical trim size."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import (
    BOOK_SIZES,
    DEFAULT_BOOK_SIZE,
    BookSizeKey,
    BookSizeSpec,
    size_label,
)
from blinking_cursor.ui.theme import current_palette, sans_font, serif_font


class _SizeOptionButton(QPushButton):
    """Visual book-height button showing proportional height and trim dimensions."""

    def __init__(self, spec: BookSizeSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(96, 126)

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        checked = self.isChecked()
        hovered = self.underMouse()

        pal = current_palette()
        bg = QColor(pal.paper_bg if (checked or hovered) else pal.surface_elevated)
        border = QColor(pal.ink if checked else pal.border_subtle)
        p.setBrush(bg)
        p.setPen(QPen(border, 1.6 if checked else 1.0))
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 6, 6)

        # Proportional miniature book silhouette standing on a common baseline
        max_h = 54.0
        scale = max_h / 268.0
        bh = self.spec.spine_height * scale
        bw = max(18.0, bh * self.spec.page_aspect)
        baseline_y = 68.0
        bx = (self.width() - bw) / 2.0
        by = baseline_y - bh

        p.setBrush(QColor(pal.ink if checked else pal.ink_muted))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 2, 2)

        # Mini spine hinge line
        p.setPen(QPen(QColor(255, 255, 255, 75), 1.0))
        p.drawLine(int(bx + 4), int(by + 2), int(bx + 4), int(by + bh - 2))

        # Size label and trim dimensions
        p.setPen(QColor(pal.ink if checked else pal.ink_muted))
        p.setFont(sans_font(11, medium=True))
        p.drawText(
            QRectF(4, 76, self.width() - 8, 20),
            Qt.AlignmentFlag.AlignCenter,
            size_label(self.spec.key),
        )

        p.setPen(QColor(pal.ink_muted))
        p.setFont(sans_font(9))
        p.drawText(
            QRectF(4, 96, self.width() - 8, 18),
            Qt.AlignmentFlag.AlignCenter,
            self.spec.trim,
        )
        p.end()


class NewBookDialog(QDialog):
    """Asks only for book name and practical book size."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("new_book.title"))
        self.setModal(True)
        self.setFixedWidth(452)
        pal = current_palette()
        self.setStyleSheet(
            f"""
            QDialog {{
                background: {pal.studio_bg};
                color: {pal.ink};
            }}
            QLineEdit {{
                background: {pal.paper_bg};
                color: {pal.ink};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 10px 12px;
            }}
            QLineEdit:focus {{
                border: 1.5px solid {pal.ink};
            }}
            QPushButton#createBtn {{
                background: {pal.ink};
                color: {pal.paper_bg};
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
            }}
            QPushButton#createBtn:hover {{
                background: {pal.ink_muted};
            }}
            QPushButton#cancelBtn {{
                background: transparent;
                color: {pal.ink_muted};
                border: 1px solid {pal.border_subtle};
                border-radius: 6px;
                padding: 8px 16px;
            }}
            QPushButton#cancelBtn:hover {{
                color: {pal.ink};
                border-color: {pal.ink};
            }}
            """
        )

        self._selected_size: BookSizeKey = DEFAULT_BOOK_SIZE
        self._size_buttons: dict[BookSizeKey, _SizeOptionButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 22)
        layout.setSpacing(18)

        self.title_input = QLineEdit(self)
        self.title_input.setPlaceholderText(tr("new_book.placeholder"))
        self.title_input.setFont(serif_font(15))
        layout.addWidget(self.title_input)

        sizes_row = QHBoxLayout()
        sizes_row.setSpacing(10)
        for key, spec in BOOK_SIZES.items():
            btn = _SizeOptionButton(spec, self)
            btn.setChecked(key == DEFAULT_BOOK_SIZE)
            btn.clicked.connect(lambda _checked=False, k=key: self._select_size(k))
            self._size_buttons[key] = btn
            sizes_row.addWidget(btn)
        layout.addLayout(sizes_row)

        actions = QHBoxLayout()
        actions.addStretch(1)

        cancel_btn = QPushButton(tr("app.cancel"), self)
        cancel_btn.setObjectName("cancelBtn")
        cancel_btn.setFont(sans_font(12))
        cancel_btn.clicked.connect(self.reject)
        actions.addWidget(cancel_btn)

        create_btn = QPushButton(tr("app.create"), self)
        create_btn.setObjectName("createBtn")
        create_btn.setFont(sans_font(12, medium=True))
        create_btn.setDefault(True)
        create_btn.clicked.connect(self.accept)
        actions.addWidget(create_btn)

        layout.addLayout(actions)
        self.title_input.setFocus()

    def _select_size(self, key: BookSizeKey) -> None:
        self._selected_size = key
        for k, btn in self._size_buttons.items():
            btn.setChecked(k == key)

    @property
    def book_title(self) -> str:
        return self.title_input.text().strip() or tr("app.untitled")

    @property
    def book_size(self) -> BookSizeKey:
        return self._selected_size
