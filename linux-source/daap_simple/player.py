"""GStreamer 1.0 playbin audio engine for local Linux playback."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)


class LocalAudioPlayer:
    """Thin wrapper over GStreamer playbin with safe callbacks on the GLib main loop."""

    def __init__(
        self,
        on_eos: Callable[[], None],
        on_error: Callable[[str], None],
        on_state_change: Callable[[bool], None] | None = None,
    ) -> None:
        self._on_eos = on_eos
        self._on_error = on_error
        self._on_state_change = on_state_change
        self._is_playing = False

        self._playbin = Gst.ElementFactory.make("playbin", "daapsimple-player")
        if self._playbin is None:
            raise RuntimeError("GStreamer playbin element is unavailable.")

        # Disable video decoding; audio only.
        flags = self._playbin.get_property("flags")
        self._playbin.set_property("flags", flags | 0x00000002)  # GST_PLAY_FLAG_AUDIO
        self._playbin.set_property("buffer-duration", 2 * Gst.SECOND)

        bus = self._playbin.get_bus()
        if bus is not None:
            bus.add_signal_watch()
            bus.connect("message", self._on_bus_message)

    @property
    def is_playing(self) -> bool:
        return self._is_playing

    def set_uri(self, uri: str, autoplay: bool = True) -> None:
        self._playbin.set_state(Gst.State.READY)
        self._playbin.set_property("uri", uri)
        if autoplay:
            self.play()

    def play(self) -> None:
        self._playbin.set_state(Gst.State.PLAYING)
        self._set_playing(True)

    def pause(self) -> None:
        self._playbin.set_state(Gst.State.PAUSED)
        self._set_playing(False)

    def stop(self) -> None:
        self._playbin.set_state(Gst.State.NULL)
        self._set_playing(False)

    def set_volume(self, volume: float) -> None:
        clamped = max(0.0, min(1.0, float(volume)))
        self._playbin.set_property("volume", clamped)

    def seek_seconds(self, seconds: float) -> None:
        ns = max(0, int(seconds * Gst.SECOND))
        self._playbin.seek_simple(
            Gst.Format.TIME,
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
            ns,
        )

    def position_seconds(self) -> float | None:
        ok, pos = self._playbin.query_position(Gst.Format.TIME)
        if ok and pos >= 0:
            return pos / float(Gst.SECOND)
        return None

    def duration_seconds(self) -> float | None:
        ok, dur = self._playbin.query_duration(Gst.Format.TIME)
        if ok and dur > 0:
            return dur / float(Gst.SECOND)
        return None

    def _set_playing(self, playing: bool) -> None:
        if self._is_playing != playing:
            self._is_playing = playing
            if self._on_state_change:
                self._on_state_change(playing)

    def _on_bus_message(self, _bus: Gst.Bus, message: Gst.Message) -> None:
        mtype = message.type
        if mtype == Gst.MessageType.EOS:
            self._on_eos()
        elif mtype == Gst.MessageType.ERROR:
            err, debug = message.parse_error()
            self._set_playing(False)
            self._on_error(f"{err.message}" if err else (debug or "Unknown audio error"))
        elif mtype == Gst.MessageType.STATE_CHANGED and message.src == self._playbin:
            _old, new, _pending = message.parse_state_changed()
            if new == Gst.State.PLAYING:
                self._set_playing(True)
            elif new in (Gst.State.PAUSED, Gst.State.READY, Gst.State.NULL):
                self._set_playing(False)

    def shutdown(self) -> None:
        self._playbin.set_state(Gst.State.NULL)
        bus = self._playbin.get_bus()
        if bus is not None:
            bus.remove_signal_watch()
