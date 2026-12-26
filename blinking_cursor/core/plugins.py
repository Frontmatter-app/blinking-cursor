"""Pluggable feature architecture: every feature registers here and can be removed safely."""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from PyQt6.QtGui import QSyntaxHighlighter, QTextCharFormat, QTextDocument

if TYPE_CHECKING:
    from blinking_cursor.core.events import EventBus
    from blinking_cursor.core.models import Book
    from blinking_cursor.core.storage import BookRepository

logger = logging.getLogger(__name__)

# Block highlight rule: (text, set_format(start, count, QTextCharFormat))
HighlightRuleFn = Callable[[str, Callable[[int, int, QTextCharFormat], None]], None]

# Editor enhancer receives (editor, book) and returns an optional cleanup callable
EditorEnhancerFn = Callable[[Any, "Book"], Callable[[], None] | None]

# Book context menu action: (label or label_provider, callback(window, book))
BookContextLabel = str | Callable[[], str]
BookContextAction = tuple[BookContextLabel, Callable[[Any, "Book"], None]]


class CompositeHighlighter(QSyntaxHighlighter):
    """QSyntaxHighlighter that delegates to dynamically registered plugin rule functions.

    If zero syntax plugins are loaded, this is a zero-cost no-op.
    """

    def __init__(self, document: QTextDocument, rules: list[HighlightRuleFn]) -> None:
        super().__init__(document)
        self._rules = rules

    def set_rules(self, rules: list[HighlightRuleFn]) -> None:
        self._rules = rules
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        for rule in self._rules:
            try:
                rule(text, self.setFormat)
            except Exception:
                logger.exception("Syntax highlight rule failed")


@runtime_checkable
class PageFlipAnimator(Protocol):
    """Optional plugin protocol for animated page turning."""

    def animate_flip(
        self,
        book_view: Any,
        direction: int,
        on_midpoint: Callable[[], None],
        on_finished: Callable[[], None],
    ) -> None: ...


@runtime_checkable
class ShelfAnimator(Protocol):
    """Optional plugin protocol for drawing a book off the shelf and returning it."""

    def animate_open(
        self,
        host: Any,
        spine_rect: Any,
        book: Book,
        on_finished: Callable[[], None],
        *,
        target_page: int = 0,
    ) -> None: ...

    def animate_close(
        self,
        host: Any,
        spine_rect: Any,
        book: Book,
        on_finished: Callable[[], None],
    ) -> None: ...


@runtime_checkable
class SessionMemoryProvider(Protocol):
    """Optional plugin protocol for restoring/saving last reading/writing position."""

    def get_last_position(self, book: Book) -> tuple[int, int]:
        """Return (page_index, cursor_position)."""
        ...

    def save_position(self, book: Book, page_index: int, cursor_pos: int) -> None: ...


@runtime_checkable
class RibbonBookmarkProvider(Protocol):
    """Optional plugin protocol for pinning a fabric ribbon marker to a page."""

    def get_pinned_page(self, book: Book) -> int | None: ...

    def pin_page(self, book: Book, page_index: int) -> None: ...

    def unpin(self, book: Book) -> None: ...

    def toggle_pin(self, book: Book, page_index: int) -> int | None: ...


@runtime_checkable
class FeaturePlugin(Protocol):
    """Protocol implemented by every modular, removable feature."""

    name: str

    def register(self, manager: PluginManager) -> None: ...

    def unregister(self, manager: PluginManager) -> None: ...


@dataclass
class PluginRegistryState:
    """Extension points populated by active plugins."""

    highlight_rules: dict[str, list[HighlightRuleFn]] = field(default_factory=dict)
    editor_enhancers: dict[str, EditorEnhancerFn] = field(default_factory=dict)
    book_context_actions: dict[str, list[BookContextAction]] = field(default_factory=dict)
    page_flip_animator: PageFlipAnimator | None = None
    shelf_animator: ShelfAnimator | None = None
    session_memory: SessionMemoryProvider | None = None
    ribbon_bookmark: RibbonBookmarkProvider | None = None
    services: dict[str, Any] = field(default_factory=dict)


DEFAULT_FEATURE_MODULES: tuple[str, ...] = (
    "blinking_cursor.features.markdown_syntax",
    "blinking_cursor.features.nw_tags",
    "blinking_cursor.features.nw_formatting",
    "blinking_cursor.features.smart_typography",
    "blinking_cursor.features.dialogue_highlight",
    "blinking_cursor.features.spellcheck",
    "blinking_cursor.features.find_replace",
    "blinking_cursor.features.page_flip",
    "blinking_cursor.features.shelf_animation",
    "blinking_cursor.features.session_memory",
    "blinking_cursor.features.ribbon_bookmark",
    "blinking_cursor.features.book_designer",
    "blinking_cursor.features.focus_mode",
    "blinking_cursor.features.quick_jump",
    "blinking_cursor.features.story_bible",
    "blinking_cursor.features.corkboard",
    "blinking_cursor.features.snapshots",
    "blinking_cursor.features.writing_stats",
    "blinking_cursor.features.story_matrix",
    "blinking_cursor.features.auto_toc",
    "blinking_cursor.features.sound_effects",
    "blinking_cursor.features.book_export",
    "blinking_cursor.features.book_import",
)


class PluginManager:
    """Loads, registers, and unregisters optional feature plugins safely."""

    def __init__(self, repository: BookRepository, events: EventBus) -> None:
        self.repository = repository
        self.events = events
        self.state = PluginRegistryState()
        self._plugins: dict[str, FeaturePlugin] = {}
        self._unsubscribers: dict[str, list[Callable[[], None]]] = {}

    @property
    def loaded_plugins(self) -> tuple[str, ...]:
        return tuple(self._plugins.keys())

    def has_plugin(self, name: str) -> bool:
        return name in self._plugins

    def register(self, plugin: FeaturePlugin) -> None:
        """Register a feature plugin instance."""
        if plugin.name in self._plugins:
            self.unregister(plugin.name)
        self._unsubscribers[plugin.name] = []
        plugin.register(self)
        self._plugins[plugin.name] = plugin

    def unregister(self, name: str) -> None:
        """Cleanly remove a feature plugin and all its hooks/extensions."""
        plugin = self._plugins.pop(name, None)
        if plugin is None:
            return
        try:
            plugin.unregister(self)
        except Exception:
            logger.exception("Error unregistering plugin '%s'", name)
        for unsub in self._unsubscribers.pop(name, ()):
            unsub()
        self.state.highlight_rules.pop(name, None)
        self.state.editor_enhancers.pop(name, None)
        self.state.book_context_actions.pop(name, None)
        self.state.services.pop(name, None)

    def subscribe_for(self, plugin_name: str, event: str, handler: Callable[..., None]) -> None:
        """Subscribe an event handler owned by a plugin (auto-cleaned on unregister)."""
        unsub = self.events.subscribe(event, handler)
        self._unsubscribers.setdefault(plugin_name, []).append(unsub)

    def add_highlight_rules(self, plugin_name: str, rules: list[HighlightRuleFn]) -> None:
        self.state.highlight_rules[plugin_name] = list(rules)

    def get_all_highlight_rules(self) -> list[HighlightRuleFn]:
        rules: list[HighlightRuleFn] = []
        for plugin_rules in self.state.highlight_rules.values():
            rules.extend(plugin_rules)
        return rules

    def add_editor_enhancer(self, plugin_name: str, enhancer: EditorEnhancerFn) -> None:
        self.state.editor_enhancers[plugin_name] = enhancer

    def add_book_context_action(
        self,
        plugin_name: str,
        label: BookContextLabel,
        callback: Callable[[Any, Book], None],
    ) -> None:
        self.state.book_context_actions.setdefault(plugin_name, []).append((label, callback))

    def get_book_context_actions(self) -> list[tuple[str, Callable[[Any, Book], None]]]:
        actions: list[tuple[str, Callable[[Any, Book], None]]] = []
        for plugin_actions in self.state.book_context_actions.values():
            for label, cb in plugin_actions:
                resolved = label() if callable(label) else label
                actions.append((resolved, cb))
        return actions

    def apply_editor_enhancers(self, editor: Any, book: Book) -> list[Callable[[], None]]:
        cleanups: list[Callable[[], None]] = []
        for enhancer in self.state.editor_enhancers.values():
            try:
                cleanup = enhancer(editor, book)
                if cleanup is not None:
                    cleanups.append(cleanup)
            except Exception:
                logger.exception("Editor enhancer failed")
        return cleanups

    def load_default_features(self, *, disabled: set[str] | None = None) -> list[str]:
        """Discover and register built-in plugins; missing modules are skipped gracefully."""
        disabled_set = disabled or set()
        loaded: list[str] = []
        for module_path in DEFAULT_FEATURE_MODULES:
            short_name = module_path.rsplit(".", 1)[-1]
            if short_name in disabled_set or module_path in disabled_set:
                continue
            try:
                mod = importlib.import_module(module_path)
                factory = getattr(mod, "create_plugin", None)
                if factory is None:
                    continue
                plugin = factory()
                if plugin.name in disabled_set:
                    continue
                self.register(plugin)
                loaded.append(plugin.name)
            except ModuleNotFoundError:
                logger.info("Optional feature module '%s' not present; skipping", module_path)
            except Exception:
                logger.exception("Failed to load optional feature '%s'", module_path)
        return loaded
