"""MPRIS2 D-Bus media controls integration using Gio (zero extra dependencies)."""

from __future__ import annotations

from typing import Callable

from gi.repository import Gio, GLib

_MPRIS_BUS_NAME = "org.mpris.MediaPlayer2.DaapSimple"
_MPRIS_OBJECT_PATH = "/org/mpris/MediaPlayer2"

_MPRIS_XML = """
<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/>
    <method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Play"/>
    <method name="Seek">
      <arg direction="in" name="Offset" type="x"/>
    </method>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="LoopStatus" type="s" access="read"/>
    <property name="Rate" type="d" access="read"/>
    <property name="Shuffle" type="b" access="read"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>
"""


class MprisService:
    """Exposes DaapSimple to GNOME Shell, lock screen, and hardware media keys."""

    def __init__(
        self,
        on_play: Callable[[], None],
        on_pause: Callable[[], None],
        on_toggle: Callable[[], None],
        on_next: Callable[[], None],
        on_prev: Callable[[], None],
        on_seek_delta: Callable[[float], None],
        on_set_volume: Callable[[float], None],
        on_raise: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._callbacks = {
            "play": on_play,
            "pause": on_pause,
            "toggle": on_toggle,
            "next": on_next,
            "prev": on_prev,
            "seek_delta": on_seek_delta,
            "set_volume": on_set_volume,
            "raise": on_raise,
            "quit": on_quit,
        }
        self._status = "Stopped"
        self._metadata: dict[str, GLib.Variant] = {}
        self._volume = 0.85
        self._position_us = 0
        self._shuffle = False
        self._loop = "None"
        self._bus: Gio.DBusConnection | None = None
        self._reg_ids: list[int] = []
        self._owner_id = 0

        try:
            self._node_info = Gio.DBusNodeInfo.new_for_xml(_MPRIS_XML)
            self._owner_id = Gio.bus_own_name(
                Gio.BusType.SESSION,
                _MPRIS_BUS_NAME,
                Gio.BusNameOwnerFlags.NONE,
                self._on_bus_acquired,
                None,
                None,
            )
        except Exception:
            # Headless / no session bus environments keep running cleanly.
            self._owner_id = 0

    def _on_bus_acquired(self, conn: Gio.DBusConnection, _name: str) -> None:
        self._bus = conn
        for iface_name in ("org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player"):
            iface = self._node_info.lookup_interface(iface_name)
            if iface is None:
                continue
            rid = conn.register_object(
                _MPRIS_OBJECT_PATH,
                iface,
                self._on_method_call,
                self._on_get_property,
                self._on_set_property,
            )
            self._reg_ids.append(rid)

    def _on_method_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        iface_name: str,
        method_name: str,
        params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if iface_name == "org.mpris.MediaPlayer2":
            if method_name == "Raise":
                self._callbacks["raise"]()
            elif method_name == "Quit":
                self._callbacks["quit"]()
        elif iface_name == "org.mpris.MediaPlayer2.Player":
            if method_name == "Play":
                self._callbacks["play"]()
            elif method_name == "Pause":
                self._callbacks["pause"]()
            elif method_name == "PlayPause":
                self._callbacks["toggle"]()
            elif method_name == "Stop":
                self._callbacks["pause"]()
            elif method_name == "Next":
                self._callbacks["next"]()
            elif method_name == "Previous":
                self._callbacks["prev"]()
            elif method_name == "Seek":
                offset_us = params.unpack()[0]
                self._callbacks["seek_delta"](offset_us / 1_000_000.0)
        invocation.return_value(None)

    def _on_get_property(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        iface_name: str,
        prop_name: str,
    ) -> GLib.Variant | None:
        if iface_name == "org.mpris.MediaPlayer2":
            mapping: dict[str, GLib.Variant] = {
                "CanQuit": GLib.Variant("b", True),
                "CanRaise": GLib.Variant("b", True),
                "HasTrackList": GLib.Variant("b", False),
                "Identity": GLib.Variant("s", "DaapSimple"),
                "DesktopEntry": GLib.Variant("s", "io.github.nkgears.DaapSimple"),
                "SupportedUriSchemes": GLib.Variant("as", ["http", "https"]),
                "SupportedMimeTypes": GLib.Variant("as", ["audio/mpeg", "audio/flac", "audio/mp4", "audio/ogg"]),
            }
            return mapping.get(prop_name)
        if iface_name == "org.mpris.MediaPlayer2.Player":
            mapping = {
                "PlaybackStatus": GLib.Variant("s", self._status),
                "LoopStatus": GLib.Variant("s", self._loop),
                "Rate": GLib.Variant("d", 1.0),
                "Shuffle": GLib.Variant("b", self._shuffle),
                "Metadata": GLib.Variant("a{sv}", self._metadata),
                "Volume": GLib.Variant("d", self._volume),
                "Position": GLib.Variant("x", self._position_us),
                "MinimumRate": GLib.Variant("d", 1.0),
                "MaximumRate": GLib.Variant("d", 1.0),
                "CanGoNext": GLib.Variant("b", True),
                "CanGoPrevious": GLib.Variant("b", True),
                "CanPlay": GLib.Variant("b", True),
                "CanPause": GLib.Variant("b", True),
                "CanSeek": GLib.Variant("b", True),
                "CanControl": GLib.Variant("b", True),
            }
            return mapping.get(prop_name)
        return None

    def _on_set_property(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        iface_name: str,
        prop_name: str,
        value: GLib.Variant,
    ) -> bool:
        if iface_name == "org.mpris.MediaPlayer2.Player" and prop_name == "Volume":
            vol = max(0.0, min(1.0, float(value.unpack())))
            self._volume = vol
            self._callbacks["set_volume"](vol)
            return True
        return False

    def update(
        self,
        *,
        status: str,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        track_id: int | str = 0,
        duration_sec: float = 0.0,
        position_sec: float = 0.0,
        art_url: str | None = None,
        volume: float | None = None,
        shuffle: bool = False,
        repeat_mode: str = "off",
    ) -> None:
        self._status = status
        self._position_us = max(0, int(position_sec * 1_000_000))
        self._shuffle = shuffle
        self._loop = {"off": "None", "all": "Playlist", "single": "Track"}.get(repeat_mode, "None")
        if volume is not None:
            self._volume = max(0.0, min(1.0, volume))

        meta: dict[str, GLib.Variant] = {}
        if title:
            meta["mpris:trackid"] = GLib.Variant(
                "o", f"/org/mpris/MediaPlayer2/Track/{abs(hash(str(track_id)))}"
            )
            meta["xesam:title"] = GLib.Variant("s", title)
            if artist:
                meta["xesam:artist"] = GLib.Variant("as", [artist])
            if album:
                meta["xesam:album"] = GLib.Variant("s", album)
            if duration_sec > 0:
                meta["mpris:length"] = GLib.Variant("x", int(duration_sec * 1_000_000))
            if art_url:
                meta["mpris:artUrl"] = GLib.Variant("s", art_url)
        self._metadata = meta

        if self._bus is None:
            return

        changed = {
            "PlaybackStatus": GLib.Variant("s", self._status),
            "Metadata": GLib.Variant("a{sv}", self._metadata),
            "LoopStatus": GLib.Variant("s", self._loop),
            "Shuffle": GLib.Variant("b", self._shuffle),
            "Volume": GLib.Variant("d", self._volume),
        }
        try:
            self._bus.emit_signal(
                None,
                _MPRIS_OBJECT_PATH,
                "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                GLib.Variant(
                    "(sa{sv}as)",
                    ("org.mpris.MediaPlayer2.Player", changed, []),
                ),
            )
        except Exception:
            pass

    def shutdown(self) -> None:
        if self._bus is not None:
            for rid in self._reg_ids:
                try:
                    self._bus.unregister_object(rid)
                except Exception:
                    pass
            self._reg_ids.clear()
        if self._owner_id:
            Gio.bus_unown_name(self._owner_id)
            self._owner_id = 0
