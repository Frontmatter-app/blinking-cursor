"""Pluggable book foley sounds, optional keystroke foley, and ambient writing soundscapes."""

from __future__ import annotations

import contextlib
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QEvent, QObject, QTimer, QUrl
from PyQt6.QtGui import QKeyEvent

from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import get_setting, set_setting
from blinking_cursor.features.sound_effects.synth import (
    ensure_extra_sound_file,
    ensure_sound_files,
)

logger = logging.getLogger(__name__)

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

SOUND_CATEGORIES: tuple[str, ...] = (
    "book_drag",
    "book_hit",
    "book_drop",
    "book_open",
    "book_close",
    "page_flip",
)

AMBIENT_MODES: tuple[str, ...] = ("off", "rain", "fireplace", "library")


def _default_sound_cache_dir() -> Path:
    env_home = os.environ.get("BLINKING_CURSOR_HOME")
    base = Path(env_home).expanduser() if env_home else (Path.home() / ".blinking-cursor")
    return base / "sounds"


def discover_sound_variants(
    assets_dir: Path = ASSETS_DIR,
    fallback_dir: Path | None = None,
) -> dict[str, list[Path]]:
    """Return {sound_name: [wav_variant_paths]} preferring bundled CC0 recordings."""
    result: dict[str, list[Path]] = {}
    if assets_dir.is_dir():
        for name in SOUND_CATEGORIES:
            variants = sorted(assets_dir.glob(f"{name}_*.wav"))
            if not variants and (assets_dir / f"{name}.wav").is_file():
                variants = [assets_dir / f"{name}.wav"]
            if variants:
                result[name] = variants

    missing = [name for name in SOUND_CATEGORIES if name not in result]
    if missing:
        synth_paths = ensure_sound_files(fallback_dir or _default_sound_cache_dir())
        for name in missing:
            key = "book_drop" if name == "book_close" else name
            if key in synth_paths:
                result[name] = [synth_paths[key]]

    return result


class _KeystrokeFilter(QObject):
    def __init__(self, editor: Any, plugin: SoundEffectsPlugin) -> None:
        super().__init__(editor)
        self._editor = editor
        self._plugin = plugin
        editor.installEventFilter(self)

    def detach(self) -> None:
        with contextlib.suppress(RuntimeError):
            self._editor.removeEventFilter(self)

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if (
            self._plugin.keystroke_enabled
            and not self._plugin.muted
            and obj is self._editor
            and event is not None
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.text()
        ):
            self._plugin.play("keystroke", cooldown_s=0.025)
        return super().eventFilter(obj, event)


class SoundEffectsPlugin:
    """Plays physical book foley, optional keystroke taps, and ambient writing soundscapes."""

    name = "sound_effects"

    def __init__(
        self,
        *,
        assets_dir: Path | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self._assets_dir = assets_dir or ASSETS_DIR
        self._cache_dir = cache_dir
        self._manager: PluginManager | None = None
        self._effects: dict[str, list[Any]] = {}
        self._round_robin: dict[str, int] = {}
        self._last_played: dict[str, float] = {}
        self.muted: bool = False
        self.keystroke_enabled: bool = False
        self.ambient_mode: str = "off"
        self._ambient_effect: Any | None = None
        self.played_log: list[str] = []

    def _effective_cache_dir(self) -> Path:
        return self._cache_dir or _default_sound_cache_dir()

    def load_saved_preferences(self) -> None:
        saved_muted = get_setting("sound_muted")
        if isinstance(saved_muted, bool):
            self.muted = saved_muted
        saved_key = get_setting("keystroke_sound")
        if isinstance(saved_key, bool):
            self.keystroke_enabled = saved_key
        saved_amb = get_setting("ambient_sound")
        if isinstance(saved_amb, str) and saved_amb in AMBIENT_MODES:
            self.set_ambient_mode(saved_amb, persist=False)

    def set_muted(self, muted: bool, *, persist: bool = True) -> bool:
        self.muted = bool(muted)
        if persist:
            set_setting("sound_muted", self.muted)
        if self.muted:
            self._stop_ambient_audio()
        elif self.ambient_mode != "off":
            self._start_ambient_audio(self.ambient_mode)
        return self.muted

    def set_keystroke_enabled(self, enabled: bool, *, persist: bool = True) -> bool:
        self.keystroke_enabled = bool(enabled)
        if persist:
            set_setting("keystroke_sound", self.keystroke_enabled)
        if self.keystroke_enabled:
            self._ensure_extra_effect("keystroke", volume=0.22)
        return self.keystroke_enabled

    def set_ambient_mode(self, mode: str, *, persist: bool = True) -> str:
        norm = mode if mode in AMBIENT_MODES else "off"
        self.ambient_mode = norm
        if persist:
            set_setting("ambient_sound", norm)
        self._stop_ambient_audio()
        if norm != "off" and not self.muted:
            self._start_ambient_audio(norm)
        return norm

    def _stop_ambient_audio(self) -> None:
        if self._ambient_effect is not None:
            with contextlib.suppress(Exception):
                self._ambient_effect.stop()
            self._ambient_effect = None

    def _start_ambient_audio(self, mode: str) -> None:
        wav_path = ensure_extra_sound_file(self._effective_cache_dir(), f"ambient_{mode}")
        if wav_path is None or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        try:
            from PyQt6.QtMultimedia import QSoundEffect

            eff = QSoundEffect()
            eff.setSource(QUrl.fromLocalFile(str(wav_path)))
            eff.setLoopCount(QSoundEffect.Loop.Infinite.value)
            eff.setVolume(0.26)
            eff.play()
            self._ambient_effect = eff
        except Exception:
            logger.debug("Ambient sound unavailable", exc_info=True)

    def _ensure_extra_effect(self, name: str, *, volume: float = 0.4) -> None:
        if name in self._effects:
            return
        wav_path = ensure_extra_sound_file(self._effective_cache_dir(), name)
        if wav_path is None or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        try:
            from PyQt6.QtMultimedia import QSoundEffect

            pool = []
            for _ in range(2):
                eff = QSoundEffect()
                eff.setSource(QUrl.fromLocalFile(str(wav_path)))
                eff.setVolume(volume)
                pool.append(eff)
            self._effects[name] = pool
            self._round_robin[name] = 0
        except Exception:
            logger.debug("Could not initialize extra sound '%s'", name)

    def _init_effects(self) -> None:
        variant_map = discover_sound_variants(self._assets_dir, self._cache_dir)

        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return

        try:
            from PyQt6.QtMultimedia import QSoundEffect
        except Exception:
            logger.info("QtMultimedia unavailable; sound effects running silently")
            return

        volumes = {
            "book_drag": 0.48,
            "book_hit": 0.34,
            "book_drop": 0.62,
            "book_open": 0.60,
            "book_close": 0.60,
            "page_flip": 0.56,
        }
        for name, wav_paths in variant_map.items():
            pool: list[Any] = []
            paths_to_load = wav_paths if len(wav_paths) >= 2 else [*wav_paths, *wav_paths]
            for wav_path in paths_to_load:
                eff = QSoundEffect()
                eff.setSource(QUrl.fromLocalFile(str(wav_path)))
                eff.setVolume(volumes.get(name, 0.55))
                pool.append(eff)
            self._effects[name] = pool
            self._round_robin[name] = 0

    def play(self, sound_name: str, *, cooldown_s: float = 0.0) -> bool:
        """Play the next natural variation of a named foley sound with optional cooldown."""
        if self.muted:
            return False
        now = time.monotonic()
        if cooldown_s > 0.0:
            prev = self._last_played.get(sound_name, 0.0)
            if (now - prev) < cooldown_s:
                return False
        self._last_played[sound_name] = now
        self.played_log.append(sound_name)

        if sound_name in ("keystroke", "sprint_chime") and sound_name not in self._effects:
            vol = 0.22 if sound_name == "keystroke" else 0.45
            self._ensure_extra_effect(sound_name, volume=vol)

        pool = self._effects.get(sound_name)
        if pool:
            idx = self._round_robin.get(sound_name, 0) % len(pool)
            self._round_robin[sound_name] = idx + 1
            eff = pool[idx]
            try:
                eff.play()
            except Exception:
                logger.debug("Failed playing sound '%s'", sound_name)
        return True

    def _attach_editor(self, editor: Any, _book: Book) -> Callable[[], None]:
        flt = _KeystrokeFilter(editor, self)
        return flt.detach

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        self._init_effects()
        manager.state.services[self.name] = self
        manager.add_editor_enhancer(self.name, self._attach_editor)

        manager.subscribe_for(self.name, "shelf.drag_started", self._on_drag_started)
        manager.subscribe_for(self.name, "shelf.book_hit", self._on_book_hit)
        manager.subscribe_for(self.name, "shelf.book_dropped", self._on_book_dropped)
        manager.subscribe_for(self.name, "shelf.switched", self._on_shelf_switched)
        manager.subscribe_for(self.name, "book.opening", self._on_book_opening)
        manager.subscribe_for(self.name, "book.closed", self._on_book_closed)
        manager.subscribe_for(self.name, "page.flipped", self._on_page_flipped)
        manager.subscribe_for(self.name, "sprint.finished", self._on_sprint_finished)

    def unregister(self, manager: PluginManager) -> None:
        self._stop_ambient_audio()
        self._effects.clear()
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None

    def _on_drag_started(self, **_: Any) -> None:
        self.play("book_drag", cooldown_s=0.08)

    def _on_book_hit(self, **_: Any) -> None:
        self.play("book_hit", cooldown_s=0.085)

    def _on_book_dropped(self, **_: Any) -> None:
        self.play("book_drop", cooldown_s=0.06)

    def _on_shelf_switched(self, **_: Any) -> None:
        self.play("book_hit", cooldown_s=0.05)

    def _on_book_opening(self, target_page: int = 0, **_: Any) -> None:
        self.play("book_open", cooldown_s=0.1)
        riffles = min(4, max(0, target_page // 2))
        if riffles > 0 and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            for i in range(riffles):
                QTimer.singleShot(1180 + i * 115, lambda: self.play("page_flip"))

    def _on_book_closed(self, **_: Any) -> None:
        self.play("book_close", cooldown_s=0.1)

    def _on_page_flipped(self, **_: Any) -> None:
        self.play("page_flip", cooldown_s=0.05)

    def _on_sprint_finished(self, **_: Any) -> None:
        self.play("sprint_chime", cooldown_s=0.5)


def create_plugin() -> SoundEffectsPlugin:
    return SoundEffectsPlugin()
