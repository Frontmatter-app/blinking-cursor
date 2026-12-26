"""Tests for procedural book foley WAVs and pluggable sound_effects event triggers."""

from __future__ import annotations

import wave
from pathlib import Path

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent

from blinking_cursor.core.storage import BookRepository
from blinking_cursor.features.sound_effects import (
    ASSETS_DIR,
    SOUND_CATEGORIES,
    discover_sound_variants,
)
from blinking_cursor.features.sound_effects.synth import SOUND_GENERATORS, ensure_sound_files
from blinking_cursor.ui.main_window import MainWindow


def test_bundled_cc0_foley_assets_are_present_and_valid_wavs() -> None:
    variants = discover_sound_variants(ASSETS_DIR)
    assert set(variants.keys()) == set(SOUND_CATEGORIES)
    assert len(variants["page_flip"]) == 3
    assert len(variants["book_drop"]) == 3
    assert len(variants["book_hit"]) == 3
    assert len(variants["book_drag"]) == 2
    for paths in variants.values():
        for wav_path in paths:
            assert wav_path.is_file()
            with wave.open(str(wav_path), "rb") as wf:
                assert wf.getnchannels() == 1
                assert wf.getsampwidth() == 2
                assert wf.getnframes() > 500


def test_foley_wav_synthesis_creates_valid_wave_files(tmp_path: Path) -> None:
    paths = ensure_sound_files(tmp_path / "sounds")
    assert set(paths.keys()) == set(SOUND_GENERATORS.keys())
    for wav_path in paths.values():
        assert wav_path.is_file()
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getnframes() > 500


def test_sound_effects_trigger_on_drag_hit_drop_open_and_flip(qtbot, tmp_path: Path) -> None:
    repo = BookRepository(tmp_path)
    b1 = repo.create_book("Book A", size="trade")
    b2 = repo.create_book("Book B", size="trade")
    b3 = repo.create_book("Book C", size="trade")
    repo.set_shelf_order([b1.id, b2.id, b3.id])

    win = MainWindow(repository=repo, disabled_plugins={"shelf_animation", "page_flip"})
    qtbot.addWidget(win)
    win.resize(960, 620)
    win.show()
    qtbot.waitExposed(win)

    sfx = win.plugins.state.services["sound_effects"]
    sfx.played_log.clear()

    canvas = win.shelf_view._canvas
    r1 = canvas.book_rect(b1.id)
    r2 = canvas.book_rect(b2.id)
    r3 = canvas.book_rect(b3.id)

    start = r1.center()
    mid = QPointF(r2.center().x() + 10.0, r2.center().y())
    end = QPointF(r3.right() + 24.0, r3.center().y())

    canvas.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            start,
            start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    canvas.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            mid,
            mid,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    canvas.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            end,
            end,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    canvas.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            end,
            end,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )

    assert "book_drag" in sfx.played_log
    assert "book_hit" in sfx.played_log
    assert "book_drop" in sfx.played_log

    # Open book and flip pages
    sfx.played_log.clear()
    win.open_book(b1)
    assert "book_open" in sfx.played_log

    win.book_view.next_spread()
    assert "page_flip" in sfx.played_log

    # Removing sound_effects plugin cleanly stops all sound hooks
    win.plugins.unregister("sound_effects")
    sfx.played_log.clear()
    win.book_view.prev_spread()
    assert sfx.played_log == []
