"""Primary application window using Adw.NavigationSplitView + Adw.ToastOverlay."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..app_state import AppState
from ..models import LocalPlaylist, PlaybackTarget, Track
from .dialogs import (
    CreatePlaylistDialog,
    RenamePlaylistDialog,
    SettingsDialog,
    export_m3u_dialog,
)
from .main_content import MainContentView
from .now_playing_bar import NowPlayingBar
from .sidebar import SidebarView


class DaapSimpleWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application, state: AppState) -> None:
        super().__init__(
            application=application,
            title="DaapSimple",
            default_width=1120,
            default_height=700,
        )
        self.set_size_request(860, 560)
        self._state = state
        self._updating_target_toggle = False

        self._toast_overlay = Adw.ToastOverlay()
        state.set_toast_handler(self._show_toast)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        # Split view (sidebar + main content)
        self._split = Adw.NavigationSplitView()
        self._split.set_min_sidebar_width(210)
        self._split.set_max_sidebar_width(320)
        self._split.set_sidebar_width_fraction(0.24)
        self._split.set_vexpand(True)

        # Sidebar page
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar()
        sidebar_header.set_title_widget(Adw.WindowTitle(title="DaapSimple", subtitle=""))
        sidebar_toolbar.add_top_bar(sidebar_header)
        self._sidebar = SidebarView(
            state=state,
            on_open_settings=self.open_settings_dialog,
            on_new_playlist=lambda: self.open_create_playlist_dialog([]),
            on_rename_playlist=self.open_rename_playlist_dialog,
            on_export_m3u=self._export_m3u,
        )
        sidebar_toolbar.set_content(self._sidebar)
        self._split.set_sidebar(Adw.NavigationPage.new(sidebar_toolbar, "Library"))

        # Content page
        content_toolbar = Adw.ToolbarView()
        content_header = Adw.HeaderBar()

        # Playback target segmented toggle (This Computer | Server)
        switcher = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        switcher.add_css_class("linked")
        self._local_btn = Gtk.ToggleButton(label="This Computer")
        self._remote_btn = Gtk.ToggleButton(label=state.server_display_name)
        self._remote_btn.set_group(self._local_btn)
        self._local_btn.set_active(state.playback_target is PlaybackTarget.LOCAL)
        self._local_btn.connect("toggled", self._on_target_toggled, PlaybackTarget.LOCAL)
        self._remote_btn.connect("toggled", self._on_target_toggled, PlaybackTarget.REMOTE)
        switcher.append(self._local_btn)
        switcher.append(self._remote_btn)
        content_header.set_title_widget(switcher)

        # Search entry
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text("Search tracks, artists, albums…")
        self._search_entry.set_size_request(220, -1)
        self._search_entry.connect("search-changed", self._on_search_changed)
        content_header.pack_end(self._search_entry)

        # Refresh & Settings buttons
        settings_btn = Gtk.Button.new_from_icon_name("network-server-symbolic")
        settings_btn.set_tooltip_text("Server settings (Ctrl+,)")
        settings_btn.connect("clicked", lambda *_: self.open_settings_dialog())
        content_header.pack_end(settings_btn)

        refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_btn.set_tooltip_text("Refresh library from server (Ctrl+R)")
        refresh_btn.connect("clicked", lambda *_: state.refresh_library())
        content_header.pack_end(refresh_btn)

        content_toolbar.add_top_bar(content_header)

        self._main_content = MainContentView(
            state=state,
            on_open_settings=self.open_settings_dialog,
            on_new_playlist=self.open_create_playlist_dialog,
            on_rename_playlist=self.open_rename_playlist_dialog,
            on_export_m3u=self._export_m3u,
        )
        content_toolbar.set_content(self._main_content)
        self._split.set_content(Adw.NavigationPage.new(content_toolbar, "Music"))

        outer.append(self._split)
        outer.append(NowPlayingBar(state))

        self._toast_overlay.set_child(outer)
        self.set_content(self._toast_overlay)

        state.subscribe(self._on_state_change)

    def _on_state_change(self, topic: str) -> None:
        if topic in ("connection", "playback"):
            self._remote_btn.set_label(self._state.server_display_name)
            self._updating_target_toggle = True
            try:
                if self._state.playback_target is PlaybackTarget.LOCAL:
                    self._local_btn.set_active(True)
                else:
                    self._remote_btn.set_active(True)
            finally:
                self._updating_target_toggle = False

    def _on_target_toggled(self, btn: Gtk.ToggleButton, target: PlaybackTarget) -> None:
        if self._updating_target_toggle or not btn.get_active():
            return
        self._state.set_playback_target(target)

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._state.set_search_text(entry.get_text())

    def focus_search(self) -> None:
        self._search_entry.grab_focus()

    def _show_toast(self, text: str, is_error: bool) -> None:
        toast = Adw.Toast.new(text)
        toast.set_timeout(5 if is_error else 3)
        self._toast_overlay.add_toast(toast)

    def open_settings_dialog(self) -> None:
        dlg = SettingsDialog(self, self._state)
        dlg.present()

    def open_create_playlist_dialog(self, tracks: list[Track]) -> None:
        dlg = CreatePlaylistDialog(self, self._state, tracks)
        dlg.present()

    def open_rename_playlist_dialog(self, playlist: LocalPlaylist) -> None:
        dlg = RenamePlaylistDialog(self, self._state, playlist)
        dlg.present()

    def _export_m3u(self, playlist: LocalPlaylist, server_paths: bool) -> None:
        export_m3u_dialog(self, self._state, playlist, server_paths)
