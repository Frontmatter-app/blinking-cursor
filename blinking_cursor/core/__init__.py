"""Core kernel for Blinking Cursor — zero feature-plugin dependencies."""

from __future__ import annotations

from blinking_cursor.core.events import EventBus
from blinking_cursor.core.models import Book, BookLook, Page, look_of
from blinking_cursor.core.plugins import FeaturePlugin, PluginManager
from blinking_cursor.core.storage import BookRepository

__all__ = [
    "Book",
    "BookLook",
    "BookRepository",
    "EventBus",
    "FeaturePlugin",
    "Page",
    "PluginManager",
    "look_of",
]
