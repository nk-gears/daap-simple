"""Modal dialogs for Server Settings, Create/Rename Playlist, and M3U export."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk  # noqa: E402

from ..app_state import AppState
from ..models import LocalPlaylist, ServerConfig, SidebarSection, Track, format_bytes
from ..playlist_store import LocalPlaylistStore


class SettingsDialog(Adw.Window):
    def __init__(self, parent: Gtk.Window, state: AppState) -> None:
        super().__init__(
            title="OwnTone / DAAP Server",
            transient_for=parent,
            modal=True,
            default_width=460,
            resizable=False,
        )
        self._state = state

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel_btn = Gtk.Button(label="Done")
        cancel_btn.connect("clicked", lambda *_: self.close())
        header.pack_start(cancel_btn)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_top(16)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)

        group = Adw.PreferencesGroup(title="Connection")

        self._host_row = Adw.EntryRow(title="Host / IP Address")
        self._host_row.set_text(state.server_config.host)
        group.add(self._host_row)

        self._port_row = Adw.EntryRow(title="Port (default 3689)")
        self._port_row.set_text(str(state.server_config.port))
        group.add(self._port_row)

        self._https_row = Adw.SwitchRow(title="Use HTTPS")
        self._https_row.set_active(state.server_config.use_https)
        group.add(self._https_row)

        self._user_row = Adw.EntryRow(title="Username (optional, for Basic Auth)")
        self._user_row.set_text(state.server_config.username)
        group.add(self._user_row)

        self._pass_row = Adw.PasswordEntryRow(title="Password (optional)")
        self._pass_row.set_text(state.server_config.password)
        group.add(self._pass_row)

        content.append(group)

        self._error_lbl = Gtk.Label(xalign=0.0)
        self._error_lbl.add_css_class("error")
        self._error_lbl.set_wrap(True)
        if state.connection_error:
            self._error_lbl.set_text(state.connection_error)
        else:
            self._error_lbl.set_visible(False)
        content.append(self._error_lbl)

        if state.own_tone_config and state.library_stats:
            cfg = state.own_tone_config
            stats = state.library_stats
            info_group = Adw.PreferencesGroup(title="Connected Server Info")
            info_group.add(_info_row("Library Name", cfg.library_name))
            info_group.add(_info_row("Server Version", f"OwnTone {cfg.version}"))
            info_group.add(
                _info_row("Songs / Artists / Albums", f"{stats.songs} / {stats.artists} / {stats.albums}")
            )
            if stats.file_size is not None:
                info_group.add(_info_row("Library Size", format_bytes(stats.file_size)))
            info_group.add(
                _info_row(
                    "Remote Playlist Editing",
                    "Enabled" if cfg.allow_modifying_stored_playlists else "Disabled (read-only)",
                )
            )
            content.append(info_group)

            if not cfg.allow_modifying_stored_playlists:
                hint = Gtk.Label(
                    label=(
                        "To create/edit playlists directly on the server, set "
                        "allow_modifying_stored_playlists = true and "
                        "default_playlist_directory in owntone.conf. "
                        "Local playlists and M3U export always work."
                    ),
                    xalign=0.0,
                )
                hint.add_css_class("caption")
                hint.add_css_class("dim-label")
                hint.set_wrap(True)
                content.append(hint)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        rescan_btn = Gtk.Button(label="Trigger Server Rescan")
        rescan_btn.set_sensitive(state.is_connected)
        rescan_btn.connect("clicked", lambda *_: state.trigger_server_rescan())
        btn_row.append(rescan_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        btn_row.append(spacer)

        self._connect_btn = Gtk.Button(label="Connect")
        self._connect_btn.add_css_class("suggested-action")
        self._connect_btn.connect("clicked", self._on_connect)
        btn_row.append(self._connect_btn)

        content.append(btn_row)
        toolbar.set_content(content)
        self.set_content(toolbar)

    def _on_connect(self, _btn: Gtk.Button) -> None:
        host = self._host_row.get_text().strip()
        port_raw = self._port_row.get_text().strip()
        try:
            port = int(port_raw) if port_raw else 3689
            if not (1 <= port <= 65535):
                raise ValueError("out of range")
        except ValueError:
            self._error_lbl.set_text("Port must be a number between 1 and 65535.")
            self._error_lbl.set_visible(True)
            return

        if not host:
            self._error_lbl.set_text("Host / IP address is required.")
            self._error_lbl.set_visible(True)
            return

        self._error_lbl.set_visible(False)
        self._connect_btn.set_sensitive(False)
        self._connect_btn.set_label("Connecting…")

        cfg = ServerConfig(
            host=host,
            port=port,
            password=self._pass_row.get_text(),
            use_https=self._https_row.get_active() or host.lower().startswith("https://"),
            username=self._user_row.get_text().strip() or "admin",
        )
        self._state.update_server_config(cfg)
        self.close()


def _info_row(title: str, value: str) -> Adw.ActionRow:
    row = Adw.ActionRow(title=title)
    val_lbl = Gtk.Label(label=value)
    val_lbl.add_css_class("dim-label")
    row.add_suffix(val_lbl)
    return row


class CreatePlaylistDialog(Adw.Window):
    def __init__(self, parent: Gtk.Window, state: AppState, tracks: list[Track]) -> None:
        super().__init__(
            title="New Playlist",
            transient_for=parent,
            modal=True,
            default_width=420,
            resizable=False,
        )
        self._state = state
        self._tracks = list(tracks)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        group = Adw.PreferencesGroup()
        self._name_row = Adw.EntryRow(title="Playlist name")
        self._name_row.connect("changed", self._update_sensitivity)
        group.add(self._name_row)

        self._remote_row = Adw.SwitchRow(
            title=f"Save on {state.server_display_name} server",
            subtitle="Off = save locally on this computer (editable + M3U export)",
        )
        self._remote_row.connect("notify::active", self._on_remote_toggle)
        group.add(self._remote_row)
        box.append(group)

        if self._tracks:
            info = Gtk.Label(label=f"Will include {len(self._tracks)} track(s).", xalign=0.0)
            info.add_css_class("caption")
            info.add_css_class("dim-label")
            box.append(info)

        self._warn_lbl = Gtk.Label(
            label=(
                "Your OwnTone server has allow_modifying_stored_playlists = false. "
                "Enable it in owntone.conf first, or keep this playlist local."
            ),
            xalign=0.0,
        )
        self._warn_lbl.add_css_class("caption")
        self._warn_lbl.add_css_class("warning")
        self._warn_lbl.set_wrap(True)
        self._warn_lbl.set_visible(False)
        box.append(self._warn_lbl)

        self._err_lbl = Gtk.Label(xalign=0.0)
        self._err_lbl.add_css_class("caption")
        self._err_lbl.add_css_class("error")
        self._err_lbl.set_wrap(True)
        self._err_lbl.set_visible(False)
        box.append(self._err_lbl)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.END)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        btn_row.append(cancel_btn)

        self._create_btn = Gtk.Button(label="Create")
        self._create_btn.add_css_class("suggested-action")
        self._create_btn.set_sensitive(False)
        self._create_btn.connect("clicked", self._on_create)
        btn_row.append(self._create_btn)

        box.append(btn_row)
        toolbar.set_content(box)
        self.set_content(toolbar)

    def _on_remote_toggle(self, *_args: object) -> None:
        show_warn = self._remote_row.get_active() and not self._state.can_modify_remote_playlists
        self._warn_lbl.set_visible(show_warn)

    def _update_sensitivity(self, *_args: object) -> None:
        self._create_btn.set_sensitive(bool(self._name_row.get_text().strip()))

    def _on_create(self, _btn: Gtk.Button) -> None:
        name = self._name_row.get_text().strip()
        if not name:
            return
        self._err_lbl.set_visible(False)

        if self._remote_row.get_active():
            self._create_btn.set_sensitive(False)
            self._create_btn.set_label("Creating…")

            def on_done(ok: bool) -> None:
                if ok:
                    self.close()
                else:
                    # Keep dialog open so the user doesn't lose their playlist name.
                    self._create_btn.set_sensitive(True)
                    self._create_btn.set_label("Create")
                    self._err_lbl.set_text("Could not create remote playlist. Check server settings.")
                    self._err_lbl.set_visible(True)

            self._state.create_remote_playlist(name, self._tracks, on_complete=on_done)
        else:
            pl = self._state.create_local_playlist(name, self._tracks)
            self._state.set_selection(SidebarSection.local_playlist(pl.id))
            self.close()


class RenamePlaylistDialog(Adw.Window):
    def __init__(self, parent: Gtk.Window, state: AppState, playlist: LocalPlaylist) -> None:
        super().__init__(
            title="Rename Playlist",
            transient_for=parent,
            modal=True,
            default_width=360,
            resizable=False,
        )
        self._state = state
        self._playlist = playlist

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        group = Adw.PreferencesGroup()
        self._name_row = Adw.EntryRow(title="Playlist name")
        self._name_row.set_text(playlist.name)
        self._name_row.connect("changed", self._update_sensitivity)
        group.add(self._name_row)
        box.append(group)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.END)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        btn_row.append(cancel_btn)

        self._save_btn = Gtk.Button(label="Save")
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.connect("clicked", self._on_save)
        btn_row.append(self._save_btn)

        box.append(btn_row)
        toolbar.set_content(box)
        self.set_content(toolbar)

    def _update_sensitivity(self, *_args: object) -> None:
        self._save_btn.set_sensitive(bool(self._name_row.get_text().strip()))

    def _on_save(self, _btn: Gtk.Button) -> None:
        name = self._name_row.get_text().strip()
        if not name:
            return
        self._state.rename_local_playlist(self._playlist.id, name)
        self.close()


def export_m3u_dialog(
    parent: Gtk.Window,
    state: AppState,
    playlist: LocalPlaylist,
    server_paths: bool,
) -> None:
    dialog = Gtk.FileDialog()
    dialog.set_title(
        "Export M3U (OwnTone Server Paths)" if server_paths else "Export M3U (HTTP Stream URLs)"
    )
    dialog.set_initial_name(f"{playlist.name}.m3u")

    def on_finish(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gfile = dlg.save_finish(res)
        except Exception:
            return
        path = gfile.get_path()
        if not path:
            return
        content = LocalPlaylistStore.generate_m3u(
            playlist,
            server_paths=server_paths,
            server_config=state.server_config,
        )
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
            state.show_toast(f"Exported {gfile.get_basename()}")
        except OSError as exc:
            state.show_toast(f"Export failed: {exc}", is_error=True)

    dialog.save(parent, None, on_finish)
