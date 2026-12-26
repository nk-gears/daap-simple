"""Reusable GTK4 widgets: ArtworkWidget, SectionHeader, and recycled TrackListWidget."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from ..app_state import AppState
from ..models import Track


class _TrackItem(GObject.Object):
    """Lightweight GObject wrapper so Gio.ListStore can hold immutable Track instances."""

    def __init__(self, index: int, track: Track) -> None:
        super().__init__()
        self.index = index
        self.track = track


class ArtworkWidget(Gtk.Overlay):
    """Square rounded album/track artwork with async cache loading and fallback icon."""

    def __init__(self, size: int = 48) -> None:
        super().__init__()
        self._size = size
        self._current_url: str | None = None
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.CENTER)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.add_css_class("artwork-frame")

        self._icon = Gtk.Image.new_from_icon_name("audio-x-generic-symbolic")
        self._icon.set_pixel_size(max(16, int(size * 0.42)))
        self._icon.set_opacity(0.55)
        self.set_child(self._icon)

        self._picture = Gtk.Picture()
        self._picture.set_size_request(size, size)
        self._picture.set_content_fit(Gtk.ContentFit.COVER)
        self._picture.set_can_shrink(True)
        self._picture.set_visible(False)
        self.add_overlay(self._picture)

    def set_url(self, state: AppState, url: str | None) -> None:
        if url == self._current_url:
            return
        self._current_url = url
        self._picture.set_paintable(None)
        self._picture.set_visible(False)
        self._icon.set_visible(True)
        if not url:
            return

        def on_loaded(tex: Gdk.Texture | None) -> None:
            if self._current_url != url:
                return
            if tex is not None:
                self._picture.set_paintable(tex)
                self._picture.set_visible(True)
                self._icon.set_visible(False)

        state.artwork.load(url, self._size, on_loaded)


def build_section_header(
    state: AppState,
    title: str,
    subtitle: str,
    tracks: list[Track],
    extra_widgets: list[Gtk.Widget] | None = None,
    on_save_playlist: Callable[[list[Track]], None] | None = None,
) -> tuple[Gtk.Box, Gtk.Label]:
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    box.add_css_class("section-header")

    text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    text_box.set_hexpand(True)

    title_lbl = Gtk.Label(label=title, xalign=0.0)
    title_lbl.add_css_class("title-2")
    title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
    text_box.append(title_lbl)

    sub_lbl = Gtk.Label(label=subtitle, xalign=0.0)
    sub_lbl.add_css_class("dim-label")
    sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
    text_box.append(sub_lbl)

    box.append(text_box)

    if extra_widgets:
        for w in extra_widgets:
            box.append(w)

    if tracks:
        if on_save_playlist is not None:
            save_btn = Gtk.Button()
            save_btn.set_child(_icon_label("list-add-symbolic", "Save Playlist"))
            save_btn.set_tooltip_text("Save these tracks as a playlist")
            save_btn.connect("clicked", lambda *_: on_save_playlist(list(tracks)))
            box.append(save_btn)

        shuffle_btn = Gtk.Button()
        shuffle_btn.set_child(_icon_label("media-playlist-shuffle-symbolic", "Shuffle"))
        shuffle_btn.connect("clicked", lambda *_: state.play_tracks(tracks, shuffle=True))
        box.append(shuffle_btn)

        play_btn = Gtk.Button()
        play_btn.add_css_class("suggested-action")
        play_btn.set_child(_icon_label("media-playback-start-symbolic", "Play"))
        play_btn.connect("clicked", lambda *_: state.play_tracks(tracks, shuffle=False))
        box.append(play_btn)

    return box, sub_lbl


def _icon_label(icon_name: str, text: str) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    b.append(Gtk.Image.new_from_icon_name(icon_name))
    b.append(Gtk.Label(label=text))
    return b


def make_empty_state(
    icon_name: str,
    title: str,
    description: str | None = None,
    child: Gtk.Widget | None = None,
) -> Gtk.Box:
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    outer.set_halign(Gtk.Align.CENTER)
    outer.set_valign(Gtk.Align.CENTER)
    outer.set_vexpand(True)
    outer.set_hexpand(True)
    outer.set_margin_top(24)
    outer.set_margin_bottom(24)
    outer.set_margin_start(24)
    outer.set_margin_end(24)

    img = Gtk.Image.new_from_icon_name(icon_name)
    img.set_pixel_size(56)
    img.add_css_class("dim-label")
    outer.append(img)

    t = Gtk.Label(label=title)
    t.add_css_class("title-2")
    outer.append(t)

    if description:
        d = Gtk.Label(label=description)
        d.add_css_class("dim-label")
        d.set_wrap(True)
        d.set_max_width_chars(56)
        d.set_justify(Gtk.Justification.CENTER)
        outer.append(d)

    if child is not None:
        outer.append(child)

    return outer


class TrackListWidget(Gtk.Box):
    """Recycled Gtk.ListView track list (creates widgets only for visible rows)."""

    def __init__(
        self,
        state: AppState,
        on_prompt_new_playlist: Callable[[list[Track]], None],
        removable_local_playlist_id: str | None = None,
        on_reach_end: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_vexpand(True)
        self.set_hexpand(True)
        self._state = state
        self._on_prompt_new_playlist = on_prompt_new_playlist
        self._removable_pl_id = removable_local_playlist_id
        self._on_reach_end = on_reach_end
        self._tracks: list[Track] = []
        self._bound_rows: dict[int, tuple[Gtk.Box, Gtk.Stack, int]] = {}
        self._action_group = Gio.SimpleActionGroup()
        self.insert_action_group("track", self._action_group)
        self._active_popover: Gtk.PopoverMenu | None = None
        self._context_track: Track | None = None

        self._setup_actions()

        # Column header row
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("track-table-header")
        header.append(_col_label("#", width=34, xalign=1.0))
        header.append(_col_label("Title", hexpand=True, xalign=0.0))
        header.append(_col_label("Artist", width=165, xalign=0.0))
        header.append(_col_label("Album", width=165, xalign=0.0))
        header.append(_col_label("Format", width=86, xalign=1.0))
        header.append(_col_label("Time", width=52, xalign=1.0))
        self.append(header)

        self._store = Gio.ListStore.new(_TrackItem)
        self._selection = Gtk.SingleSelection.new(self._store)
        self._selection.set_autoselect(False)
        self._selection.set_can_unselect(True)

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_factory_setup)
        factory.connect("bind", self._on_factory_bind)
        factory.connect("unbind", self._on_factory_unbind)

        self._listview = Gtk.ListView.new(self._selection, factory)
        self._listview.set_single_click_activate(False)
        self._listview.connect("activate", self._on_item_activated)

        self._scrolled = Gtk.ScrolledWindow()
        self._scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scrolled.set_vexpand(True)
        vadj = self._scrolled.get_vadjustment()
        vadj.connect("value-changed", self._on_scroll)
        self._scrolled.set_child(self._listview)
        self.append(self._scrolled)

    def _on_factory_setup(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.add_css_class("track-row")

        stack = Gtk.Stack()
        stack.set_size_request(34, -1)
        num_lbl = Gtk.Label(xalign=1.0)
        num_lbl.add_css_class("dim-label")
        num_lbl.add_css_class("numeric-col")
        playing_icon = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic")
        playing_icon.set_halign(Gtk.Align.END)
        stack.add_named(num_lbl, "num")
        stack.add_named(playing_icon, "playing")
        box.append(stack)

        title_lbl = Gtk.Label(xalign=0.0)
        title_lbl.add_css_class("track-title")
        title_lbl.set_hexpand(True)
        title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(title_lbl)

        artist_lbl = _col_label("", width=165, xalign=0.0)
        artist_lbl.add_css_class("dim-label")
        box.append(artist_lbl)

        album_lbl = _col_label("", width=165, xalign=0.0)
        album_lbl.add_css_class("dim-label")
        box.append(album_lbl)

        fmt_lbl = _col_label("", width=86, xalign=1.0)
        fmt_lbl.add_css_class("monospace-dim")
        box.append(fmt_lbl)

        dur_lbl = _col_label("", width=52, xalign=1.0)
        dur_lbl.add_css_class("dim-label")
        dur_lbl.add_css_class("numeric-col")
        box.append(dur_lbl)

        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.connect("pressed", self._on_row_right_click, box)
        box.add_controller(gesture)

        box._bound_track = None  # type: ignore[attr-defined]
        list_item._widgets = (box, stack, num_lbl, title_lbl, artist_lbl, album_lbl, fmt_lbl, dur_lbl)  # type: ignore[attr-defined]
        list_item.set_child(box)

    def _on_factory_bind(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        item = list_item.get_item()
        if not isinstance(item, _TrackItem):
            return
        box, stack, num_lbl, title_lbl, artist_lbl, album_lbl, fmt_lbl, dur_lbl = list_item._widgets  # type: ignore[attr-defined]
        track = item.track
        box._bound_track = track  # type: ignore[attr-defined]

        num_lbl.set_text(str(item.index + 1))
        title_lbl.set_text(track.display_title)
        artist_lbl.set_text(track.artist)
        album_lbl.set_text(track.album)
        fmt_lbl.set_text(track.format_badge)
        dur_lbl.set_text(track.duration_formatted)

        self._apply_now_playing(box, stack, track.id == self._now_playing_id())
        self._bound_rows[id(list_item)] = (box, stack, track.id)

    def _on_factory_unbind(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        self._bound_rows.pop(id(list_item), None)
        widgets = getattr(list_item, "_widgets", None)
        if widgets is not None:
            widgets[0]._bound_track = None  # type: ignore[attr-defined]

    @staticmethod
    def _apply_now_playing(box: Gtk.Box, stack: Gtk.Stack, active: bool) -> None:
        if active:
            box.add_css_class("now-playing")
            stack.set_visible_child_name("playing")
        else:
            box.remove_css_class("now-playing")
            stack.set_visible_child_name("num")

    def _on_row_right_click(
        self, _gesture: Gtk.GestureClick, _n_press: int, x: float, y: float, box: Gtk.Box
    ) -> None:
        track = getattr(box, "_bound_track", None)
        if track is not None:
            self._show_context_menu(box, track, x, y)

    def _setup_actions(self) -> None:
        def bind(name: str, fn: Callable[[Track], None]) -> None:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_: fn(self._context_track) if self._context_track else None)
            self._action_group.add_action(act)

        bind("play_local", lambda t: self._state.play_locally(t, self._tracks))
        bind("play_server", lambda t: self._state.play_on_server([t], context=self._tracks, clicked=t))
        bind("play_next", lambda t: self._state.play_next_on_active_target(t))
        bind("queue_server", lambda t: self._state.add_to_server_queue([t]))
        bind("new_playlist", lambda t: self._on_prompt_new_playlist([t]))
        bind("copy_url", self._copy_stream_url)
        bind(
            "remove_local",
            lambda t: self._state.remove_track_from_local_playlist(self._removable_pl_id, t.id)
            if self._removable_pl_id
            else None,
        )

        add_to_pl = Gio.SimpleAction.new("add_to_pl", GLib.VariantType.new("s"))
        add_to_pl.connect("activate", self._on_add_to_local_playlist)
        self._action_group.add_action(add_to_pl)

    def _on_add_to_local_playlist(self, _action: Gio.SimpleAction, param: GLib.Variant) -> None:
        if self._context_track is None:
            return
        self._state.add_tracks_to_local_playlist(param.get_string(), [self._context_track])

    def _copy_stream_url(self, track: Track) -> None:
        url = self._state.stream_url_for_track(track)
        if not url:
            return
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(url)
            self._state.show_toast("Copied stream URL")

    def _on_scroll(self, adj: Gtk.Adjustment) -> None:
        if self._on_reach_end is None:
            return
        remaining = adj.get_upper() - adj.get_page_size() - adj.get_value()
        if adj.get_upper() > adj.get_page_size() and remaining < 320:
            self._on_reach_end()

    def _on_item_activated(self, _listview: Gtk.ListView, position: int) -> None:
        if 0 <= position < len(self._tracks):
            self._state.play_track(self._tracks[position], self._tracks)

    def _now_playing_id(self) -> int | None:
        if self._state.playback_target.value == "local":
            t = self._state.current_local_track
            return t.id if t else None
        item = self._state.current_remote_queue_item
        return item.track_id if item else None

    def set_tracks(self, tracks: list[Track]) -> None:
        """Replace tracks or incrementally append if `tracks` extends the current list."""
        old_len = len(self._tracks)
        if (
            old_len > 0
            and len(tracks) >= old_len
            and all(tracks[i].id == self._tracks[i].id for i in (0, old_len - 1))
        ):
            if len(tracks) > old_len:
                delta = [_TrackItem(i, tracks[i]) for i in range(old_len, len(tracks))]
                self._tracks = list(tracks)
                self._store.splice(old_len, 0, delta)
            return

        self._tracks = list(tracks)
        items = [_TrackItem(i, t) for i, t in enumerate(self._tracks)]
        self._store.splice(0, self._store.get_n_items(), items)

    def refresh_now_playing(self) -> None:
        np_id = self._now_playing_id()
        for box, stack, tid in self._bound_rows.values():
            self._apply_now_playing(box, stack, tid == np_id)

    def _show_context_menu(self, widget: Gtk.Widget, track: Track, x: float, y: float) -> None:
        self._context_track = track
        if self._active_popover is not None:
            self._active_popover.unparent()
            self._active_popover = None

        menu = Gio.Menu()
        play_sec = Gio.Menu()
        play_sec.append("Play on This Computer", "track.play_local")
        play_sec.append(f"Play on {self._state.server_display_name}", "track.play_server")
        menu.append_section(None, play_sec)

        queue_sec = Gio.Menu()
        queue_sec.append("Play Next", "track.play_next")
        queue_sec.append("Add to Server Queue", "track.queue_server")
        menu.append_section(None, queue_sec)

        pl_menu = Gio.Menu()
        for pl in self._state.local_playlists:
            item = Gio.MenuItem.new(pl.name, None)
            item.set_action_and_target_value("track.add_to_pl", GLib.Variant.new_string(pl.id))
            pl_menu.append_item(item)
        pl_menu.append("New Playlist…", "track.new_playlist")

        extra_sec = Gio.Menu()
        extra_sec.append_submenu("Add to Local Playlist", pl_menu)
        extra_sec.append("Copy Stream URL", "track.copy_url")
        menu.append_section(None, extra_sec)

        if self._removable_pl_id is not None:
            rm_sec = Gio.Menu()
            rm_sec.append("Remove from Playlist", "track.remove_local")
            menu.append_section(None, rm_sec)

        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_parent(widget)
        pop.set_has_arrow(False)
        rect = Gdk.Rectangle()
        rect.x = int(x)
        rect.y = int(y)
        rect.width = 1
        rect.height = 1
        pop.set_pointing_to(rect)
        pop.connect("closed", self._on_popover_closed)
        self._active_popover = pop
        pop.popup()

    def _on_popover_closed(self, pop: Gtk.PopoverMenu) -> None:
        if pop is self._active_popover:
            pop.unparent()
            self._active_popover = None


def _col_label(
    text: str,
    width: int | None = None,
    hexpand: bool = False,
    xalign: float = 0.0,
) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=xalign)
    lbl.set_ellipsize(Pango.EllipsizeMode.END)
    lbl.set_hexpand(hexpand)
    if width is not None:
        lbl.set_size_request(width, -1)
    return lbl
