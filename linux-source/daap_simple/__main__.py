"""GTK4/libadwaita application entry point for DaapSimple Linux."""

from __future__ import annotations

from pathlib import Path
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

from . import APP_ID
from .app_state import AppState
from .ui.window import DaapSimpleWindow


class DaapSimpleApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._window: DaapSimpleWindow | None = None
        self._state: AppState | None = None
        self._css_loaded = False

    def _load_css(self) -> None:
        if self._css_loaded:
            return
        css_path = Path(__file__).with_name("style.css")
        if css_path.exists():
            provider = Gtk.CssProvider()
            provider.load_from_path(str(css_path))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
        self._css_loaded = True

    def do_activate(self) -> None:
        self._load_css()
        if self._window is None:
            self._state = AppState(
                on_raise=self._raise_window,
                on_quit=self.quit,
            )
            self._window = DaapSimpleWindow(application=self, state=self._state)
            self._setup_actions()
            self._state.connect_and_load()
        self._window.present()

    def _raise_window(self) -> None:
        if self._window is not None:
            self._window.present()

    def _setup_actions(self) -> None:
        assert self._state is not None and self._window is not None
        actions = [
            ("toggle-play", lambda *_: self._state.toggle_play_pause(), ["<Ctrl>space"]),
            ("next-track", lambda *_: self._state.next_track(), ["<Ctrl>Right"]),
            ("prev-track", lambda *_: self._state.previous_track(), ["<Ctrl>Left"]),
            ("new-playlist", lambda *_: self._window.open_create_playlist_dialog([]), ["<Ctrl>n"]),
            ("settings", lambda *_: self._window.open_settings_dialog(), ["<Ctrl>comma"]),
            ("refresh", lambda *_: self._state.refresh_library(), ["<Ctrl>r"]),
            ("focus-search", lambda *_: self._window.focus_search(), ["<Ctrl>f"]),
            ("quit", lambda *_: self.quit(), ["<Ctrl>q"]),
        ]
        for name, cb, accels in actions:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)

    def do_shutdown(self) -> None:
        if self._state is not None:
            self._state.shutdown()
            self._state = None
        Adw.Application.do_shutdown(self)


def main() -> int:
    app = DaapSimpleApplication()
    return int(app.run(sys.argv))


if __name__ == "__main__":
    raise SystemExit(main())
