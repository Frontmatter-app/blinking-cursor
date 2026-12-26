"""Tests for the hot-reload development runner."""

from __future__ import annotations

from pathlib import Path

from blinking_cursor.dev import check_syntax, find_changed_files, scan_python_mtimes


def test_hot_reload_detects_edits_and_guards_syntax(tmp_path: Path) -> None:
    f1 = tmp_path / "a.py"
    f1.write_text("x = 1\n", encoding="utf-8")

    snap1 = scan_python_mtimes(tmp_path)
    assert f1 in snap1

    # Modify timestamp & check syntax passes
    f1.write_text("x = 2\n", encoding="utf-8")
    snap2 = {f1: snap1[f1] + 1.0}
    changed = find_changed_files(snap1, snap2)
    assert changed == [f1]
    ok, err = check_syntax(changed)
    assert ok is True
    assert err == ""

    # Broken syntax is caught before restarting the app
    bad = tmp_path / "broken.py"
    bad.write_text("def oops(:\n", encoding="utf-8")
    ok_bad, err_bad = check_syntax([bad])
    assert ok_bad is False
    assert err_bad != ""
