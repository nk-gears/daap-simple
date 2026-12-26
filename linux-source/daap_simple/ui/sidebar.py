"""Navigation sidebar: server status, library sections, remote & local playlists."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, Gtk, Pango  # noqa: E402

from ..app_state import AppState
from ..models import LocalPlaylist, RemotePlaylist, SidebarSection


class SidebarView(Gtk.ScrolledWindow):
    def __init__(
        self,
        state: AppState,
        on_open_settings: Callable[[], None],
        on_new_playlist: Callable[[], None],
        on_rename_playlist: Callable[[LocalPlaylist], None],
        on_export_m3u: Callable[[LocalPlaylist, bool], None],
    ) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.set_vexpand(True)
        self._state = state
        self._on_open_settings = on_open_settings
        self._on_new_playlist = on_new_playlist
        self._on_rename_playlist = on_rename_playlist
        self._on_export_m3u = on_export_m3u
        self._active_popover: Gtk.PopoverMenu | None = None
        self._ctx_remote_pl: RemotePlaylist | None = None
        self._ctx_local_pl: LocalPlaylist | None = None
        self._row_sections: list[tuple[SidebarSection, Gtk.ListBoxRow]] = []
        self._selecting_programmatically = False

        self._action_group = Gio.SimpleActionGroup()
        self.insert_action_group("sidebar", self._action_group)
        self._setup_actions()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        outer.set_margin_top(6)
        outer.set_margin_bottom(12)
        outer.set_margin_start(6)
        outer.set_margin_end(6)

        # Server status button
        self._status_btn = Gtk.Button()
        self._status_btn.add_css_class("flat")
        self._status_btn.connect("clicked", lambda *_: self._on_open_settings())
        st_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        st_box.set_margin_top(4)
        st_box.set_margin_bottom(4)
        self._status_dot = Gtk.Label(label="●")
        st_box.append(self._status_dot)
        st_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        st_text.set_hexpand(True)
        self._server_name_lbl = Gtk.Label(xalign=0.0)
        self._server_name_lbl.add_css_class("heading")
        self._server_name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        st_text.append(self._server_name_lbl)
        self._server_sub_lbl = Gtk.Label(xalign=0.0)
        self._server_sub_lbl.add_css_class("caption")
        self._server_sub_lbl.add_css_class("dim-label")
        self._server_sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        st_text.append(self._server_sub_lbl)
        st_box.append(st_text)
        self._status_btn.set_child(st_box)
        outer.append(self._status_btn)

        # Library navigation listbox
        outer.append(_heading("LIBRARY"))
        self._nav_box = Gtk.ListBox()
        self._nav_box.add_css_class("navigation-sidebar")
        self._nav_box.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._nav_box.connect("row-selected", self._on_row_selected)
        outer.append(self._nav_box)

        # Server playlists
        outer.append(_heading("SERVER PLAYLISTS"))
        self._remote_box = Gtk.ListBox()
        self._remote_box.add_css_class("navigation-sidebar")
        self._remote_box.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._remote_box.connect("row-selected", self._on_row_selected)
        outer.append(self._remote_box)

        # Local playlists header with "+" button
        lp_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        lp_lbl = _heading("LOCAL PLAYLISTS")
        lp_lbl.set_hexpand(True)
        lp_hdr.append(lp_lbl)
        add_btn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        add_btn.add_css_class("flat")
        add_btn.set_tooltip_text("New playlist (Ctrl+N)")
        add_btn.connect("clicked", lambda *_: self._on_new_playlist())
        lp_hdr.append(add_btn)
        outer.append(lp_hdr)

        self._local_box = Gtk.ListBox()
        self._local_box.add_css_class("navigation-sidebar")
        self._local_box.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._local_box.connect("row-selected", self._on_row_selected)
        outer.append(self._local_box)

        self.set_child(outer)

        state.subscribe(self._on_state_change)
        self.rebuild()

    def _setup_actions(self) -> None:
        def bind(name: str, fn: Callable[[], None]) -> None:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_: fn())
            self._action_group.add_action(act)

        bind(
            "remote_clone",
            lambda: self._state.save_remote_playlist_locally(self._ctx_remote_pl)
            if self._ctx_remote_pl
            else None,
        )
        bind(
            "remote_queue",
            lambda: self._state.queue_remote_playlist_on_server(self._ctx_remote_pl)
            if self._ctx_remote_pl
            else None,
        )
        bind(
            "local_play",
            lambda: self._state.play_tracks(self._ctx_local_pl.tracks)
            if self._ctx_local_pl
            else None,
        )
        bind(
            "local_shuffle",
            lambda: self._state.play_tracks(self._ctx_local_pl.tracks, shuffle=True)
            if self._ctx_local_pl
            else None,
        )
        bind(
            "local_rename",
            lambda: self._on_rename_playlist(self._ctx_local_pl)
            if self._ctx_local_pl
            else None,
        )
        bind(
            "local_export_paths",
            lambda: self._on_export_m3u(self._ctx_local_pl, True)
            if self._ctx_local_pl
            else None,
        )
        bind(
            "local_export_urls",
            lambda: self._on_export_m3u(self._ctx_local_pl, False)
            if self._ctx_local_pl
            else None,
        )
        bind(
            "local_save_remote",
            lambda: self._state.create_remote_playlist(
                self._ctx_local_pl.name, self._ctx_local_pl.tracks
            )
            if self._ctx_local_pl
            else None,
        )
        bind(
            "local_delete",
            lambda: self._state.delete_local_playlist(self._ctx_local_pl.id)
            if self._ctx_local_pl
            else None,
        )

    def _on_state_change(self, topic: str) -> None:
        if topic in ("connection", "sidebar"):
            self.rebuild()

    def _clear_listbox(self, lb: Gtk.ListBox) -> None:
        child = lb.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt

    def rebuild(self) -> None:
        self._selecting_programmatically = True
        try:
            self._update_status_header()
            self._row_sections.clear()
            self._clear_listbox(self._nav_box)
            self._clear_listbox(self._remote_box)
            self._clear_listbox(self._local_box)

            stats = self._state.library_stats
            nav_items = [
                ("All Tracks", "audio-x-generic-symbolic", stats.songs if stats else 0, SidebarSection.all_tracks()),
                ("Artists", "avatar-default-symbolic", stats.artists if stats else 0, SidebarSection.artists()),
                ("Albums", "media-optical-symbolic", stats.albums if stats else 0, SidebarSection.albums()),
                ("Server Queue", "view-list-symbolic", len(self._state.remote_queue), SidebarSection.server_queue()),
            ]
            for label, icon, count, sec in nav_items:
                row = _nav_row(label, icon, count)
                row._section = sec  # type: ignore[attr-defined]
                self._nav_box.append(row)
                self._row_sections.append((sec, row))

            if not self._state.remote_playlists:
                msg = "No playlists" if self._state.is_connected else "Disconnected"
                placeholder = Gtk.ListBoxRow()
                placeholder.set_selectable(False)
                placeholder.set_activatable(False)
                lbl = Gtk.Label(label=msg, xalign=0.0)
                lbl.add_css_class("caption")
                lbl.add_css_class("dim-label")
                lbl.set_margin_start(10)
                lbl.set_margin_top(4)
                lbl.set_margin_bottom(4)
                placeholder.set_child(lbl)
                self._remote_box.append(placeholder)
            else:
                for pl in self._state.remote_playlists:
                    sec = SidebarSection.remote_playlist(pl.id)
                    icon = "emblem-system-symbolic" if pl.smart_playlist else "playlist-symbolic"
                    row = _nav_row(pl.name, icon, pl.item_count)
                    row._section = sec  # type: ignore[attr-defined]
                    g = Gtk.GestureClick()
                    g.set_button(3)
                    g.connect("pressed", lambda _g, _n, x, y, p=pl, r=row: self._show_remote_menu(r, p, x, y))
                    row.add_controller(g)
                    self._remote_box.append(row)
                    self._row_sections.append((sec, row))

            if not self._state.local_playlists:
                empty_btn = Gtk.Button(label="Create Local Playlist…")
                empty_btn.add_css_class("flat")
                empty_btn.set_halign(Gtk.Align.START)
                empty_btn.connect("clicked", lambda *_: self._on_new_playlist())
                r = Gtk.ListBoxRow()
                r.set_selectable(False)
                r.set_child(empty_btn)
                self._local_box.append(r)
            else:
                for pl in self._state.local_playlists:
                    sec = SidebarSection.local_playlist(pl.id)
                    row = _nav_row(pl.name, "starred-symbolic", len(pl.tracks))
                    row._section = sec  # type: ignore[attr-defined]
                    g = Gtk.GestureClick()
                    g.set_button(3)
                    g.connect("pressed", lambda _g, _n, x, y, p=pl, r=row: self._show_local_menu(r, p, x, y))
                    row.add_controller(g)
                    self._local_box.append(row)
                    self._row_sections.append((sec, row))

            self._sync_selection_highlight()
        finally:
            self._selecting_programmatically = False

    def _sync_selection_highlight(self) -> None:
        target = self._state.selection
        for lb in (self._nav_box, self._remote_box, self._local_box):
            lb.unselect_all()
        for sec, row in self._row_sections:
            if sec == target:
                parent = row.get_parent()
                if isinstance(parent, Gtk.ListBox):
                    parent.select_row(row)
                break

    def _update_status_header(self) -> None:
        self._server_name_lbl.set_text(self._state.server_display_name)
        for cls in ("status-dot-connected", "status-dot-connecting", "status-dot-disconnected"):
            self._status_dot.remove_css_class(cls)
        if self._state.is_connecting:
            self._status_dot.add_css_class("status-dot-connecting")
            self._server_sub_lbl.set_text("Connecting…")
        elif self._state.is_connected:
            self._status_dot.add_css_class("status-dot-connected")
            v = self._state.own_tone_config.version if self._state.own_tone_config else ""
            self._server_sub_lbl.set_text(f"{self._state.server_config.clean_host} · OwnTone {v}")
        else:
            self._status_dot.add_css_class("status-dot-disconnected")
            self._server_sub_lbl.set_text("Disconnected — click to configure")

    def _on_row_selected(self, lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if self._selecting_programmatically or row is None:
            return
        sec = getattr(row, "_section", None)
        if sec is None:
            return
        self._selecting_programmatically = True
        try:
            for other in (self._nav_box, self._remote_box, self._local_box):
                if other is not lb:
                    other.unselect_all()
        finally:
            self._selecting_programmatically = False
        self._state.set_selection(sec)

    def _show_remote_menu(self, row: Gtk.Widget, pl: RemotePlaylist, x: float, y: float) -> None:
        self._ctx_remote_pl = pl
        menu = Gio.Menu()
        menu.append("Copy to Local Playlist", "sidebar.remote_clone")
        menu.append("Queue on Server", "sidebar.remote_queue")
        self._popup(row, menu, x, y)

    def _show_local_menu(self, row: Gtk.Widget, pl: LocalPlaylist, x: float, y: float) -> None:
        self._ctx_local_pl = pl
        menu = Gio.Menu()
        s1 = Gio.Menu()
        s1.append("Play All", "sidebar.local_play")
        s1.append("Shuffle Play", "sidebar.local_shuffle")
        menu.append_section(None, s1)

        s2 = Gio.Menu()
        s2.append("Rename…", "sidebar.local_rename")
        export_menu = Gio.Menu()
        export_menu.append("Server Paths (for OwnTone /music)", "sidebar.local_export_paths")
        export_menu.append("HTTP Stream URLs", "sidebar.local_export_urls")
        s2.append_submenu("Export M3U", export_menu)
        if self._state.can_modify_remote_playlists:
            s2.append("Save to OwnTone Server", "sidebar.local_save_remote")
        menu.append_section(None, s2)

        s3 = Gio.Menu()
        s3.append("Delete", "sidebar.local_delete")
        menu.append_section(None, s3)
        self._popup(row, menu, x, y)

    def _popup(self, widget: Gtk.Widget, menu: Gio.Menu, x: float, y: float) -> None:
        if self._active_popover is not None:
            self._active_popover.unparent()
            self._active_popover = None
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_parent(widget)
        pop.set_has_arrow(False)
        rect = Gdk.Rectangle()
        rect.x = int(x)
        rect.y = int(y)
        rect.width = 1
        rect.height = 1
        pop.set_pointing_to(rect)
        pop.connect("closed", self._on_pop_closed)
        self._active_popover = pop
        pop.popup()

    def _on_pop_closed(self, pop: Gtk.PopoverMenu) -> None:
        if pop is self._active_popover:
            pop.unparent()
            self._active_popover = None


def _heading(text: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=0.0)
    lbl.add_css_class("sidebar-heading")
    return lbl


def _nav_row(label: str, icon_name: str, count: int) -> Gtk.ListBoxRow:
    row = Gtk.ListBoxRow()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    box.set_margin_top(4)
    box.set_margin_bottom(4)
    box.set_margin_start(6)
    box.set_margin_end(6)

    icon = Gtk.Image.new_from_icon_name(icon_name)
    box.append(icon)

    lbl = Gtk.Label(label=label, xalign=0.0)
    lbl.set_hexpand(True)
    lbl.set_ellipsize(Pango.EllipsizeMode.END)
    box.append(lbl)

    if count > 0:
        c = Gtk.Label(label=str(count), xalign=1.0)
        c.add_css_class("sidebar-count")
        c.add_css_class("numeric-col")
        box.append(c)

    row.set_child(box)
    return row
