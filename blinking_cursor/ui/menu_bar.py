"""Cross-platform application menu bar for Blinking Cursor."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PyQt6.QtGui import QAction, QActionGroup, QKeySequence
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QMenu,
    QMenuBar,
    QMessageBox,
    QTextBrowser,
    QVBoxLayout,
)

from blinking_cursor.core.i18n import (
    available_locales,
    current_language,
    format_shortcut,
    set_language,
    tr,
)
from blinking_cursor.core.models import BOOK_SIZES, BookSizeKey, size_label
from blinking_cursor.features.nw_formatting import (
    GROUP_LABEL_KEYS,
    NW_FORMAT_ACTIONS,
    format_action_label,
    insert_text,
)
from blinking_cursor.features.nw_tags.parser import NW_KEYWORDS
from blinking_cursor.features.sound_effects import AMBIENT_MODES
from blinking_cursor.features.story_bible.tabs import TAB_SPECS
from blinking_cursor.ui.theme import (
    current_palette,
    current_theme,
    is_dark_theme,
    sans_font,
    set_theme,
    toggle_theme,
)

if TYPE_CHECKING:
    from blinking_cursor.ui.main_window import MainWindow


def _hint(label: str, shortcut: str) -> str:
    """Append native shortcut hint for menu items already bound via editor QShortcuts."""
    native = format_shortcut(shortcut)
    return f"{label}\t{native}" if native else label


class ShortcutsDialog(QDialog):
    """Clean, cross-platform keyboard shortcuts reference dialog."""

    def __init__(self, parent: MainWindow) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("help.shortcuts_title"))
        self.setModal(True)
        self.resize(480, 560)
        pal = current_palette()
        self.setStyleSheet(
            f"QDialog {{ background: {pal.studio_bg}; color: {pal.ink}; }}"
            f"QTextBrowser {{ background: {pal.paper_bg}; color: {pal.ink};"
            f" border: 1px solid {pal.border_subtle}; border-radius: 6px; padding: 10px; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(12)

        rows = [
            (tr("menu.book.new"), format_shortcut("Ctrl+N")),
            (tr("menu.book.close"), format_shortcut("Ctrl+W")),
            (tr("menu.book.snapshot"), format_shortcut("Ctrl+Shift+S")),
            (tr("menu.book.export"), format_shortcut("Ctrl+E")),
            (tr("menu.page.split"), format_shortcut("Ctrl+Shift+Return")),
            (tr("menu.page.insert_after"), format_shortcut("Ctrl+Shift+N")),
            (tr("menu.page.prev_spread"), format_shortcut("PgUp")),
            (tr("menu.page.next_spread"), format_shortcut("PgDown")),
            (tr("menu.page.toggle_ribbon"), format_shortcut("Ctrl+Shift+R")),
            (tr("menu.search.find"), format_shortcut("Ctrl+F")),
            (tr("menu.search.replace"), format_shortcut("Ctrl+H")),
            (tr("menu.search.quick_jump"), format_shortcut("Ctrl+G")),
            (tr("menu.view.corkboard"), format_shortcut("F5")),
            (tr("menu.tools.stats"), format_shortcut("F6")),
            (tr("menu.view.spellcheck"), format_shortcut("F7")),
            (tr("menu.view.focus_mode"), format_shortcut("F8")),
            (tr("menu.view.dark_mode"), format_shortcut("F9")),
            (tr("menu.view.dialogue_highlight"), format_shortcut("Ctrl+Shift+D")),
            (tr("menu.view.story_bible"), format_shortcut("Ctrl+Shift+B")),
            (tr("menu.tools.story_matrix"), format_shortcut("Ctrl+Shift+M")),
            (tr("format.md_bold"), format_shortcut("Ctrl+B")),
            (tr("format.md_italic"), format_shortcut("Ctrl+I")),
            (tr("format.md_strike"), format_shortcut("Ctrl+D")),
            (tr("format.md_mark"), format_shortcut("Ctrl+M")),
            (tr("format.h1"), format_shortcut("Ctrl+1")),
            (tr("format.h2"), format_shortcut("Ctrl+2")),
            (tr("format.h3"), format_shortcut("Ctrl+3")),
            (tr("format.align_c"), format_shortcut("Ctrl+6")),
            (tr("format.comment"), format_shortcut("Ctrl+/")),
            (tr("format.ignore"), format_shortcut("Ctrl+Shift+I")),
        ]
        html_rows = "".join(
            f"<tr><td style='padding:4px 8px;'>{label}</td>"
            f"<td style='padding:4px 8px; text-align:right; color:{pal.ink_muted};'>"
            f"<code>{sc}</code></td></tr>"
            for label, sc in rows
        )
        browser = QTextBrowser(self)
        browser.setFont(sans_font(12))
        browser.setHtml(f"<table width='100%' cellspacing='0'>{html_rows}</table>")
        layout.addWidget(browser, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class MainMenuBar(QMenuBar):
    """Cross-platform application menu bar tailored to bookshelf & manuscript writing.

    Menus: Book · Page · Edit · View · Insert · Format · Search · Tools · Help
    """

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window

        self._book_only_actions: list[QAction] = []
        self._editor_only_actions: list[QAction] = []
        self._size_actions: dict[BookSizeKey, QAction] = {}
        self._lang_actions: dict[str, QAction] = {}
        self._theme_actions: dict[str, QAction] = {}
        self._ambient_actions: dict[str, QAction] = {}

        # Dynamic menu actions
        self.dark_mode_action: QAction | None = None
        self.light_theme_action: QAction | None = None
        self.dark_theme_action: QAction | None = None
        self.focus_action: QAction | None = None
        self.typewriter_action: QAction | None = None
        self.dialogue_action: QAction | None = None
        self.spellcheck_action: QAction | None = None
        self.typography_action: QAction | None = None
        self.sound_action: QAction | None = None
        self.keystroke_action: QAction | None = None
        self.fullscreen_action: QAction | None = None
        self.jump_ribbon_action: QAction | None = None
        self.design_action: QAction | None = None
        self.export_action: QAction | None = None
        self.import_action: QAction | None = None
        self.snapshot_action: QAction | None = None
        self.snapshots_history_action: QAction | None = None
        self.corkboard_action: QAction | None = None
        self.pin_ref_action: QAction | None = None
        self.stats_action: QAction | None = None
        self.sprint_action: QAction | None = None
        self.matrix_action: QAction | None = None
        self.bible_action: QAction | None = None

        self._build_menus()
        self.sync_state()

    def _build_menus(self) -> None:
        self.clear()
        self._book_only_actions.clear()
        self._editor_only_actions.clear()
        self._size_actions.clear()
        self._lang_actions.clear()
        self._theme_actions.clear()
        self._ambient_actions.clear()

        self.book_menu = self._build_book_menu()
        self.page_menu = self._build_page_menu()
        self.edit_menu = self._build_edit_menu()
        self.view_menu = self._build_view_menu()
        self.insert_menu = self._build_insert_menu()
        self.format_menu = self._build_format_menu()
        self.search_menu = self._build_search_menu()
        self.tools_menu = self._build_tools_menu()
        self.help_menu = self._build_help_menu()

        for menu in (
            self.book_menu,
            self.page_menu,
            self.edit_menu,
            self.view_menu,
            self.insert_menu,
            self.format_menu,
            self.search_menu,
            self.tools_menu,
            self.help_menu,
        ):
            menu.aboutToShow.connect(self.sync_state)

    def retranslate_ui(self) -> None:
        """Rebuild menu titles and actions in the newly selected language."""
        self._build_menus()
        self.sync_state()

    # ------------------------------------------------------------------
    # Menu builders
    # ------------------------------------------------------------------

    def _build_book_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.book"))
        assert menu is not None

        new_act = menu.addAction(tr("menu.book.new"))
        new_act.setShortcut(QKeySequence.StandardKey.New)
        new_act.triggered.connect(self._on_new_book)

        self.import_action = menu.addAction(tr("menu.book.import"))
        self.import_action.triggered.connect(self._on_import_book)

        close_act = menu.addAction(tr("menu.book.close"))
        close_act.setShortcut(QKeySequence.StandardKey.Close)
        close_act.triggered.connect(self._window.close_book)
        self._book_only_actions.append(close_act)

        menu.addSeparator()

        rename_act = menu.addAction(tr("menu.book.rename"))
        rename_act.triggered.connect(self._on_rename_open_book)
        self._book_only_actions.append(rename_act)

        dup_act = menu.addAction(tr("menu.book.duplicate"))
        dup_act.triggered.connect(self._on_duplicate_open_book)
        self._book_only_actions.append(dup_act)

        size_menu = menu.addMenu(tr("menu.book.size"))
        assert size_menu is not None
        size_group = QActionGroup(size_menu)
        size_group.setExclusive(True)
        for key, spec in BOOK_SIZES.items():
            s_act = size_menu.addAction(f"{size_label(key)} ({spec.trim})")
            s_act.setCheckable(True)
            size_group.addAction(s_act)
            s_act.triggered.connect(lambda _c=False, k=key: self._on_resize_open_book(k))
            self._size_actions[key] = s_act
            self._book_only_actions.append(s_act)

        self.design_action = menu.addAction(tr("menu.book.design"))
        self.design_action.triggered.connect(self._on_design_open_book)
        self._book_only_actions.append(self.design_action)

        menu.addSeparator()

        self.snapshot_action = menu.addAction(_hint(tr("menu.book.snapshot"), "Ctrl+Shift+S"))
        self.snapshot_action.triggered.connect(self._on_quick_snapshot)
        self._book_only_actions.append(self.snapshot_action)

        self.snapshots_history_action = menu.addAction(tr("menu.book.snapshots_history"))
        self.snapshots_history_action.triggered.connect(self._on_open_snapshots)
        self._book_only_actions.append(self.snapshots_history_action)

        menu.addSeparator()

        self.export_action = menu.addAction(_hint(tr("menu.book.export"), "Ctrl+E"))
        self.export_action.triggered.connect(self._on_export_open_book)
        self._book_only_actions.append(self.export_action)

        lib_act = menu.addAction(tr("menu.book.library_folder"))
        lib_act.triggered.connect(self._window.choose_library_dir_dialog)

        menu.addSeparator()

        quit_act = menu.addAction(tr("menu.book.quit"))
        quit_act.setShortcut(QKeySequence.StandardKey.Quit)
        quit_act.setMenuRole(QAction.MenuRole.QuitRole)
        quit_act.triggered.connect(self._window.close)
        return menu

    def _build_page_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.page"))
        assert menu is not None

        split_act = menu.addAction(_hint(tr("menu.page.split"), "Ctrl+Shift+Return"))
        split_act.triggered.connect(lambda: self._window.book_view.split_page_at_cursor())
        self._book_only_actions.append(split_act)

        flow_act = menu.addAction(tr("menu.page.flow_overflow"))
        flow_act.triggered.connect(lambda: self._window.book_view.flow_overflow_to_next_page())
        self._book_only_actions.append(flow_act)

        menu.addSeparator()

        ins_after = menu.addAction(_hint(tr("menu.page.insert_after"), "Ctrl+Shift+N"))
        ins_after.triggered.connect(lambda: self._window.book_view.insert_page_after())
        self._book_only_actions.append(ins_after)

        ins_before = menu.addAction(tr("menu.page.insert_before"))
        ins_before.triggered.connect(lambda: self._window.book_view.insert_page_before())
        self._book_only_actions.append(ins_before)

        del_page = menu.addAction(tr("menu.page.delete"))
        del_page.triggered.connect(lambda: self._window.book_view.delete_page(confirm=True))
        self._book_only_actions.append(del_page)

        menu.addSeparator()

        prev_act = menu.addAction(_hint(tr("menu.page.prev_spread"), "PgUp"))
        prev_act.triggered.connect(self._window.book_view.prev_spread)
        self._book_only_actions.append(prev_act)

        next_act = menu.addAction(_hint(tr("menu.page.next_spread"), "PgDown"))
        next_act.triggered.connect(self._window.book_view.next_spread)
        self._book_only_actions.append(next_act)

        title_pg_act = menu.addAction(tr("menu.page.go_title"))
        title_pg_act.triggered.connect(self._on_go_title_page)
        self._book_only_actions.append(title_pg_act)

        body_pg_act = menu.addAction(tr("menu.page.go_first_chapter"))
        body_pg_act.triggered.connect(self._on_go_first_chapter)
        self._book_only_actions.append(body_pg_act)

        menu.addSeparator()

        toggle_ribbon = menu.addAction(tr("menu.page.toggle_ribbon"))
        toggle_ribbon.setShortcut(QKeySequence("Ctrl+Shift+R"))
        toggle_ribbon.triggered.connect(self._on_toggle_ribbon)
        self._book_only_actions.append(toggle_ribbon)

        self.jump_ribbon_action = menu.addAction(tr("menu.page.jump_ribbon"))
        self.jump_ribbon_action.triggered.connect(self._window.book_view.jump_to_ribbon_bookmark)
        self._book_only_actions.append(self.jump_ribbon_action)
        return menu

    def _build_edit_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.edit"))
        assert menu is not None

        for label_key, sc, method_name in (
            ("menu.edit.undo", "Ctrl+Z", "undo"),
            ("menu.edit.redo", "Ctrl+Shift+Z", "redo"),
        ):
            act = menu.addAction(_hint(tr(label_key), sc))
            act.triggered.connect(lambda _c=False, m=method_name: self._run_editor_method(m))
            self._editor_only_actions.append(act)

        menu.addSeparator()

        for label_key, sc, method_name in (
            ("menu.edit.cut", "Ctrl+X", "cut"),
            ("menu.edit.copy", "Ctrl+C", "copy"),
            ("menu.edit.paste", "Ctrl+V", "paste"),
            ("menu.edit.select_all", "Ctrl+A", "selectAll"),
        ):
            act = menu.addAction(_hint(tr(label_key), sc))
            act.triggered.connect(lambda _c=False, m=method_name: self._run_editor_method(m))
            self._editor_only_actions.append(act)

        return menu

    def _build_view_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.view"))
        assert menu is not None

        theme_menu = menu.addMenu(tr("menu.view.theme"))
        assert theme_menu is not None
        theme_group = QActionGroup(theme_menu)
        theme_group.setExclusive(True)

        self.light_theme_action = theme_menu.addAction(tr("menu.view.theme_light"))
        self.light_theme_action.setCheckable(True)
        theme_group.addAction(self.light_theme_action)
        self.light_theme_action.triggered.connect(lambda: set_theme("light", persist=True))
        self._theme_actions["light"] = self.light_theme_action

        self.dark_theme_action = theme_menu.addAction(tr("menu.view.theme_dark"))
        self.dark_theme_action.setCheckable(True)
        theme_group.addAction(self.dark_theme_action)
        self.dark_theme_action.triggered.connect(lambda: set_theme("dark", persist=True))
        self._theme_actions["dark"] = self.dark_theme_action

        self.dark_mode_action = menu.addAction(tr("menu.view.dark_mode"))
        self.dark_mode_action.setCheckable(True)
        self.dark_mode_action.setShortcut(QKeySequence("F9"))
        self.dark_mode_action.triggered.connect(self._on_toggle_dark_mode)

        menu.addSeparator()

        self.focus_action = menu.addAction(_hint(tr("menu.view.focus_mode"), "F8"))
        self.focus_action.setCheckable(True)
        self.focus_action.triggered.connect(self._on_toggle_focus)
        self._book_only_actions.append(self.focus_action)

        self.typewriter_action = menu.addAction(tr("menu.view.typewriter"))
        self.typewriter_action.setCheckable(True)
        self.typewriter_action.triggered.connect(self._on_toggle_typewriter)
        self._book_only_actions.append(self.typewriter_action)

        self.dialogue_action = menu.addAction(
            _hint(tr("menu.view.dialogue_highlight"), "Ctrl+Shift+D")
        )
        self.dialogue_action.setCheckable(True)
        self.dialogue_action.triggered.connect(self._on_toggle_dialogue)

        self.spellcheck_action = menu.addAction(_hint(tr("menu.view.spellcheck"), "F7"))
        self.spellcheck_action.setCheckable(True)
        self.spellcheck_action.triggered.connect(self._on_toggle_spellcheck)

        self.typography_action = menu.addAction(tr("menu.view.smart_typography"))
        self.typography_action.setCheckable(True)
        self.typography_action.triggered.connect(self._on_toggle_typography)

        self.sound_action = menu.addAction(tr("menu.view.sound_effects"))
        self.sound_action.setCheckable(True)
        self.sound_action.triggered.connect(self._on_toggle_sound)

        self.keystroke_action = menu.addAction(tr("menu.view.keystroke_sound"))
        self.keystroke_action.setCheckable(True)
        self.keystroke_action.triggered.connect(self._on_toggle_keystroke)

        ambient_menu = menu.addMenu(tr("menu.view.ambient"))
        assert ambient_menu is not None
        amb_group = QActionGroup(ambient_menu)
        amb_group.setExclusive(True)
        for mode in AMBIENT_MODES:
            a_act = ambient_menu.addAction(tr(f"ambient.{mode}"))
            a_act.setCheckable(True)
            amb_group.addAction(a_act)
            a_act.triggered.connect(lambda _c=False, m=mode: self._on_set_ambient(m))
            self._ambient_actions[mode] = a_act

        menu.addSeparator()

        self.bible_action = menu.addAction(_hint(tr("menu.view.story_bible"), "Ctrl+Shift+B"))
        self.bible_action.triggered.connect(self._on_toggle_bible)
        self._book_only_actions.append(self.bible_action)

        self.pin_ref_action = menu.addAction(tr("menu.view.pin_reference"))
        self.pin_ref_action.setCheckable(True)
        self.pin_ref_action.triggered.connect(self._on_toggle_pin_reference)
        self._book_only_actions.append(self.pin_ref_action)

        sections_menu = menu.addMenu(tr("menu.view.story_bible_sections"))
        assert sections_menu is not None
        for sec_key, label_key, _color in TAB_SPECS:
            sec_act = sections_menu.addAction(tr(label_key))
            sec_act.triggered.connect(lambda _c=False, k=sec_key: self._on_open_bible_section(k))
            self._book_only_actions.append(sec_act)

        self.corkboard_action = menu.addAction(_hint(tr("menu.view.corkboard"), "F5"))
        self.corkboard_action.triggered.connect(self._on_open_corkboard)
        self._book_only_actions.append(self.corkboard_action)

        menu.addSeparator()

        self.fullscreen_action = menu.addAction(tr("menu.view.fullscreen"))
        self.fullscreen_action.setCheckable(True)
        self.fullscreen_action.setShortcut(QKeySequence.StandardKey.FullScreen)
        self.fullscreen_action.triggered.connect(self._on_toggle_fullscreen)
        return menu

    def _build_insert_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.insert"))
        assert menu is not None

        for aid, group, fallback, shortcut, handler in NW_FORMAT_ACTIONS:
            if group != "Insert" or aid in ("repl_dbl", "repl_sng"):
                continue
            act = menu.addAction(_hint(format_action_label(aid, fallback), shortcut))
            act.triggered.connect(lambda _c=False, fn=handler: self._run_format_handler(fn))
            self._editor_only_actions.append(act)

        menu.addSeparator()

        tags_menu = menu.addMenu(tr("menu.insert.tags"))
        assert tags_menu is not None
        for kw in NW_KEYWORDS:
            kw_act = tags_menu.addAction(f"{kw}:")
            kw_act.triggered.connect(
                lambda _c=False, k=kw: self._run_format_handler(
                    lambda e, prefix=f"{k}: ": insert_text(e, prefix)
                )
            )
            self._editor_only_actions.append(kw_act)

        syn_act = menu.addAction(tr("menu.insert.synopsis"))
        syn_act.triggered.connect(
            lambda: self._run_format_handler(lambda e: insert_text(e, "%Synopsis: "))
        )
        self._editor_only_actions.append(syn_act)

        menu.addSeparator()

        for aid, group, fallback, shortcut, handler in NW_FORMAT_ACTIONS:
            if group == "Insert" and aid in ("repl_dbl", "repl_sng"):
                act = menu.addAction(_hint(format_action_label(aid, fallback), shortcut))
                act.triggered.connect(lambda _c=False, fn=handler: self._run_format_handler(fn))
                self._editor_only_actions.append(act)

        return menu

    def _build_format_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.format"))
        assert menu is not None
        submenus: dict[str, QMenu] = {}

        for aid, group, fallback, shortcut, handler in NW_FORMAT_ACTIONS:
            if group == "Insert":
                continue
            label = format_action_label(aid, fallback)
            if group == "Inline":
                target = menu
            else:
                if group not in submenus:
                    if not submenus:
                        menu.addSeparator()
                    sub = menu.addMenu(tr(GROUP_LABEL_KEYS.get(group, group)))
                    assert sub is not None
                    submenus[group] = sub
                target = submenus[group]
            act = target.addAction(_hint(label, shortcut))
            act.triggered.connect(lambda _c=False, fn=handler: self._run_format_handler(fn))
            self._editor_only_actions.append(act)

        return menu

    def _build_search_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.search"))
        assert menu is not None

        find_act = menu.addAction(_hint(tr("menu.search.find"), "Ctrl+F"))
        find_act.triggered.connect(lambda: self._on_open_find(replace=False))
        self._book_only_actions.append(find_act)

        repl_act = menu.addAction(_hint(tr("menu.search.replace"), "Ctrl+H"))
        repl_act.triggered.connect(lambda: self._on_open_find(replace=True))
        self._book_only_actions.append(repl_act)

        shelf_find = menu.addAction(tr("menu.search.find_shelf"))
        shelf_find.triggered.connect(self._on_find_on_shelf)

        menu.addSeparator()

        jump_act = menu.addAction(_hint(tr("menu.search.quick_jump"), "Ctrl+G"))
        jump_act.triggered.connect(self._on_open_quick_jump)
        self._book_only_actions.append(jump_act)
        return menu

    def _build_tools_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.tools"))
        assert menu is not None

        self.stats_action = menu.addAction(_hint(tr("menu.tools.stats"), "F6"))
        self.stats_action.triggered.connect(self._on_open_stats)
        self._book_only_actions.append(self.stats_action)

        self.sprint_action = menu.addAction(tr("menu.tools.sprint"))
        self.sprint_action.triggered.connect(self._on_open_sprint)
        self._book_only_actions.append(self.sprint_action)

        self.matrix_action = menu.addAction(_hint(tr("menu.tools.story_matrix"), "Ctrl+Shift+M"))
        self.matrix_action.triggered.connect(self._on_open_matrix)
        self._book_only_actions.append(self.matrix_action)

        menu.addSeparator()

        lang_menu = menu.addMenu(tr("menu.tools.language"))
        assert lang_menu is not None
        lang_group = QActionGroup(lang_menu)
        lang_group.setExclusive(True)
        active_code = current_language()
        for loc in available_locales():
            l_act = lang_menu.addAction(loc.native_name)
            l_act.setCheckable(True)
            l_act.setChecked(loc.code == active_code)
            lang_group.addAction(l_act)
            l_act.triggered.connect(lambda _c=False, code=loc.code: set_language(code))
            self._lang_actions[loc.code] = l_act

        return menu

    def _build_help_menu(self) -> QMenu:
        menu = self.addMenu(tr("menu.help"))
        assert menu is not None

        sc_act = menu.addAction(tr("menu.help.shortcuts"))
        sc_act.triggered.connect(self._on_show_shortcuts)

        about_act = menu.addAction(tr("menu.help.about"))
        about_act.setMenuRole(QAction.MenuRole.AboutRole)
        about_act.triggered.connect(self._on_show_about)
        return menu

    # ------------------------------------------------------------------
    # State synchronization
    # ------------------------------------------------------------------

    def sync_state(self) -> None:
        """Enable/disable actions and sync checkmarks with current book & plugin states."""
        book = self._window.book_view.book
        has_book = book is not None
        services = self._window.plugins.state.services

        for act in self._book_only_actions:
            act.setEnabled(has_book)
        for act in self._editor_only_actions:
            act.setEnabled(has_book)

        if has_book and book is not None:
            for key, act in self._size_actions.items():
                act.setChecked(book.size == key)

        if self.import_action is not None:
            self.import_action.setEnabled("book_import" in services)
        if self.design_action is not None:
            self.design_action.setEnabled(has_book and "book_designer" in services)
        if self.export_action is not None:
            self.export_action.setEnabled(has_book and "book_export" in services)
        if self.snapshot_action is not None:
            self.snapshot_action.setEnabled(has_book and "snapshots" in services)
        if self.snapshots_history_action is not None:
            self.snapshots_history_action.setEnabled(has_book and "snapshots" in services)
        if self.corkboard_action is not None:
            self.corkboard_action.setEnabled(has_book and "corkboard" in services)
        if self.stats_action is not None:
            self.stats_action.setEnabled(has_book and "writing_stats" in services)
        if self.sprint_action is not None:
            self.sprint_action.setEnabled(has_book and "writing_stats" in services)
        if self.matrix_action is not None:
            self.matrix_action.setEnabled(has_book and "story_matrix" in services)
        if self.bible_action is not None:
            self.bible_action.setEnabled(has_book and "story_bible" in services)
        if self.pin_ref_action is not None:
            self.pin_ref_action.setEnabled(has_book and "story_bible" in services)
            self.pin_ref_action.setChecked(
                bool(has_book and self._window.book_view.is_in_reference_mode)
            )
        if self.jump_ribbon_action is not None:
            self.jump_ribbon_action.setEnabled(
                has_book and self._window.book_view.pinned_ribbon_page() is not None
            )

        active_theme = current_theme()
        for mode, act in self._theme_actions.items():
            act.setChecked(mode == active_theme)
        if self.dark_mode_action is not None:
            self.dark_mode_action.setChecked(is_dark_theme())

        focus_svc = services.get("focus_mode")
        if self.focus_action is not None:
            self.focus_action.setEnabled(has_book and focus_svc is not None)
            self.focus_action.setChecked(bool(focus_svc and focus_svc.enabled))
        if self.typewriter_action is not None:
            self.typewriter_action.setEnabled(has_book and focus_svc is not None)
            self.typewriter_action.setChecked(bool(focus_svc and focus_svc.typewriter_enabled))

        if self.dialogue_action is not None:
            dlg_svc = services.get("dialogue_highlight")
            self.dialogue_action.setEnabled(dlg_svc is not None)
            self.dialogue_action.setChecked(bool(dlg_svc and dlg_svc.enabled))

        if self.spellcheck_action is not None:
            sp_svc = services.get("spellcheck")
            self.spellcheck_action.setEnabled(sp_svc is not None)
            self.spellcheck_action.setChecked(bool(sp_svc and sp_svc.enabled))

        if self.typography_action is not None:
            typo_svc = services.get("smart_typography")
            self.typography_action.setEnabled(typo_svc is not None)
            self.typography_action.setChecked(bool(typo_svc and typo_svc.enabled))

        snd_svc = services.get("sound_effects")
        if self.sound_action is not None:
            self.sound_action.setEnabled(snd_svc is not None)
            self.sound_action.setChecked(bool(snd_svc and not snd_svc.muted))
        if self.keystroke_action is not None:
            self.keystroke_action.setEnabled(snd_svc is not None)
            self.keystroke_action.setChecked(bool(snd_svc and snd_svc.keystroke_enabled))
        for mode, act in self._ambient_actions.items():
            act.setEnabled(snd_svc is not None)
            act.setChecked(bool(snd_svc and snd_svc.ambient_mode == mode))

        if self.fullscreen_action is not None:
            self.fullscreen_action.setChecked(self._window.isFullScreen())

        active_lang = current_language()
        for code, act in self._lang_actions.items():
            act.setChecked(code == active_lang)

    # ------------------------------------------------------------------
    # Action handlers
    # ------------------------------------------------------------------

    def _on_new_book(self) -> None:
        self._window._on_add_book(self._window.shelf_view.plus_rect_in_view())

    def _on_import_book(self) -> None:
        imp = self._window.plugins.state.services.get("book_import")
        if imp is not None:
            imp.import_dialog(self._window)

    def _on_duplicate_open_book(self) -> None:
        book = self._window.book_view.book
        if book is not None:
            self._window._on_duplicate_book(book)

    def _on_rename_open_book(self) -> None:
        book = self._window.book_view.book
        if book is None:
            return
        text, ok = QInputDialog.getText(
            self._window,
            tr("shelf.rename_title"),
            "",
            text=book.title,
        )
        if ok and text.strip():
            self._window._on_rename_book(book, text.strip())
            self._window.book_view.open_book(book)
            self.sync_state()

    def _on_resize_open_book(self, size_key: BookSizeKey) -> None:
        book = self._window.book_view.book
        if book is None:
            return
        self._window._on_resize_book(book, size_key)
        self._window.book_view.open_book(book)
        self.sync_state()

    def _on_design_open_book(self) -> None:
        book = self._window.book_view.book
        designer = self._window.plugins.state.services.get("book_designer")
        if book is not None and designer is not None and designer.open_designer(self._window, book):
            refreshed = self._window.repository.load_book(book.id) or book
            self._window.book_view.open_book(refreshed)
            self.sync_state()

    def _on_quick_snapshot(self) -> None:
        book = self._window.book_view.book
        snaps = self._window.plugins.state.services.get("snapshots")
        if book is not None and snaps is not None:
            snaps.quick_snapshot(self._window, book)

    def _on_open_snapshots(self) -> None:
        book = self._window.book_view.book
        snaps = self._window.plugins.state.services.get("snapshots")
        if book is not None and snaps is not None:
            snaps.open_dialog(self._window, book, book_view=self._window.book_view)

    def _on_export_open_book(self) -> None:
        book = self._window.book_view.book
        exporter = self._window.plugins.state.services.get("book_export")
        if book is not None and exporter is not None:
            exporter.export_dialog(self._window, book)

    def _on_go_title_page(self) -> None:
        book = self._window.book_view.book
        if book is not None:
            self._window.book_view.go_to_page(book.title_page_index())

    def _on_go_first_chapter(self) -> None:
        book = self._window.book_view.book
        if book is not None:
            self._window.book_view.go_to_page(book.first_body_page_index())

    def _on_toggle_ribbon(self) -> None:
        self._window.book_view.toggle_ribbon_bookmark()
        self.sync_state()

    def _run_editor_method(self, method_name: str) -> None:
        ed = self._window.active_editor()
        if ed is not None and hasattr(ed, method_name):
            getattr(ed, method_name)()

    def _run_format_handler(self, handler: Callable[[Any], None]) -> None:
        ed = self._window.active_editor()
        if ed is not None:
            handler(ed)

    def _on_toggle_dark_mode(self) -> None:
        toggle_theme(persist=True)
        self.sync_state()

    def _on_toggle_focus(self) -> None:
        svc = self._window.plugins.state.services.get("focus_mode")
        if svc is not None:
            svc.toggle()
        self.sync_state()

    def _on_toggle_typewriter(self) -> None:
        svc = self._window.plugins.state.services.get("focus_mode")
        if svc is not None:
            svc.toggle_typewriter()
        self.sync_state()

    def _on_toggle_dialogue(self) -> None:
        svc = self._window.plugins.state.services.get("dialogue_highlight")
        if svc is not None:
            svc.toggle()
        self.sync_state()

    def _on_toggle_spellcheck(self) -> None:
        svc = self._window.plugins.state.services.get("spellcheck")
        if svc is not None:
            svc.toggle()
        self.sync_state()

    def _on_toggle_typography(self) -> None:
        svc = self._window.plugins.state.services.get("smart_typography")
        if svc is not None:
            svc.set_enabled(not svc.enabled)
        self.sync_state()

    def _on_toggle_sound(self) -> None:
        svc = self._window.plugins.state.services.get("sound_effects")
        if svc is not None:
            svc.set_muted(not svc.muted)
        self.sync_state()

    def _on_toggle_keystroke(self) -> None:
        svc = self._window.plugins.state.services.get("sound_effects")
        if svc is not None:
            svc.set_keystroke_enabled(not svc.keystroke_enabled)
        self.sync_state()

    def _on_set_ambient(self, mode: str) -> None:
        svc = self._window.plugins.state.services.get("sound_effects")
        if svc is not None:
            svc.set_ambient_mode(mode)
        self.sync_state()

    def _on_toggle_bible(self) -> None:
        book = self._window.book_view.book
        bible = self._window.plugins.state.services.get("story_bible")
        if book is not None and bible is not None:
            bible.toggle_for_book_view(self._window.book_view, book)
            self.sync_state()

    def _on_toggle_pin_reference(self) -> None:
        book = self._window.book_view.book
        bible = self._window.plugins.state.services.get("story_bible")
        if book is not None and bible is not None:
            bible.prompt_pin_reference(self._window.book_view, book)
            self.sync_state()

    def _on_open_bible_section(self, section_key: str) -> None:
        book = self._window.book_view.book
        bible = self._window.plugins.state.services.get("story_bible")
        if book is not None and bible is not None:
            bible.open_section_in_book(self._window.book_view, book, section_key)
            self.sync_state()

    def _on_open_corkboard(self) -> None:
        book = self._window.book_view.book
        cb = self._window.plugins.state.services.get("corkboard")
        if book is not None and cb is not None:
            cb.open_dialog(self._window, book, book_view=self._window.book_view)

    def _on_toggle_fullscreen(self) -> None:
        if self._window.isFullScreen():
            self._window.showNormal()
        else:
            self._window.showFullScreen()
        self.sync_state()

    def _on_open_find(self, *, replace: bool) -> None:
        svc = self._window.plugins.state.services.get("find_replace")
        if svc is not None and self._window.book_view.book is not None:
            svc.open_for_book_view(self._window.book_view, replace=replace)

    def _on_find_on_shelf(self) -> None:
        if self._window.book_view.book is not None:
            self._window.close_book()
        self._window.shelf_view.open_search()

    def _on_open_quick_jump(self) -> None:
        book = self._window.book_view.book
        svc = self._window.plugins.state.services.get("quick_jump")
        if book is not None and svc is not None:
            svc.open_jumper(self._window.book_view, book)

    def _on_open_stats(self) -> None:
        book = self._window.book_view.book
        svc = self._window.plugins.state.services.get("writing_stats")
        if book is not None and svc is not None:
            svc.open_dialog(self._window, book, book_view=self._window.book_view)

    def _on_open_sprint(self) -> None:
        book = self._window.book_view.book
        svc = self._window.plugins.state.services.get("writing_stats")
        if book is not None and svc is not None:
            svc.open_sprint_dialog(self._window, self._window.book_view, book)

    def _on_open_matrix(self) -> None:
        book = self._window.book_view.book
        svc = self._window.plugins.state.services.get("story_matrix")
        if book is not None and svc is not None:
            svc.open_dialog(self._window, book, book_view=self._window.book_view)

    def _on_show_shortcuts(self) -> None:
        dlg = ShortcutsDialog(self._window)
        dlg.exec()

    def _on_show_about(self) -> None:
        from blinking_cursor import __version__

        QMessageBox.about(
            self._window,
            tr("help.about_title"),
            tr("help.about_body", version=__version__),
        )
