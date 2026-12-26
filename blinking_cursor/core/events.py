"""Lightweight synchronous event bus for decoupled core <-> plugin communication."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

EventHandler = Callable[..., None]


class EventBus:
    """Pub/sub event bus that isolates handler failures so plugins never crash the app."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event: str, handler: EventHandler) -> Callable[[], None]:
        """Subscribe a handler to an event name. Returns an unsubscribe callable."""
        if handler not in self._handlers[event]:
            self._handlers[event].append(handler)

        def _unsubscribe() -> None:
            self.unsubscribe(event, handler)

        return _unsubscribe

    def unsubscribe(self, event: str, handler: EventHandler) -> None:
        """Remove a previously registered handler."""
        handlers = self._handlers.get(event)
        if handlers and handler in handlers:
            handlers.remove(handler)

    def emit(self, event: str, **payload: Any) -> None:
        """Emit an event to all subscribers. Exceptions are logged and swallowed."""
        for handler in list(self._handlers.get(event, ())):
            try:
                handler(**payload)
            except Exception:
                logger.exception("Plugin event handler failed for '%s'", event)

    def clear(self) -> None:
        """Remove all subscribers."""
        self._handlers.clear()
