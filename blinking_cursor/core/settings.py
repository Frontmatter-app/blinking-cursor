"""Atomic file I/O and centralized persistent application settings (settings.json)."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def app_home_dir() -> Path:
    """Return the application home directory (~/.blinking-cursor or BLINKING_CURSOR_HOME)."""
    env_home = os.environ.get("BLINKING_CURSOR_HOME")
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".blinking-cursor"


def settings_path() -> Path:
    """Return the path to settings.json."""
    return app_home_dir() / "settings.json"


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    """Write text to a sibling temporary file and atomically replace the destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def load_settings() -> dict[str, Any]:
    """Load settings.json safely, returning an empty dict if missing or unreadable."""
    path = settings_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        logger.debug("Could not read settings.json", exc_info=True)
        return {}


def get_setting(key: str, default: Any = None) -> Any:
    """Read a single persisted setting key with fallback."""
    return load_settings().get(key, default)


def set_setting(key: str, value: Any) -> None:
    """Persist a single setting key atomically."""
    update_settings({key: value})


def update_settings(updates: dict[str, Any]) -> None:
    """Merge and atomically persist multiple setting keys into settings.json."""
    path = settings_path()
    try:
        data = load_settings()
        data.update(updates)
        atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    except Exception:
        logger.debug("Could not write settings.json", exc_info=True)


def configured_library_dir() -> Path:
    """Return the active books library directory (respecting BLINKING_CURSOR_HOME first)."""
    if os.environ.get("BLINKING_CURSOR_HOME"):
        return app_home_dir() / "books"
    saved = get_setting("library_dir")
    if isinstance(saved, str) and saved.strip():
        return Path(saved).expanduser()
    return app_home_dir() / "books"
