"""Centralized UI label registry and internationalization (i18n) manager."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QApplication

logger = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"
DEFAULT_LANGUAGE = "en"


@dataclass(frozen=True)
class LocaleInfo:
    """Metadata and typographic conventions for a supported UI & writing locale."""

    code: str
    native_name: str
    rtl: bool = False
    quote_double: tuple[str, str] = ("\u201c", "\u201d")
    quote_single: tuple[str, str] = ("\u2018", "\u2019")


def _settings_path() -> Path:
    env_home = os.environ.get("BLINKING_CURSOR_HOME")
    base = Path(env_home).expanduser() if env_home else (Path.home() / ".blinking-cursor")
    return base / "settings.json"


def _load_locale_file(path: Path) -> tuple[LocaleInfo, dict[str, str]]:
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    meta = raw.get("_meta", {})
    code = str(meta.get("code") or path.stem).lower()
    native_name = str(meta.get("native_name") or code.upper())
    rtl = bool(meta.get("rtl", False))
    qd = meta.get("quote_double", ["\u201c", "\u201d"])
    qs = meta.get("quote_single", ["\u2018", "\u2019"])
    info = LocaleInfo(
        code=code,
        native_name=native_name,
        rtl=rtl,
        quote_double=(str(qd[0]), str(qd[1])) if len(qd) >= 2 else ("\u201c", "\u201d"),
        quote_single=(str(qs[0]), str(qs[1])) if len(qs) >= 2 else ("\u2018", "\u2019"),
    )
    strings = {
        str(k): str(v)
        for k, v in raw.items()
        if k != "_meta" and isinstance(v, str)
    }
    return info, strings


class I18nManager:
    """Loads bundled JSON catalogs, resolves centralized UI labels, and switches live."""

    def __init__(self, locales_dir: Path | None = None) -> None:
        self._locales_dir = locales_dir or LOCALES_DIR
        self._locales: dict[str, LocaleInfo] = {}
        self._catalogs: dict[str, dict[str, str]] = {}
        self._language: str = DEFAULT_LANGUAGE
        self._listeners: list[Callable[[str], None]] = []
        self._reload_catalogs()

    def _reload_catalogs(self) -> None:
        self._locales.clear()
        self._catalogs.clear()
        if not self._locales_dir.is_dir():
            return
        for path in sorted(self._locales_dir.glob("*.json")):
            try:
                info, strings = _load_locale_file(path)
                self._locales[info.code] = info
                self._catalogs[info.code] = strings
            except Exception:
                logger.exception("Failed to load locale file %s", path)

    @property
    def language(self) -> str:
        return self._language

    def current_locale(self) -> LocaleInfo:
        return self._locales.get(
            self._language,
            self._locales.get(DEFAULT_LANGUAGE, LocaleInfo(DEFAULT_LANGUAGE, "English")),
        )

    def available_locales(self) -> list[LocaleInfo]:
        """Return locales with English first, followed by remaining locales sorted by code."""
        items = list(self._locales.values())
        items.sort(key=lambda loc: (0 if loc.code == DEFAULT_LANGUAGE else 1, loc.code))
        return items

    def all_keys(self) -> frozenset[str]:
        """Return all canonical UI label keys defined in the default (English) catalog."""
        return frozenset(self._catalogs.get(DEFAULT_LANGUAGE, {}).keys())

    def tr(self, key: str, **kwargs: Any) -> str:
        """Resolve a centralized UI label key in the active language (falling back to English)."""
        active = self._catalogs.get(self._language, {})
        fallback = self._catalogs.get(DEFAULT_LANGUAGE, {})
        text = active.get(key)
        if text is None:
            text = fallback.get(key, key)
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text

    def set_language(self, code: str, *, persist: bool = True) -> str:
        """Switch active UI language live, update RTL layout direction, and notify subscribers."""
        normalized = code.strip().lower().split("-")[0].split("_")[0]
        if normalized not in self._catalogs:
            normalized = DEFAULT_LANGUAGE
        self._language = normalized
        self._apply_qt_layout_direction()
        if persist:
            self._save_language_preference(normalized)
        for cb in list(self._listeners):
            try:
                cb(normalized)
            except Exception:
                logger.exception("Language change listener failed")
        return normalized

    def load_saved_language(self) -> str:
        """Load persisted language preference from settings.json without re-writing disk."""
        path = _settings_path()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                saved = data.get("language")
                if isinstance(saved, str) and saved.strip():
                    return self.set_language(saved, persist=False)
            except Exception:
                logger.debug("Could not read saved language preference")
        return self.set_language(DEFAULT_LANGUAGE, persist=False)

    def subscribe(self, callback: Callable[[str], None]) -> Callable[[], None]:
        """Register a callback invoked with the new language code whenever language changes."""
        self._listeners.append(callback)

        def _unsub() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return _unsub

    def _apply_qt_layout_direction(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        direction = (
            Qt.LayoutDirection.RightToLeft
            if self.current_locale().rtl
            else Qt.LayoutDirection.LeftToRight
        )
        if isinstance(app, QApplication):
            app.setLayoutDirection(direction)

    @staticmethod
    def _save_language_preference(code: str) -> None:
        path = _settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data: dict[str, Any] = {}
            if path.is_file():
                existing = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    data = existing
            data["language"] = code
            path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception:
            logger.debug("Could not persist language preference")


_DEFAULT_MANAGER: I18nManager | None = None


def get_i18n() -> I18nManager:
    global _DEFAULT_MANAGER
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = I18nManager()
    return _DEFAULT_MANAGER


def tr(key: str, **kwargs: Any) -> str:
    """Resolve a centralized UI label key in the current language."""
    return get_i18n().tr(key, **kwargs)


def set_language(code: str, *, persist: bool = True) -> str:
    """Switch the application language live."""
    return get_i18n().set_language(code, persist=persist)


def current_language() -> str:
    """Return the active ISO-639-1 language code."""
    return get_i18n().language


def current_locale() -> LocaleInfo:
    """Return metadata and typographic quote pairs for the active language."""
    return get_i18n().current_locale()


def available_locales() -> list[LocaleInfo]:
    """Return all bundled locales."""
    return get_i18n().available_locales()


def format_shortcut(sequence: str) -> str:
    """Format a Qt key sequence string using native platform glyphs (⌘ on macOS, Ctrl elsewhere)."""
    if not sequence:
        return ""
    return QKeySequence(sequence).toString(QKeySequence.SequenceFormat.NativeText)
