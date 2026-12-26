"""Cross-platform production application identity, macOS menu name fix, and app icon."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import sys
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication

logger = logging.getLogger(__name__)

APP_NAME = "Blinking Cursor"
APP_IDENTIFIER = "app.blinkingcursor.desktop"
APP_DOMAIN = "blinkingcursor.app"


def _set_macos_bundle_name(app_name: str) -> bool:
    """Override macOS CFBundleName & process name BEFORE QApplication initializes Cocoa.

    Ensures the bold macOS top-left menu bar displays 'Blinking Cursor' instead of 'Python'.
    """
    if sys.platform != "darwin" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    try:
        lib_path = ctypes.util.find_library("objc")
        if not lib_path:
            return False
        objc = ctypes.cdll.LoadLibrary(lib_path)
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]

        def _send(
            obj: int,
            sel: str,
            *args: Any,
            argtypes: tuple[Any, ...] = (),
            restype: Any = ctypes.c_void_p,
        ) -> Any:
            fn = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(
                ("objc_msgSend", objc)
            )
            return fn(obj, objc.sel_registerName(sel.encode("utf-8")), *args)

        ns_string_cls = objc.objc_getClass(b"NSString")
        if not ns_string_cls:
            return False

        def _nsstr(text: str) -> int:
            return int(
                _send(
                    ns_string_cls,
                    "stringWithUTF8String:",
                    text.encode("utf-8"),
                    argtypes=(ctypes.c_char_p,),
                )
            )

        ns_bundle_cls = objc.objc_getClass(b"NSBundle")
        if ns_bundle_cls:
            bundle = _send(ns_bundle_cls, "mainBundle")
            if bundle:
                info = _send(bundle, "infoDictionary")
                if info:
                    ns_name = _nsstr(app_name)
                    for key in ("CFBundleName", "CFBundleDisplayName"):
                        _send(
                            info,
                            "setObject:forKey:",
                            ns_name,
                            _nsstr(key),
                            argtypes=(ctypes.c_void_p, ctypes.c_void_p),
                            restype=None,
                        )

        ns_proc_cls = objc.objc_getClass(b"NSProcessInfo")
        if ns_proc_cls:
            proc_info = _send(ns_proc_cls, "processInfo")
            if proc_info:
                _send(
                    proc_info,
                    "setProcessName:",
                    _nsstr(app_name),
                    argtypes=(ctypes.c_void_p,),
                    restype=None,
                )
        return True
    except Exception:
        logger.debug("Could not override macOS bundle name", exc_info=True)
        return False


def prepare_platform_identity(
    app_name: str = APP_NAME,
    app_id: str = APP_IDENTIFIER,
) -> None:
    """Configure native OS process/bundle identity before QApplication starts."""
    if sys.platform == "darwin":
        _set_macos_bundle_name(app_name)
    elif sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)  # type: ignore[attr-defined]
        except Exception:
            logger.debug("Could not set Windows AppUserModelID", exc_info=True)


def build_app_icon() -> QIcon:
    """Render a crisp multi-resolution Blinking Cursor hardcover book icon."""
    icon = QIcon()
    for size in (16, 32, 64, 128, 256, 512):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        s = float(size)
        pad = s * 0.08
        r = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
        rad = s * 0.20

        # Signature Frontmatter editorial navy blue tile (#1b365d)
        bg_grad = QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
        bg_grad.setColorAt(0.0, QColor("#244575"))
        bg_grad.setColorAt(0.55, QColor("#1b365d"))
        bg_grad.setColorAt(1.0, QColor("#132744"))
        p.setPen(QPen(QColor("#325587"), max(1.0, s * 0.018)))
        p.setBrush(bg_grad)
        p.drawRoundedRect(r, rad, rad)

        # Open cream book pages inside the tile
        book_w = r.width() * 0.68
        book_h = r.height() * 0.52
        bx = r.center().x() - book_w / 2.0
        by = r.center().y() - book_h / 2.0
        book_r = QRectF(bx, by, book_w, book_h)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#fcf8ee"))
        p.drawRoundedRect(book_r, max(1.5, s * 0.03), max(1.5, s * 0.03))

        # Center spine crease
        cx = book_r.center().x()
        p.setPen(QPen(QColor("#c7baa6"), max(1.0, s * 0.018)))
        p.drawLine(QPointF(cx, book_r.top() + s * 0.02), QPointF(cx, book_r.bottom() - s * 0.02))

        # Crimson ribbon bookmark peeking at bottom of spine
        rb_w = max(2.0, s * 0.055)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#b83a2d"))
        p.drawRect(QRectF(cx - rb_w / 2.0, book_r.bottom() - s * 0.01, rb_w, s * 0.11))

        # Subtle text lines on left page
        line_pen = QPen(QColor("#b6a997"), max(1.0, s * 0.025))
        line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(line_pen)
        lx1 = book_r.left() + book_w * 0.09
        lx2 = cx - book_w * 0.08
        for frac in (0.28, 0.46, 0.64):
            ly = book_r.top() + book_h * frac
            p.drawLine(QPointF(lx1, ly), QPointF(lx2, ly))

        # Crisp blinking amber-gold cursor bar on right page
        cur_x = cx + book_w * 0.12
        cur_top = book_r.top() + book_h * 0.24
        cur_bot = book_r.top() + book_h * 0.68
        cur_pen = QPen(QColor("#c88a2b"), max(1.5, s * 0.042))
        cur_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(cur_pen)
        p.drawLine(QPointF(cur_x, cur_top), QPointF(cur_x, cur_bot))

        p.end()
        icon.addPixmap(pm)
    return icon


def configure_qt_application(app: QApplication, *, version: str) -> None:
    """Apply production metadata and icon to QApplication across macOS, Windows, and Linux."""
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setOrganizationDomain(APP_DOMAIN)
    app.setApplicationVersion(version)
    app.setDesktopFileName("blinking-cursor")
    app.setWindowIcon(build_app_icon())
