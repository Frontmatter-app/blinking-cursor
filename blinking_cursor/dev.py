"""Hot-reload development runner (`blinking-cursor-dev` or `python -m blinking_cursor.dev`).

Watches all Python source files under `blinking_cursor/`, validates syntax before restarting,
and cleanly restarts the PyQt6 app whenever a file is saved.
"""

from __future__ import annotations

import py_compile
import signal
import subprocess
import sys
import time
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent


def scan_python_mtimes(root: Path = PACKAGE_ROOT) -> dict[Path, float]:
    """Return a map of all .py files under root to their modification timestamps."""
    snapshot: dict[Path, float] = {}
    if not root.exists():
        return snapshot
    for path in root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        try:
            snapshot[path] = path.stat().st_mtime
        except OSError:
            continue
    return snapshot


def find_changed_files(before: dict[Path, float], after: dict[Path, float]) -> list[Path]:
    """Return sorted list of files that were added, modified, or removed."""
    changed: set[Path] = set()
    for path, mtime in after.items():
        if before.get(path) != mtime:
            changed.add(path)
    for path in before:
        if path not in after:
            changed.add(path)
    return sorted(changed)


def check_syntax(paths: list[Path]) -> tuple[bool, str]:
    """Verify changed .py files compile cleanly before killing the running app."""
    for path in paths:
        if not path.is_file():
            continue
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            return False, str(exc)
    return True, ""


def _stop_process(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)


def _start_app(extra_args: list[str]) -> subprocess.Popen[bytes]:
    cmd = [sys.executable, "-m", "blinking_cursor", *extra_args]
    return subprocess.Popen(cmd)


def main(argv: list[str] | None = None) -> int:
    extra_args = list(sys.argv[1:] if argv is None else argv)
    print(f"[hot-reload] Watching {PACKAGE_ROOT} (Ctrl+C to stop)")

    snapshot = scan_python_mtimes()
    proc: subprocess.Popen[bytes] | None = _start_app(extra_args)
    stopping = False

    def _on_signal(_sig: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    try:
        while not stopping:
            time.sleep(0.25)
            latest = scan_python_mtimes()
            changed = find_changed_files(snapshot, latest)
            if not changed:
                # If the user closed the window manually, exit cleanly
                if proc is not None and proc.poll() is not None:
                    return proc.returncode or 0
                continue

            # Small debounce for multi-file saves
            time.sleep(0.15)
            latest = scan_python_mtimes()
            changed = find_changed_files(snapshot, latest)
            snapshot = latest

            ok, err = check_syntax(changed)
            if not ok:
                print(f"[hot-reload] Waiting for valid syntax:\n{err}", flush=True)
                continue

            names = ", ".join(p.relative_to(PACKAGE_ROOT).as_posix() for p in changed if p.exists())
            print(f"[hot-reload] Reloading ({names})...", flush=True)
            _stop_process(proc)
            proc = _start_app(extra_args)
    finally:
        _stop_process(proc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
