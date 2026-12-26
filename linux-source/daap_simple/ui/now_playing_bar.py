"""Bottom Now Playing bar with isolated seek bar updates, volume, and outputs popover."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango  # noqa: E402

from ..app_state import AppState
from ..models import PlaybackTarget, RepeatMode, format_milliseconds
from .widgets import ArtworkWidget


class NowPlayingBar(Gtk.Box):
    def __init__(self, state: AppState) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.add_css_class("now-playing-bar")
        self._state = state
        self._updating_volume = False
        self._dragging_seek = False
        self._seek_duration = 0.1

        # Left: Artwork + track info
        left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        left.set_size_request(260, -1)
        left.set_valign(Gtk.Align.CENTER)

        self._artwork = ArtworkWidget(size=46)
        left.append(self._artwork)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info_box.set_valign(Gtk.Align.CENTER)
        info_box.set_hexpand(True)

        self._title_lbl = Gtk.Label(label="Nothing Playing", xalign=0.0)
        self._title_lbl.add_css_class("heading")
        self._title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        info_box.append(self._title_lbl)

        self._sub_lbl = Gtk.Label(label="Choose a track to play on this computer", xalign=0.0)
        self._sub_lbl.add_css_class("caption")
        self._sub_lbl.add_css_class("dim-label")
        self._sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        info_box.append(self._sub_lbl)

        left.append(info_box)
        self.append(left)

        # Center: Transport + isolated seek bar
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        center.set_hexpand(True)
        center.set_valign(Gtk.Align.CENTER)

        transport = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        transport.set_halign(Gtk.Align.CENTER)

        self._shuffle_btn = Gtk.Button.new_from_icon_name("media-playlist-shuffle-symbolic")
        self._shuffle_btn.add_css_class("flat")
        self._shuffle_btn.set_tooltip_text("Shuffle")
        self._shuffle_btn.connect("clicked", lambda *_: state.toggle_shuffle())
        transport.append(self._shuffle_btn)

        prev_btn = Gtk.Button.new_from_icon_name("media-skip-backward-symbolic")
        prev_btn.add_css_class("flat")
        prev_btn.connect("clicked", lambda *_: state.previous_track())
        transport.append(prev_btn)

        self._play_btn = Gtk.Button.new_from_icon_name("media-playback-start-symbolic")
        self._play_btn.add_css_class("suggested-action")
        self._play_btn.add_css_class("play-button")
        self._play_btn.connect("clicked", lambda *_: state.toggle_play_pause())
        transport.append(self._play_btn)

        next_btn = Gtk.Button.new_from_icon_name("media-skip-forward-symbolic")
        next_btn.add_css_class("flat")
        next_btn.connect("clicked", lambda *_: state.next_track())
        transport.append(next_btn)

        self._repeat_btn = Gtk.Button.new_from_icon_name("media-playlist-repeat-symbolic")
        self._repeat_btn.add_css_class("flat")
        self._repeat_btn.set_tooltip_text("Repeat: off")
        self._repeat_btn.connect("clicked", lambda *_: state.cycle_repeat_mode())
        transport.append(self._repeat_btn)

        center.append(transport)

        seek_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._elapsed_lbl = Gtk.Label(label="0:00", xalign=1.0)
        self._elapsed_lbl.add_css_class("caption")
        self._elapsed_lbl.add_css_class("dim-label")
        self._elapsed_lbl.add_css_class("numeric-col")
        self._elapsed_lbl.set_size_request(44, -1)
        seek_box.append(self._elapsed_lbl)

        self._seek_adj = Gtk.Adjustment(value=0.0, lower=0.0, upper=0.1, step_increment=1.0, page_increment=5.0)
        self._seek_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._seek_adj)
        self._seek_scale.set_draw_value(False)
        self._seek_scale.set_hexpand(True)
        self._seek_scale.set_sensitive(False)
        self._seek_scale.connect("change-value", self._on_seek_change_value)
        drag_gesture = Gtk.GestureClick()
        drag_gesture.connect("pressed", self._on_seek_pressed)
        drag_gesture.connect("released", self._on_seek_released)
        self._seek_scale.add_controller(drag_gesture)
        seek_box.append(self._seek_scale)

        self._dur_lbl = Gtk.Label(label="0:00", xalign=0.0)
        self._dur_lbl.add_css_class("caption")
        self._dur_lbl.add_css_class("dim-label")
        self._dur_lbl.add_css_class("numeric-col")
        self._dur_lbl.set_size_request(44, -1)
        seek_box.append(self._dur_lbl)

        center.append(seek_box)
        self.append(center)

        # Right: Output target popover + volume
        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        right.set_size_request(180, -1)
        right.set_valign(Gtk.Align.CENTER)
        right.set_halign(Gtk.Align.END)

        self._outputs_btn = Gtk.MenuButton()
        self._outputs_btn.add_css_class("flat")
        self._outputs_btn.set_icon_name("computer-symbolic")
        self._outputs_btn.set_tooltip_text("Playback target & server outputs")
        self._outputs_popover = Gtk.Popover()
        self._outputs_popover.connect("show", lambda *_: self._rebuild_outputs_popover())
        self._outputs_btn.set_popover(self._outputs_popover)
        right.append(self._outputs_btn)

        self._vol_icon = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic")
        right.append(self._vol_icon)

        self._vol_adj = Gtk.Adjustment(value=state.local_volume, lower=0.0, upper=1.0, step_increment=0.05)
        self._vol_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._vol_adj)
        self._vol_scale.set_draw_value(False)
        self._vol_scale.set_size_request(96, -1)
        self._vol_scale.connect("value-changed", self._on_volume_changed)
        right.append(self._vol_scale)

        self.append(right)

        state.subscribe(self._on_state_change)
        state.subscribe_progress(self._on_progress)
        self._refresh()

    def _on_state_change(self, topic: str) -> None:
        if topic in ("playback", "remote", "volume", "connection"):
            self._refresh()

    def _on_progress(self, sec: float, dur: float) -> None:
        self._seek_duration = max(dur, 0.1)
        if not self._dragging_seek:
            self._seek_adj.set_upper(self._seek_duration)
            self._seek_adj.set_value(min(sec, self._seek_duration))
            self._elapsed_lbl.set_text(format_milliseconds(int(sec * 1000)))
        self._dur_lbl.set_text(format_milliseconds(int(dur * 1000)) if self._has_track() else "0:00")

    def _on_seek_pressed(self, *_args: object) -> None:
        self._dragging_seek = True

    def _on_seek_released(self, *_args: object) -> None:
        if self._dragging_seek:
            self._dragging_seek = False
            self._state.seek_to_seconds(self._seek_adj.get_value())

    def _on_seek_change_value(
        self, _scale: Gtk.Scale, _scroll: Gtk.ScrollType, value: float
    ) -> bool:
        clamped = max(0.0, min(value, self._seek_duration))
        self._elapsed_lbl.set_text(format_milliseconds(int(clamped * 1000)))
        if not self._dragging_seek:
            self._state.seek_to_seconds(clamped)
        return False

    def _on_volume_changed(self, _scale: Gtk.Scale) -> None:
        if self._updating_volume:
            return
        val = self._vol_adj.get_value()
        self._update_vol_icon(val)
        self._state.set_volume(val)

    def _update_vol_icon(self, vol: float) -> None:
        if vol <= 0.01:
            self._vol_icon.set_from_icon_name("audio-volume-muted-symbolic")
        elif vol < 0.35:
            self._vol_icon.set_from_icon_name("audio-volume-low-symbolic")
        elif vol < 0.7:
            self._vol_icon.set_from_icon_name("audio-volume-medium-symbolic")
        else:
            self._vol_icon.set_from_icon_name("audio-volume-high-symbolic")

    def _has_track(self) -> bool:
        if self._state.playback_target is PlaybackTarget.LOCAL:
            return self._state.current_local_track is not None
        return self._state.current_remote_queue_item is not None

    def _refresh(self) -> None:
        is_local = self._state.playback_target is PlaybackTarget.LOCAL
        if is_local:
            t = self._state.current_local_track
            self._title_lbl.set_text(t.display_title if t else "Nothing Playing")
            self._sub_lbl.set_text(
                f"{t.artist} — {t.album}" if t else "Choose a track to play on this computer"
            )
            art = self._state.server_config.resolved_artwork_url(t.artwork_url) if t else None
            playing = self._state.local_is_playing
            shuffle_on = self._state.local_shuffle
            repeat_mode = self._state.local_repeat_mode
            vol = self._state.local_volume
            self._outputs_btn.set_icon_name("computer-symbolic")
            self._outputs_btn.remove_css_class("accent")
        else:
            item = self._state.current_remote_queue_item
            ps = self._state.remote_player_state
            self._title_lbl.set_text(item.display_title if item else "Server Idle")
            self._sub_lbl.set_text(
                f"{item.artist} — {item.album}"
                if item
                else f"Controlling {self._state.server_display_name}"
            )
            art = self._state.server_config.resolved_artwork_url(item.artwork_url) if item else None
            playing = bool(ps and ps.is_playing)
            shuffle_on = bool(ps and ps.shuffle)
            try:
                repeat_mode = RepeatMode(ps.repeat_mode if ps else "off")
            except ValueError:
                repeat_mode = RepeatMode.OFF
            vol = (ps.volume / 100.0) if ps else 1.0
            self._outputs_btn.set_icon_name("audio-speakers-symbolic")
            self._outputs_btn.add_css_class("accent")

        self._artwork.set_url(self._state, art)
        self._play_btn.set_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic"
        )
        if shuffle_on:
            self._shuffle_btn.add_css_class("accent")
        else:
            self._shuffle_btn.remove_css_class("accent")

        self._repeat_btn.set_icon_name(repeat_mode.icon_name)
        self._repeat_btn.set_tooltip_text(f"Repeat: {repeat_mode.value}")
        if repeat_mode is not RepeatMode.OFF:
            self._repeat_btn.add_css_class("accent")
        else:
            self._repeat_btn.remove_css_class("accent")

        self._seek_scale.set_sensitive(self._has_track())

        self._updating_volume = True
        self._vol_adj.set_value(max(0.0, min(1.0, vol)))
        self._updating_volume = False
        self._update_vol_icon(vol)

    def _rebuild_outputs_popover(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_size_request(240, -1)

        t1 = Gtk.Label(label="Playback Target", xalign=0.0)
        t1.add_css_class("heading")
        box.append(t1)

        local_chk = Gtk.CheckButton(label="This Computer")
        remote_chk = Gtk.CheckButton(label=self._state.server_display_name)
        remote_chk.set_group(local_chk)
        if self._state.playback_target is PlaybackTarget.LOCAL:
            local_chk.set_active(True)
        else:
            remote_chk.set_active(True)
        local_chk.connect(
            "toggled",
            lambda b: self._state.set_playback_target(PlaybackTarget.LOCAL) if b.get_active() else None,
        )
        remote_chk.connect(
            "toggled",
            lambda b: self._state.set_playback_target(PlaybackTarget.REMOTE) if b.get_active() else None,
        )
        box.append(local_chk)
        box.append(remote_chk)

        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        t2 = Gtk.Label(label=f"{self._state.server_display_name} Outputs", xalign=0.0)
        t2.add_css_class("heading")
        box.append(t2)

        if not self._state.remote_outputs:
            empty = Gtk.Label(label="No remote outputs found", xalign=0.0)
            empty.add_css_class("dim-label")
            empty.add_css_class("caption")
            box.append(empty)
        else:
            for out in self._state.remote_outputs:
                sw_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                lbl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                lbl_box.set_hexpand(True)
                lbl_box.append(Gtk.Label(label=out.name, xalign=0.0))
                sub = Gtk.Label(label=f"{out.type} · {out.volume}%", xalign=0.0)
                sub.add_css_class("caption")
                sub.add_css_class("dim-label")
                lbl_box.append(sub)
                sw_row.append(lbl_box)

                sw = Gtk.Switch()
                sw.set_active(out.selected)
                sw.set_valign(Gtk.Align.CENTER)
                sw.connect("state-set", lambda _s, _st, o=out: self._toggle_output(o))
                sw_row.append(sw)
                box.append(sw_row)

        self._outputs_popover.set_child(box)

    def _toggle_output(self, output) -> bool:
        self._state.toggle_remote_output(output)
        return False
