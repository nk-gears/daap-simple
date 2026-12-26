"""Main content area: Tracks, Artists, Albums, Playlists, Server Queue & Search."""

from __future__ import annotations

from datetime import datetime
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gio, Gtk, Pango  # noqa: E402

from ..app_state import AppState
from ..models import LocalPlaylist, Track, format_milliseconds
from .widgets import ArtworkWidget, TrackListWidget, build_section_header, make_empty_state


class MainContentView(Gtk.Box):
    def __init__(
        self,
        state: AppState,
        on_open_settings: Callable[[], None],
        on_new_playlist: Callable[[list[Track]], None],
        on_rename_playlist: Callable[[LocalPlaylist], None],
        on_export_m3u: Callable[[LocalPlaylist, bool], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_vexpand(True)
        self.set_hexpand(True)
        self._state = state
        self._on_open_settings = on_open_settings
        self._on_new_playlist = on_new_playlist
        self._on_rename_playlist = on_rename_playlist
        self._on_export_m3u = on_export_m3u
        self._active_track_list: TrackListWidget | None = None
        self._all_tracks_subtitle: Gtk.Label | None = None
        self._all_tracks_more_btn: Gtk.Button | None = None
        self._ctx_local_pl: LocalPlaylist | None = None

        self._action_group = Gio.SimpleActionGroup()
        self.insert_action_group("plmenu", self._action_group)
        self._setup_playlist_menu_actions()

        state.subscribe(self._on_state_change)
        self.rebuild()

    def _setup_playlist_menu_actions(self) -> None:
        def bind(name: str, fn: Callable[[], None]) -> None:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_: fn())
            self._action_group.add_action(act)

        bind(
            "rename",
            lambda: self._on_rename_playlist(self._ctx_local_pl) if self._ctx_local_pl else None,
        )
        bind(
            "export_paths",
            lambda: self._on_export_m3u(self._ctx_local_pl, True) if self._ctx_local_pl else None,
        )
        bind(
            "export_urls",
            lambda: self._on_export_m3u(self._ctx_local_pl, False) if self._ctx_local_pl else None,
        )
        bind(
            "save_remote",
            lambda: self._state.create_remote_playlist(
                self._ctx_local_pl.name, self._ctx_local_pl.tracks
            )
            if self._ctx_local_pl
            else None,
        )
        bind(
            "delete",
            lambda: self._state.delete_local_playlist(self._ctx_local_pl.id)
            if self._ctx_local_pl
            else None,
        )

    def _on_state_change(self, topic: str) -> None:
        if topic in ("content", "connection"):
            self.rebuild()
        elif topic == "all_tracks_more":
            self._update_all_tracks_incremental()
        elif topic == "remote" and self._state.selection.kind == "server_queue":
            self.rebuild()
        elif topic == "playback":
            if self._active_track_list is not None:
                self._active_track_list.refresh_now_playing()

    def _update_all_tracks_incremental(self) -> None:
        s = self._state
        if s.selection.kind != "all_tracks" or self._active_track_list is None:
            return
        self._active_track_list.set_tracks(s.all_tracks)
        if self._all_tracks_subtitle is not None:
            self._all_tracks_subtitle.set_text(
                f"Showing {len(s.all_tracks)} of {s.all_tracks_total} music tracks"
            )
        if self._all_tracks_more_btn is not None:
            has_more = len(s.all_tracks) < s.all_tracks_total
            self._all_tracks_more_btn.set_visible(has_more)
            self._all_tracks_more_btn.set_sensitive(not s.is_loading_more_tracks)
            self._all_tracks_more_btn.set_label(
                "Loading…" if s.is_loading_more_tracks else "Load More"
            )

    def _clear(self) -> None:
        self._active_track_list = None
        self._all_tracks_subtitle = None
        self._all_tracks_more_btn = None
        child = self.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.remove(child)
            child = nxt

    def rebuild(self) -> None:
        self._clear()
        s = self._state

        if not s.is_connected and not s.is_connecting:
            self._render_disconnected()
            return

        if s.search_text.strip():
            self._render_search()
            return

        kind = s.selection.kind
        ref = s.selection.ref
        if kind == "all_tracks":
            self._render_all_tracks()
        elif kind == "artists":
            self._render_artists()
        elif kind == "albums":
            self._render_albums()
        elif kind == "server_queue":
            self._render_server_queue()
        elif kind == "remote_playlist" and isinstance(ref, int):
            self._render_remote_playlist(ref)
        elif kind == "local_playlist" and isinstance(ref, str):
            self._render_local_playlist(ref)

    def _render_disconnected(self) -> None:
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btns.set_halign(Gtk.Align.CENTER)
        retry = Gtk.Button(label="Retry")
        retry.add_css_class("suggested-action")
        retry.connect("clicked", lambda *_: self._state.connect_and_load())
        btns.append(retry)
        settings = Gtk.Button(label="Server Settings…")
        settings.connect("clicked", lambda *_: self._on_open_settings())
        btns.append(settings)

        desc = (
            self._state.connection_error
            or f"Unable to reach {self._state.server_config.host}:{self._state.server_config.port}"
        )
        self.append(
            make_empty_state(
                "network-offline-symbolic",
                "Not Connected to OwnTone",
                desc,
                btns,
            )
        )

    def _render_loading(self, label: str) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        box.set_vexpand(True)
        spinner = Gtk.Spinner()
        spinner.set_spinning(True)
        spinner.set_size_request(32, 32)
        box.append(spinner)
        lbl = Gtk.Label(label=label)
        lbl.add_css_class("dim-label")
        box.append(lbl)
        self.append(box)

    def _render_search(self) -> None:
        s = self._state
        sub = (
            "Searching…"
            if s.is_searching
            else f"{len(s.search_results)} tracks · {len(s.search_albums)} albums · {len(s.search_artists)} artists"
        )
        hdr, _ = build_section_header(
            s,
            f"Search: “{s.search_text}”",
            sub,
            s.search_results,
            on_save_playlist=self._on_new_playlist,
        )
        self.append(hdr)
        if s.is_searching and not s.search_results:
            self._render_loading("Searching library…")
        elif not s.search_results:
            self.append(
                make_empty_state(
                    "system-search-symbolic",
                    "No Results",
                    f"No tracks matched “{s.search_text}”.",
                )
            )
        else:
            tl = TrackListWidget(s, self._on_new_playlist)
            tl.set_tracks(s.search_results)
            self._active_track_list = tl
            self.append(tl)

    def _render_all_tracks(self) -> None:
        s = self._state
        extra: list[Gtk.Widget] = []
        if len(s.all_tracks) < s.all_tracks_total:
            btn = Gtk.Button(label="Loading…" if s.is_loading_more_tracks else "Load More")
            btn.set_sensitive(not s.is_loading_more_tracks)
            btn.connect("clicked", lambda *_: s.load_more_all_tracks_if_needed())
            self._all_tracks_more_btn = btn
            extra.append(btn)

        hdr, sub_lbl = build_section_header(
            s,
            "All Tracks",
            f"Showing {len(s.all_tracks)} of {s.all_tracks_total} music tracks",
            s.all_tracks,
            extra_widgets=extra,
            on_save_playlist=self._on_new_playlist,
        )
        self._all_tracks_subtitle = sub_lbl
        self.append(hdr)
        if s.is_loading_content and not s.all_tracks:
            self._render_loading("Loading tracks…")
        else:
            tl = TrackListWidget(
                s,
                self._on_new_playlist,
                on_reach_end=s.load_more_all_tracks_if_needed,
            )
            tl.set_tracks(s.all_tracks)
            self._active_track_list = tl
            self.append(tl)

    def _render_artists(self) -> None:
        s = self._state
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_position(240)

        left_scroll = Gtk.ScrolledWindow()
        left_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        left_scroll.set_size_request(190, -1)

        lb = Gtk.ListBox()
        lb.add_css_class("navigation-sidebar")
        lb.set_selection_mode(Gtk.SelectionMode.SINGLE)
        selected_row = None
        for artist in s.artists:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_margin_top(4)
            box.set_margin_bottom(4)
            box.set_margin_start(6)
            box.set_margin_end(6)
            n = Gtk.Label(label=artist.name, xalign=0.0)
            n.set_ellipsize(Pango.EllipsizeMode.END)
            box.append(n)
            sub = Gtk.Label(
                label=f"{artist.album_count} album(s) · {artist.track_count} track(s)",
                xalign=0.0,
            )
            sub.add_css_class("caption")
            sub.add_css_class("dim-label")
            box.append(sub)
            row.set_child(box)
            row._artist = artist  # type: ignore[attr-defined]
            lb.append(row)
            if s.selected_artist and s.selected_artist.id == artist.id:
                selected_row = row

        if selected_row is not None:
            lb.select_row(selected_row)

        def on_artist_selected(_lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
            if row is None:
                return
            art = getattr(row, "_artist", None)
            if art is not None and (s.selected_artist is None or art.id != s.selected_artist.id):
                s.select_artist(art)

        lb.connect("row-selected", on_artist_selected)
        left_scroll.set_child(lb)
        paned.set_start_child(left_scroll)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        if s.selected_artist is not None:
            hdr, _ = build_section_header(
                s,
                s.selected_artist.name,
                f"{len(s.artist_tracks)} track(s)",
                s.artist_tracks,
                on_save_playlist=self._on_new_playlist,
            )
            right.append(hdr)
            if s.is_loading_content and not s.artist_tracks:
                spinner_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                spinner_box.set_vexpand(True)
                sp = Gtk.Spinner()
                sp.set_spinning(True)
                sp.set_valign(Gtk.Align.CENTER)
                sp.set_halign(Gtk.Align.CENTER)
                spinner_box.append(sp)
                right.append(spinner_box)
            else:
                tl = TrackListWidget(s, self._on_new_playlist)
                tl.set_tracks(s.artist_tracks)
                self._active_track_list = tl
                right.append(tl)
        else:
            right.append(make_empty_state("avatar-default-symbolic", "Select an Artist"))

        paned.set_end_child(right)
        self.append(paned)

    def _render_albums(self) -> None:
        s = self._state
        if s.selected_album is not None:
            album = s.selected_album
            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            hdr.add_css_class("section-header")

            back_btn = Gtk.Button.new_from_icon_name("go-previous-symbolic")
            back_btn.set_tooltip_text("Back to Albums")
            back_btn.set_valign(Gtk.Align.CENTER)
            back_btn.connect("clicked", lambda *_: s.select_album(None))
            hdr.append(back_btn)

            art = ArtworkWidget(size=64)
            art.set_url(s, s.server_config.resolved_artwork_url(album.artwork_url))
            hdr.append(art)

            meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            meta.set_hexpand(True)
            meta.set_valign(Gtk.Align.CENTER)
            t = Gtk.Label(label=album.name, xalign=0.0)
            t.add_css_class("title-2")
            t.set_ellipsize(Pango.EllipsizeMode.END)
            meta.append(t)
            year_txt = f" · {album.year}" if album.year and album.year > 0 else ""
            sub = Gtk.Label(
                label=f"{album.artist} · {album.track_count} track(s){year_txt}",
                xalign=0.0,
            )
            sub.add_css_class("dim-label")
            meta.append(sub)
            hdr.append(meta)

            shuf = Gtk.Button(label="Shuffle")
            shuf.set_valign(Gtk.Align.CENTER)
            shuf.set_sensitive(bool(s.album_tracks))
            shuf.connect("clicked", lambda *_: s.play_tracks(s.album_tracks, shuffle=True))
            hdr.append(shuf)

            play = Gtk.Button(label="Play")
            play.add_css_class("suggested-action")
            play.set_valign(Gtk.Align.CENTER)
            play.set_sensitive(bool(s.album_tracks))
            play.connect("clicked", lambda *_: s.play_tracks(s.album_tracks, shuffle=False))
            hdr.append(play)

            self.append(hdr)
            if s.is_loading_content and not s.album_tracks:
                self._render_loading("Loading album tracks…")
            else:
                tl = TrackListWidget(s, self._on_new_playlist)
                tl.set_tracks(s.album_tracks)
                self._active_track_list = tl
                self.append(tl)
            return

        hdr, _ = build_section_header(s, "Albums", f"{len(s.albums)} albums", [])
        self.append(hdr)
        if s.is_loading_content and not s.albums:
            self._render_loading("Loading albums…")
            return

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)

        flow = Gtk.FlowBox()
        flow.set_valign(Gtk.Align.START)
        flow.set_max_children_per_line(8)
        flow.set_min_children_per_line(2)
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_row_spacing(12)
        flow.set_column_spacing(12)
        flow.set_margin_top(16)
        flow.set_margin_bottom(16)
        flow.set_margin_start(16)
        flow.set_margin_end(16)

        for album in s.albums:
            btn = Gtk.Button()
            btn.add_css_class("flat")
            btn.add_css_class("album-card")
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.set_size_request(148, -1)

            art = ArtworkWidget(size=148)
            art.set_url(s, s.server_config.resolved_artwork_url(album.artwork_url))
            card.append(art)

            title = Gtk.Label(label=album.name, xalign=0.0)
            title.add_css_class("heading")
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(18)
            card.append(title)

            artist = Gtk.Label(label=album.artist, xalign=0.0)
            artist.add_css_class("caption")
            artist.add_css_class("dim-label")
            artist.set_ellipsize(Pango.EllipsizeMode.END)
            artist.set_max_width_chars(18)
            card.append(artist)

            btn.set_child(card)
            btn.connect("clicked", lambda _b, a=album: s.select_album(a))
            flow.append(btn)

        scrolled.set_child(flow)
        self.append(scrolled)

    def _render_remote_playlist(self, playlist_id: int) -> None:
        s = self._state
        pl = s.get_remote_playlist(playlist_id)
        extra: list[Gtk.Widget] = []
        if pl is not None:
            clone_btn = Gtk.Button(label="Clone Local")
            clone_btn.set_tooltip_text("Save an editable copy to your Local Playlists")
            clone_btn.connect("clicked", lambda *_: s.save_remote_playlist_locally(pl))
            extra.append(clone_btn)

        sub = f"{len(s.selected_remote_playlist_tracks)} track(s)"
        if pl and pl.smart_playlist:
            sub += " · Smart Playlist"
        if not s.can_modify_remote_playlists:
            sub += " · Read-only on server"

        hdr, _ = build_section_header(
            s,
            pl.name if pl else "Server Playlist",
            sub,
            s.selected_remote_playlist_tracks,
            extra_widgets=extra,
            on_save_playlist=self._on_new_playlist,
        )
        self.append(hdr)
        if s.is_loading_content and not s.selected_remote_playlist_tracks:
            self._render_loading("Loading playlist…")
        elif not s.selected_remote_playlist_tracks:
            self.append(
                make_empty_state(
                    "playlist-symbolic",
                    "No Tracks",
                    "This playlist is empty or returned 0 items from OwnTone.",
                )
            )
        else:
            tl = TrackListWidget(s, self._on_new_playlist)
            tl.set_tracks(s.selected_remote_playlist_tracks)
            self._active_track_list = tl
            self.append(tl)

    def _render_local_playlist(self, playlist_id: str) -> None:
        s = self._state
        pl = s.get_local_playlist(playlist_id)
        if pl is None:
            self.append(make_empty_state("starred-symbolic", "Playlist Deleted"))
            return
        self._ctx_local_pl = pl

        menu = Gio.Menu()
        s1 = Gio.Menu()
        s1.append("Rename…", "plmenu.rename")
        menu.append_section(None, s1)
        s2 = Gio.Menu()
        s2.append("Export M3U (OwnTone /music paths)", "plmenu.export_paths")
        s2.append("Export M3U (HTTP stream URLs)", "plmenu.export_urls")
        menu.append_section(None, s2)
        if s.can_modify_remote_playlists:
            s3 = Gio.Menu()
            s3.append("Save to OwnTone Server", "plmenu.save_remote")
            menu.append_section(None, s3)
        s4 = Gio.Menu()
        s4.append("Delete Playlist", "plmenu.delete")
        menu.append_section(None, s4)

        menu_btn = Gtk.MenuButton()
        menu_btn.set_icon_name("view-more-symbolic")
        menu_btn.set_menu_model(menu)

        sub = f"{len(pl.tracks)} track(s) · {format_milliseconds(pl.total_length_ms)} · Saved locally"
        hdr, _ = build_section_header(
            s,
            pl.name,
            sub,
            pl.tracks,
            extra_widgets=[menu_btn],
            on_save_playlist=self._on_new_playlist,
        )
        self.append(hdr)
        if not pl.tracks:
            self.append(
                make_empty_state(
                    "starred-symbolic",
                    "Empty Playlist",
                    f"Right-click any track in your library to add it to “{pl.name}”.",
                )
            )
        else:
            tl = TrackListWidget(s, self._on_new_playlist, removable_local_playlist_id=pl.id)
            tl.set_tracks(pl.tracks)
            self._active_track_list = tl
            self.append(tl)

    def _render_server_queue(self) -> None:
        s = self._state
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hdr.add_css_class("section-header")

        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tbox.set_hexpand(True)
        t = Gtk.Label(label=f"{s.server_display_name} Queue & Outputs", xalign=0.0)
        t.add_css_class("title-2")
        tbox.append(t)
        sub = Gtk.Label(label=f"{len(s.remote_queue)} item(s) queued on server", xalign=0.0)
        sub.add_css_class("dim-label")
        tbox.append(sub)
        hdr.append(tbox)

        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", lambda *_: s.refresh_remote_state())
        hdr.append(refresh_btn)

        save_btn = Gtk.Button(label="Save Locally")
        save_btn.set_sensitive(bool(s.remote_queue))
        save_btn.connect(
            "clicked",
            lambda *_: s.save_remote_queue_locally(
                f"Server Queue {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            ),
        )
        hdr.append(save_btn)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.add_css_class("destructive-action")
        clear_btn.set_sensitive(bool(s.remote_queue))
        clear_btn.connect("clicked", lambda *_: s.clear_remote_queue())
        hdr.append(clear_btn)
        self.append(hdr)

        if s.remote_outputs:
            chips_scroll = Gtk.ScrolledWindow()
            chips_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            chips.set_margin_top(10)
            chips.set_margin_bottom(10)
            chips.set_margin_start(16)
            chips.set_margin_end(16)
            for out in s.remote_outputs:
                btn = Gtk.ToggleButton()
                btn.set_active(out.selected)
                btn.add_css_class("output-chip")
                if out.selected:
                    btn.add_css_class("suggested-action")
                inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                inner.append(Gtk.Image.new_from_icon_name("audio-speakers-symbolic"))
                lb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                lb.append(Gtk.Label(label=out.name, xalign=0.0))
                ol = Gtk.Label(label=f"{out.type} · {out.volume}%", xalign=0.0)
                ol.add_css_class("caption")
                lb.append(ol)
                inner.append(lb)
                btn.set_child(inner)
                btn.connect("toggled", lambda _b, o=out: s.toggle_remote_output(o))
                chips.append(btn)
            chips_scroll.set_child(chips)
            self.append(chips_scroll)
            self.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        if not s.remote_queue:
            self.append(
                make_empty_state(
                    "view-list-symbolic",
                    "Server Queue is Empty",
                    "Right-click any track and choose “Add to Server Queue” or “Play on Server”.",
                )
            )
            return

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.SINGLE)
        lb.set_activate_on_single_click(False)
        cur_id = s.remote_player_state.item_id if s.remote_player_state else -1

        for item in s.remote_queue:
            row = Gtk.ListBoxRow()
            is_cur = item.id == cur_id
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            box.add_css_class("track-row")
            if is_cur:
                row.add_css_class("now-playing")

            icon = Gtk.Image.new_from_icon_name(
                "audio-volume-high-symbolic" if is_cur else "audio-x-generic-symbolic"
            )
            box.append(icon)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            info.set_hexpand(True)
            t_lbl = Gtk.Label(label=item.display_title, xalign=0.0)
            t_lbl.add_css_class("track-title")
            t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            info.append(t_lbl)
            sub_lbl = Gtk.Label(label=f"{item.artist} — {item.album}", xalign=0.0)
            sub_lbl.add_css_class("caption")
            sub_lbl.add_css_class("dim-label")
            sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            info.append(sub_lbl)
            box.append(info)

            dur = Gtk.Label(label=format_milliseconds(item.length_ms), xalign=1.0)
            dur.add_css_class("dim-label")
            dur.add_css_class("numeric-col")
            box.append(dur)

            rm_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
            rm_btn.add_css_class("flat")
            rm_btn.set_tooltip_text("Remove from queue")
            rm_btn.connect("clicked", lambda _b, it=item: s.remove_remote_queue_item(it))
            box.append(rm_btn)

            row.set_child(box)
            row._qitem = item  # type: ignore[attr-defined]
            lb.append(row)

        def on_activate(_lb: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
            it = getattr(row, "_qitem", None)
            if it is not None:
                s.play_remote_queue_item(it)

        lb.connect("row-activated", on_activate)
        scroll.set_child(lb)
        self.append(scroll)
