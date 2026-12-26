"""Warm paper, cloth, and wood palettes (Light & Dark) plus cross-platform fonts."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from PyQt6.QtGui import QFont

logger = logging.getLogger(__name__)

ThemeMode = Literal["light", "dark"]


@dataclass(frozen=True)
class ThemePalette:
    """Complete color tokens for a light (lamp on) or dark (lamp off) studio theme."""

    mode: ThemeMode
    studio_bg: str
    desk_bg: str
    paper_bg: str
    paper_underside: str
    note_paper_bg: str
    ink: str
    ink_muted: str
    ink_faint: str
    plank_top: str
    plank_highlight: str
    plank_front: str
    plank_shadow: str
    book_board_fallback: str
    selection_bg: str
    scrollbar_handle: str
    scrollbar_hover: str
    endpaper_bg: str
    endpaper_plate: str
    page_border: str
    page_edge_fallback: str
    border_subtle: str
    surface_elevated: str
    # Writing & syntax highlighting tokens
    syn_heading_1: str
    syn_heading_2: str
    syn_heading_3: str
    syn_heading_4: str
    syn_marker: str
    syn_synopsis_key: str
    syn_synopsis_text: str
    syn_comment: str
    syn_bold: str
    syn_italic: str
    syn_strike: str
    syn_mark_bg: str
    syn_mark_fg: str
    syn_link: str
    syn_shortcode: str
    tag_keyword: str
    tag_value: str
    tag_colon: str
    dialogue_fg: str
    focus_dim_rgba: tuple[int, int, int, int]
    find_active_bg: str
    find_active_fg: str
    find_other_bg: str
    find_other_fg: str


LIGHT_PALETTE = ThemePalette(
    mode="light",
    studio_bg="#f5f1e8",
    desk_bg="#efe9dc",
    paper_bg="#fcf9f2",
    paper_underside="#f5efe2",
    note_paper_bg="#f6f0e1",
    ink="#2a2520",
    ink_muted="#8d8274",
    ink_faint="#c2b8a8",
    plank_top="#dfd3be",
    plank_highlight="#eadfcd",
    plank_front="#bfa482",
    plank_shadow="#8a6d4b",
    book_board_fallback="#5d5a55",
    selection_bg="#dfd3be",
    scrollbar_handle="#cfc4b2",
    scrollbar_hover="#a89b88",
    endpaper_bg="#eae1d0",
    endpaper_plate="#f5efe2",
    page_border="#c4b9a8",
    page_edge_fallback="#f1eadc",
    border_subtle="#cfc4b2",
    surface_elevated="#efe9dc",
    syn_heading_1="#241d15",
    syn_heading_2="#241d15",
    syn_heading_3="#33291f",
    syn_heading_4="#45382b",
    syn_marker="#a89d8e",
    syn_synopsis_key="#8f6a2e",
    syn_synopsis_text="#6b6154",
    syn_comment="#8f8476",
    syn_bold="#1f1912",
    syn_italic="#3a2f24",
    syn_strike="#91867a",
    syn_mark_bg="#f4e3a3",
    syn_mark_fg="#241d15",
    syn_link="#2f4f8f",
    syn_shortcode="#9a5233",
    tag_keyword="#b0502d",
    tag_value="#2c7a76",
    tag_colon="#a89d8e",
    dialogue_fg="#2c5e6b",
    focus_dim_rgba=(150, 140, 126, 125),
    find_active_bg="#f0ce6e",
    find_active_fg="#2a2520",
    find_other_bg="#f8ebc2",
    find_other_fg="#2a2520",
)

DARK_PALETTE = ThemePalette(
    mode="dark",
    studio_bg="#171412",
    desk_bg="#14110f",
    paper_bg="#211d19",
    paper_underside="#1b1714",
    note_paper_bg="#26201a",
    ink="#ebe3d5",
    ink_muted="#9b8f80",
    ink_faint="#5c5349",
    plank_top="#3a3027",
    plank_highlight="#483c31",
    plank_front="#2a221b",
    plank_shadow="#120e0b",
    book_board_fallback="#3b3733",
    selection_bg="#3e342a",
    scrollbar_handle="#4b4137",
    scrollbar_hover="#6a5c4e",
    endpaper_bg="#29231d",
    endpaper_plate="#211d19",
    page_border="#383028",
    page_edge_fallback="#2d2721",
    border_subtle="#3e362e",
    surface_elevated="#2b2520",
    syn_heading_1="#f7efe0",
    syn_heading_2="#f2e8d6",
    syn_heading_3="#e6dac6",
    syn_heading_4="#d8cbb5",
    syn_marker="#6e6357",
    syn_synopsis_key="#e0b25c",
    syn_synopsis_text="#b8ab9a",
    syn_comment="#8a7f71",
    syn_bold="#faf3e6",
    syn_italic="#dfd3be",
    syn_strike="#7c7266",
    syn_mark_bg="#6b5523",
    syn_mark_fg="#fbf4e4",
    syn_link="#7da7e8",
    syn_shortcode="#e08963",
    tag_keyword="#e28760",
    tag_value="#6cc2ba",
    tag_colon="#766b5e",
    dialogue_fg="#82bfd0",
    focus_dim_rgba=(132, 121, 108, 120),
    find_active_bg="#7a5e22",
    find_active_fg="#fbf4e4",
    find_other_bg="#47391e",
    find_other_fg="#ebe3d5",
)

PALETTES: dict[ThemeMode, ThemePalette] = {
    "light": LIGHT_PALETTE,
    "dark": DARK_PALETTE,
}

# Backwards-compatible default light palette constants
STUDIO_BG = LIGHT_PALETTE.studio_bg
DESK_BG = LIGHT_PALETTE.desk_bg
PAPER_BG = LIGHT_PALETTE.paper_bg
PAPER_UNDERSIDE = LIGHT_PALETTE.paper_underside
INK = LIGHT_PALETTE.ink
INK_MUTED = LIGHT_PALETTE.ink_muted
INK_FAINT = LIGHT_PALETTE.ink_faint
PLANK_TOP = LIGHT_PALETTE.plank_top
PLANK_HIGHLIGHT = LIGHT_PALETTE.plank_highlight
PLANK_FRONT = LIGHT_PALETTE.plank_front
PLANK_SHADOW = LIGHT_PALETTE.plank_shadow
BOOK_BOARD_FALLBACK = LIGHT_PALETTE.book_board_fallback


def _settings_path() -> Path:
    env_home = os.environ.get("BLINKING_CURSOR_HOME")
    base = Path(env_home).expanduser() if env_home else (Path.home() / ".blinking-cursor")
    return base / "settings.json"


class ThemeManager:
    """Manages light (lamp on) and dark (lamp off) theme state, persistence, and live updates."""

    def __init__(self) -> None:
        self._mode: ThemeMode = "light"
        self._listeners: list[Callable[[ThemeMode], None]] = []

    @property
    def mode(self) -> ThemeMode:
        return self._mode

    @property
    def is_dark(self) -> bool:
        return self._mode == "dark"

    @property
    def palette(self) -> ThemePalette:
        return PALETTES[self._mode]

    def set_theme(self, mode: str, *, persist: bool = True) -> ThemeMode:
        normalized: ThemeMode = "dark" if str(mode).strip().lower() == "dark" else "light"
        changed = normalized != self._mode
        self._mode = normalized
        if persist:
            self._save_preference(normalized)
        if changed:
            for cb in list(self._listeners):
                try:
                    cb(normalized)
                except Exception:
                    logger.exception("Theme change listener failed")
        return normalized

    def toggle(self, *, persist: bool = True) -> ThemeMode:
        return self.set_theme("light" if self._mode == "dark" else "dark", persist=persist)

    def load_saved_theme(self) -> ThemeMode:
        path = _settings_path()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                saved = data.get("theme")
                if isinstance(saved, str) and saved.strip().lower() in ("light", "dark"):
                    return self.set_theme(saved, persist=False)
            except Exception:
                logger.debug("Could not read saved theme preference")
        return self.set_theme("light", persist=False)

    def subscribe(self, callback: Callable[[ThemeMode], None]) -> Callable[[], None]:
        self._listeners.append(callback)

        def _unsub() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return _unsub

    @staticmethod
    def _save_preference(mode: ThemeMode) -> None:
        path = _settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data: dict[str, Any] = {}
            if path.is_file():
                existing = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    data = existing
            data["theme"] = mode
            path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception:
            logger.debug("Could not persist theme preference")


_DEFAULT_THEME: ThemeManager | None = None


def get_theme() -> ThemeManager:
    global _DEFAULT_THEME
    if _DEFAULT_THEME is None:
        _DEFAULT_THEME = ThemeManager()
    return _DEFAULT_THEME


def current_theme() -> ThemeMode:
    return get_theme().mode


def is_dark_theme() -> bool:
    return get_theme().is_dark


def current_palette() -> ThemePalette:
    return get_theme().palette


def set_theme(mode: str, *, persist: bool = True) -> ThemeMode:
    return get_theme().set_theme(mode, persist=persist)


def toggle_theme(*, persist: bool = True) -> ThemeMode:
    return get_theme().toggle(persist=persist)


SERIF_FAMILIES: list[str] = [
    "Georgia",
    "Palatino",
    "Liberation Serif",
    "Noto Serif",
    "DejaVu Serif",
    "Times New Roman",
]

SANS_FAMILIES: list[str] = [
    "Helvetica Neue",
    "Segoe UI",
    "SF Pro Text",
    "Inter",
    "Ubuntu",
    "Noto Sans",
    "DejaVu Sans",
    "Arial",
]


def serif_font(size_pt: int, *, bold: bool = False) -> QFont:
    font = QFont()
    font.setStyleHint(QFont.StyleHint.Serif)
    font.setFamilies(SERIF_FAMILIES)
    font.setPointSize(size_pt)
    if bold:
        font.setWeight(QFont.Weight.Bold)
    return font


def sans_font(size_pt: int, *, medium: bool = False, bold: bool = False) -> QFont:
    font = QFont()
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setFamilies(SANS_FAMILIES)
    font.setPointSize(size_pt)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)
    elif medium:
        font.setWeight(QFont.Weight.Medium)
    return font
