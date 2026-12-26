"""Central application state controller connecting UI, OwnTone API, GStreamer, and MPRIS2."""

from __future__ import annotations

import random
import threading
import time
from typing import Any, Callable

from gi.repository import GLib

from .artwork_cache import ArtworkCache
from .audio_proxy import AudioStreamProxy
from .models import (
    Album,
    Artist,
    AudioOutput,
    LibraryStats,
    LocalPlaylist,
    OwnToneConfig,
    PlaybackTarget,
    PlayerState,
    QueueItem,
    RemotePlaylist,
    RepeatMode,
    ServerConfig,
    SidebarSection,
    Track,
    now_iso,
)
from .mpris import MprisService
from .owntone_client import OwnToneClient, OwnToneError
from .player import LocalAudioPlayer
from .playlist_store import ConfigStore, LocalPlaylistStore


Listener = Callable[[str], None]
ProgressListener = Callable[[float, float], None]


class AppState:
    """Single source of truth for DaapSimple Linux (all mutations happen on GLib main loop)."""

    def __init__(self, on_raise: Callable[[], None] | None = None, on_quit: Callable[[], None] | None = None) -> None:
        self._listeners: list[Listener] = []
        self._progress_listeners: list[ProgressListener] = []
        self._on_raise = on_raise or (lambda: None)
        self._on_quit = on_quit or (lambda: None)

        self.config_store = ConfigStore()
        self.playlist_store = LocalPlaylistStore()

        self.server_config: ServerConfig = self.config_store.load()
        self.client = OwnToneClient(self.server_config)
        self.proxy = AudioStreamProxy(self.server_config)
        self.artwork = ArtworkCache(self.server_config)

        # Connection / server info
        self.own_tone_config: OwnToneConfig | None = None
        self.library_stats: LibraryStats | None = None
        self.is_connected = False
        self.is_connecting = False
        self.connection_error: str | None = None

        # Navigation & library
        self.selection: SidebarSection = SidebarSection.all_tracks()
        self.search_text = ""
        self.is_searching = False
        self.search_results: list[Track] = []
        self.search_albums: list[Album] = []
        self.search_artists: list[Artist] = []

        self.all_tracks: list[Track] = []
        self.all_tracks_total = 0
        self.is_loading_more_tracks = False

        self.artists: list[Artist] = []
        self.selected_artist: Artist | None = None
        self.artist_tracks: list[Track] = []

        self.albums: list[Album] = []
        self.selected_album: Album | None = None
        self.album_tracks: list[Track] = []

        self.remote_playlists: list[RemotePlaylist] = []
        self.selected_remote_playlist_tracks: list[Track] = []

        self.local_playlists: list[LocalPlaylist] = self.playlist_store.load()
        self.is_loading_content = False

        # Playback target
        self.playback_target: PlaybackTarget = PlaybackTarget.LOCAL

        # Local playback (GStreamer)
        self.local_queue: list[Track] = []
        self.local_queue_index: int | None = None
        self.local_shuffle_history: list[int] = []
        self.local_shuffle_unplayed: list[int] = []
        self.local_is_playing = False
        self.local_volume = 0.85
        self.local_shuffle = False
        self.local_repeat_mode = RepeatMode.OFF
        self.progress_seconds = 0.0
        self.progress_duration = 0.0

        # Remote playback (OwnTone)
        self.remote_player_state: PlayerState | None = None
        self.remote_queue: tuple[QueueItem, ...] = ()
        self.remote_outputs: tuple[AudioOutput, ...] = ()
        self._remote_state_timestamp = 0.0

        # Toast & timers
        self._toast_callback: Callable[[str, bool], None] | None = None
        self._search_source_id = 0
        self._search_generation = 0
        self._remote_poll_source_id = 0
        self._remote_vol_source_id = 0
        self._pending_remote_volume: int | None = None
        self._progress_source_id = 0

        self.player = LocalAudioPlayer(
            on_eos=self._on_local_eos,
            on_error=self._on_local_error,
            on_state_change=self._on_local_state_change,
        )
        self.player.set_volume(self.local_volume)

        self.mpris = MprisService(
            on_play=self.mpris_play,
            on_pause=self.mpris_pause,
            on_toggle=self.toggle_play_pause,
            on_next=self.next_track,
            on_prev=self.previous_track,
            on_seek_delta=self._mpris_seek_delta,
            on_set_volume=self.set_volume,
            on_raise=self._on_raise,
            on_quit=self._on_quit,
        )

        self._progress_source_id = 0
        # Progress timer starts on demand when playback begins (0 wakeups while idle).

    # MARK: Subscriptions

    def subscribe(self, listener: Listener) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def unsubscribe(self, listener: Listener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def subscribe_progress(self, listener: ProgressListener) -> None:
        if listener not in self._progress_listeners:
            self._progress_listeners.append(listener)

    def set_toast_handler(self, handler: Callable[[str, bool], None]) -> None:
        self._toast_callback = handler
        if self.playlist_store.last_load_warning:
            self.show_toast(self.playlist_store.last_load_warning, is_error=True)

    def _emit(self, topic: str) -> None:
        if topic in ("playback", "remote"):
            self._sync_progress_timer()
        for listener in list(self._listeners):
            listener(topic)

    def _emit_progress(self, sec: float, dur: float) -> None:
        for listener in list(self._progress_listeners):
            listener(sec, dur)

    def show_toast(self, text: str, is_error: bool = False) -> None:
        if self._toast_callback:
            self._toast_callback(text, is_error)

    # MARK: Helpers

    @property
    def server_display_name(self) -> str:
        if self.own_tone_config:
            return self.own_tone_config.library_name
        return self.server_config.clean_host or self.server_config.host

    @property
    def can_modify_remote_playlists(self) -> bool:
        return bool(self.own_tone_config and self.own_tone_config.allow_modifying_stored_playlists)

    @property
    def current_local_track(self) -> Track | None:
        if self.local_queue_index is not None and 0 <= self.local_queue_index < len(self.local_queue):
            return self.local_queue[self.local_queue_index]
        return None

    @property
    def current_remote_queue_item(self) -> QueueItem | None:
        if not self.remote_player_state or self.remote_player_state.item_id <= 0:
            return None
        target_id = self.remote_player_state.item_id
        for item in self.remote_queue:
            if item.id == target_id:
                return item
        return None

    def get_local_playlist(self, playlist_id: str) -> LocalPlaylist | None:
        for pl in self.local_playlists:
            if pl.id == playlist_id:
                return pl
        return None

    def get_remote_playlist(self, playlist_id: int) -> RemotePlaylist | None:
        for pl in self.remote_playlists:
            if pl.id == playlist_id:
                return pl
        return None

    def displayed_tracks(self) -> list[Track]:
        if self.search_text.strip():
            return self.search_results
        kind = self.selection.kind
        if kind == "all_tracks":
            return self.all_tracks
        if kind == "artists":
            return self.artist_tracks
        if kind == "albums":
            return self.album_tracks
        if kind == "remote_playlist":
            return self.selected_remote_playlist_tracks
        if kind == "local_playlist" and isinstance(self.selection.ref, str):
            pl = self.get_local_playlist(self.selection.ref)
            return list(pl.tracks) if pl else []
        return []

    def _run_bg(self, fn: Callable[[], Any], on_done: Callable[[Any, Exception | None], None]) -> None:
        def worker() -> None:
            result: Any = None
            err: Exception | None = None
            try:
                result = fn()
            except Exception as exc:
                err = exc
            GLib.idle_add(self._deliver_bg, on_done, result, err)

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _deliver_bg(
        on_done: Callable[[Any, Exception | None], None],
        result: Any,
        err: Exception | None,
    ) -> bool:
        on_done(result, err)
        return False

    # MARK: Server connection & configuration

    def update_server_config(self, config: ServerConfig) -> None:
        self.server_config = config
        self.client.update_config(config)
        self.proxy.update_config(config)
        self.artwork.update_config(config)
        self.artwork.clear_memory()
        try:
            self.config_store.save(config)
        except OSError as exc:
            self.show_toast(f"Failed to save settings: {exc}", is_error=True)

        # Clear cached server library views when changing server.
        self.all_tracks = []
        self.all_tracks_total = 0
        self.artists = []
        self.selected_artist = None
        self.artist_tracks = []
        self.albums = []
        self.selected_album = None
        self.album_tracks = []
        self.remote_playlists = []
        self.selected_remote_playlist_tracks = []
        self.connect_and_load()

    def connect_and_load(self, on_complete: Callable[[bool], None] | None = None) -> None:
        self.is_connecting = True
        self.connection_error = None
        self._emit("connection")

        def fetch() -> dict[str, Any]:
            cfg = self.client.fetch_config()
            stats = self.client.fetch_library_stats()
            playlists = self.client.fetch_playlists()
            outputs = self.client.fetch_outputs()
            p_state = self.client.fetch_player_state()
            queue = self.client.fetch_queue()
            return {
                "cfg": cfg,
                "stats": stats,
                "playlists": playlists,
                "outputs": tuple(outputs),
                "player": p_state,
                "queue": queue.items,
            }

        def done(res: Any, err: Exception | None) -> None:
            self.is_connecting = False
            if err is not None:
                self.is_connected = False
                self.connection_error = str(err)
                self._emit("connection")
                self._emit("content")
                self.show_toast(f"Could not connect: {err}", is_error=True)
                if on_complete:
                    on_complete(False)
                return

            self.own_tone_config = res["cfg"]
            self.library_stats = res["stats"]
            self.remote_playlists = res["playlists"]
            self.remote_outputs = res["outputs"]
            self.remote_player_state = res["player"]
            self.remote_queue = res["queue"]
            self._remote_state_timestamp = time.monotonic()
            self.is_connected = True
            self.connection_error = None
            self._emit("connection")
            self._emit("sidebar")
            self._emit("remote")
            self.load_selection()
            if on_complete:
                on_complete(True)

        self._run_bg(fetch, done)

    def refresh_library(self) -> None:
        self.all_tracks = []
        self.all_tracks_total = 0
        self.artists = []
        self.albums = []
        self.connect_and_load()

    def trigger_server_rescan(self) -> None:
        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Rescan failed: {err}", is_error=True)
            else:
                self.show_toast(f"Triggered library rescan on {self.server_display_name}")

        self._run_bg(self.client.rescan_library, done)

    # MARK: Navigation & library loading

    def set_selection(self, section: SidebarSection) -> None:
        if section == self.selection:
            return
        self.selection = section
        self._emit("sidebar")
        self.load_selection()

    def load_selection(self) -> None:
        if not self.is_connected:
            self._emit("content")
            return

        kind = self.selection.kind
        ref = self.selection.ref

        if kind == "local_playlist":
            self._emit("content")
            return

        if kind == "server_queue":
            self.refresh_remote_state()
            self._emit("content")
            return

        if kind == "all_tracks" and self.all_tracks:
            self._emit("content")
            return
        if kind == "artists" and self.artists:
            self._emit("content")
            return
        if kind == "albums" and self.albums:
            self._emit("content")
            return

        self.is_loading_content = True
        self._emit("content")

        def fetch() -> Any:
            if kind == "all_tracks":
                return self.client.fetch_music_tracks(limit=200, offset=0)
            if kind == "artists":
                artists = self.client.fetch_artists()
                first = artists[0] if artists else None
                tracks = self.client.fetch_artist_tracks(first.name) if first else []
                return (artists, first, tracks)
            if kind == "albums":
                return self.client.fetch_albums()
            if kind == "remote_playlist" and isinstance(ref, int):
                return self.client.fetch_playlist_tracks(ref)
            return None

        def done(res: Any, err: Exception | None) -> None:
            self.is_loading_content = False
            if err:
                self.show_toast(f"Load error: {err}", is_error=True)
                self._emit("content")
                return
            if kind == "all_tracks" and res is not None:
                items, total = res
                self.all_tracks = items
                self.all_tracks_total = total
            elif kind == "artists" and res is not None:
                artists, first, tracks = res
                self.artists = artists
                if self.selected_artist is None and first is not None:
                    self.selected_artist = first
                    self.artist_tracks = tracks
            elif kind == "albums" and res is not None:
                self.albums = res
            elif kind == "remote_playlist" and res is not None:
                self.selected_remote_playlist_tracks = res
            self._emit("content")

        self._run_bg(fetch, done)

    def load_more_all_tracks_if_needed(self) -> None:
        if self.is_loading_more_tracks or len(self.all_tracks) >= self.all_tracks_total:
            return
        if not self.is_connected:
            return
        self.is_loading_more_tracks = True
        offset = len(self.all_tracks)
        self._emit("all_tracks_more")

        def done(res: Any, err: Exception | None) -> None:
            self.is_loading_more_tracks = False
            if err:
                self.show_toast(f"Could not load more tracks: {err}", is_error=True)
                self._emit("all_tracks_more")
                return
            items, total = res
            existing = {t.id for t in self.all_tracks}
            self.all_tracks.extend(t for t in items if t.id not in existing)
            self.all_tracks_total = total
            self._emit("all_tracks_more")

        self._run_bg(lambda: self.client.fetch_music_tracks(limit=200, offset=offset), done)

    def select_artist(self, artist: Artist) -> None:
        self.selected_artist = artist
        self.artist_tracks = []
        self.is_loading_content = True
        self._emit("content")

        def done(res: Any, err: Exception | None) -> None:
            if self.selected_artist != artist:
                return
            self.is_loading_content = False
            if err:
                self.show_toast(f"Failed to load artist tracks: {err}", is_error=True)
            else:
                self.artist_tracks = res
            self._emit("content")

        self._run_bg(lambda: self.client.fetch_artist_tracks(artist.name), done)

    def select_album(self, album: Album | None) -> None:
        self.selected_album = album
        if album is None:
            self.album_tracks = []
            self._emit("content")
            return
        self.album_tracks = []
        self.is_loading_content = True
        self._emit("content")

        def done(res: Any, err: Exception | None) -> None:
            if self.selected_album != album:
                return
            self.is_loading_content = False
            if err:
                self.show_toast(f"Failed to load album tracks: {err}", is_error=True)
            else:
                self.album_tracks = res
            self._emit("content")

        self._run_bg(lambda: self.client.fetch_album_tracks(album.id), done)

    # MARK: Search (debounced 300ms)

    def set_search_text(self, text: str) -> None:
        if text == self.search_text:
            return
        self.search_text = text
        if self._search_source_id:
            GLib.source_remove(self._search_source_id)
            self._search_source_id = 0
        self._search_generation += 1
        trimmed = text.strip()
        if not trimmed:
            self.is_searching = False
            self.search_results = []
            self.search_albums = []
            self.search_artists = []
            self._emit("content")
            return
        gen = self._search_generation
        self._search_source_id = GLib.timeout_add(300, self._run_search, trimmed, gen)

    def _run_search(self, query: str, gen: int) -> bool:
        self._search_source_id = 0
        if not self.is_connected or gen != self._search_generation:
            return False
        self.is_searching = True
        self._emit("content")

        def done(res: Any, err: Exception | None) -> None:
            if gen != self._search_generation:
                return
            self.is_searching = False
            if err:
                self.show_toast(f"Search error: {err}", is_error=True)
            else:
                self.search_results = list(res.tracks)
                self.search_albums = list(res.albums)
                self.search_artists = list(res.artists)
            self._emit("content")

        self._run_bg(lambda: self.client.search(query, limit=200), done)
        return False

    # MARK: Playback target switching

    def set_playback_target(self, target: PlaybackTarget) -> None:
        if target == self.playback_target:
            return
        self.playback_target = target
        if target is PlaybackTarget.REMOTE:
            self._start_remote_polling()
            self.refresh_remote_state()
        else:
            self._stop_remote_polling()
        self._emit("playback")
        self._update_mpris()

    # MARK: Unified playback commands

    def play_track(self, track: Track, context: list[Track]) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            self.play_locally(track, context)
        else:
            self.play_on_server([track], context=context, clicked=track)

    def play_tracks(self, tracks: list[Track], shuffle: bool = False) -> None:
        if not tracks:
            return
        ordered = list(tracks)
        if self.playback_target is PlaybackTarget.LOCAL:
            if shuffle:
                random.shuffle(ordered)
            self.local_shuffle = shuffle
            self.play_locally(ordered[0], ordered)
        else:
            if shuffle:
                random.shuffle(ordered)

            def done(_res: Any, err: Exception | None) -> None:
                if err:
                    self.show_toast(f"Remote play failed: {err}", is_error=True)
                else:
                    self.refresh_remote_state()
                    self.show_toast(f"Playing {len(ordered)} track(s) on {self.server_display_name}")

            self._run_bg(
                lambda: self.client.remote_add_to_queue(
                    [t.uri for t in ordered], clear=True, start_playback=True, shuffle=shuffle
                ),
                done,
            )

    def play_next_on_active_target(self, track: Track) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            if self.local_queue_index is not None:
                insert_at = min(self.local_queue_index + 1, len(self.local_queue))
                self.local_queue.insert(insert_at, track)
            else:
                self.play_locally(track, [track])
            self.show_toast(f"Playing next: {track.display_title}")
        else:
            self.add_to_server_queue([track], start=False)

    def toggle_play_pause(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            if self.local_is_playing:
                self.player.pause()
                self.local_is_playing = False
            elif self.current_local_track is not None:
                self.player.play()
                self.local_is_playing = True
            else:
                tracks = self.displayed_tracks()
                if tracks:
                    self.play_locally(tracks[0], tracks)
                    return
            self._emit("playback")
            self._update_mpris()
        else:
            def done(_res: Any, err: Exception | None) -> None:
                if err:
                    self.show_toast(f"Remote toggle failed: {err}", is_error=True)
                else:
                    self.refresh_remote_state()

            self._run_bg(self.client.remote_toggle, done)

    def mpris_play(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            if self.current_local_track is not None:
                self.player.play()
                self.local_is_playing = True
                self._emit("playback")
                self._update_mpris()
        else:
            self._run_bg(self.client.remote_play, lambda _r, _e: self.refresh_remote_state())

    def mpris_pause(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            self.player.pause()
            self.local_is_playing = False
            self._emit("playback")
            self._update_mpris()
        else:
            self._run_bg(self.client.remote_pause, lambda _r, _e: self.refresh_remote_state())

    def _mpris_seek_delta(self, delta_sec: float) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            self.seek_to_seconds(self.progress_seconds + delta_sec)
        else:
            cur = self._interpolated_remote_progress()
            self.seek_to_seconds(cur + delta_sec)

    def next_track(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            self._advance_local(manual=True)
        else:
            self._run_bg(self.client.remote_next, lambda _r, _e: self.refresh_remote_state())

    def previous_track(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            if self.progress_seconds > 3.0:
                self.seek_to_seconds(0.0)
                return
            if not self.local_queue or self.local_queue_index is None:
                return
            if self.local_shuffle and self.local_shuffle_history:
                prev_idx = self.local_shuffle_history.pop()
                self._load_and_play_local(prev_idx, record_history=False)
                return
            prev_idx = (
                self.local_queue_index - 1
                if self.local_queue_index > 0
                else (len(self.local_queue) - 1 if self.local_repeat_mode is RepeatMode.ALL else 0)
            )
            self._load_and_play_local(prev_idx, record_history=False)
        else:
            self._run_bg(self.client.remote_previous, lambda _r, _e: self.refresh_remote_state())

    def seek_to_seconds(self, seconds: float) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            clamped = max(0.0, min(seconds, max(self.progress_duration, 0.1)))
            self.player.seek_seconds(clamped)
            self.progress_seconds = clamped
            self._emit_progress(clamped, max(self.progress_duration, 0.1))
            self._update_mpris()
        else:
            dur_ms = self.remote_player_state.item_length_ms if self.remote_player_state else 0
            target_ms = max(0, int(seconds * 1000))
            if dur_ms > 0:
                target_ms = min(target_ms, dur_ms)
            # Optimistic update so slider doesn't snap back before the next poll.
            if self.remote_player_state is not None:
                self.remote_player_state = PlayerState(
                    state=self.remote_player_state.state,
                    repeat_mode=self.remote_player_state.repeat_mode,
                    consume=self.remote_player_state.consume,
                    shuffle=self.remote_player_state.shuffle,
                    volume=self.remote_player_state.volume,
                    item_id=self.remote_player_state.item_id,
                    item_length_ms=self.remote_player_state.item_length_ms,
                    item_progress_ms=target_ms,
                )
                self._remote_state_timestamp = time.monotonic()
                self._emit_progress(target_ms / 1000.0, max(dur_ms / 1000.0, 0.1))

            self._run_bg(
                lambda: self.client.remote_seek(target_ms),
                lambda _r, _e: self.refresh_remote_state(),
            )

    def toggle_shuffle(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            self.local_shuffle = not self.local_shuffle
            if self.local_shuffle:
                self._refill_shuffle_pool()
            self._emit("playback")
            self._update_mpris()
        else:
            next_val = not (self.remote_player_state.shuffle if self.remote_player_state else False)
            self._run_bg(
                lambda: self.client.remote_set_shuffle(next_val),
                lambda _r, _e: self.refresh_remote_state(),
            )

    def cycle_repeat_mode(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            self.local_repeat_mode = self.local_repeat_mode.next
            self._emit("playback")
            self._update_mpris()
        else:
            raw = self.remote_player_state.repeat_mode if self.remote_player_state else "off"
            try:
                cur = RepeatMode(raw)
            except ValueError:
                cur = RepeatMode.OFF
            nxt = cur.next
            self._run_bg(
                lambda: self.client.remote_set_repeat(nxt),
                lambda _r, _e: self.refresh_remote_state(),
            )

    def set_volume(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if self.playback_target is PlaybackTarget.LOCAL:
            self.local_volume = clamped
            self.player.set_volume(clamped)
            self._emit("volume")
        else:
            # Debounce remote volume updates so slider drags don't flood OwnTone.
            self._pending_remote_volume = int(round(clamped * 100))
            if self._remote_vol_source_id:
                GLib.source_remove(self._remote_vol_source_id)
            self._remote_vol_source_id = GLib.timeout_add(120, self._flush_remote_volume)

    def _flush_remote_volume(self) -> bool:
        self._remote_vol_source_id = 0
        vol = self._pending_remote_volume
        self._pending_remote_volume = None
        if vol is None:
            return False
        self._run_bg(
            lambda: self.client.remote_set_volume(vol),
            lambda _r, _e: self.refresh_remote_state(),
        )
        return False

    # MARK: Local GStreamer playback internals

    def play_locally(self, track: Track, context: list[Track]) -> None:
        self.set_playback_target(PlaybackTarget.LOCAL)
        queue = list(context) if context else [track]
        self.local_queue = queue
        self.local_shuffle_history.clear()
        idx = next((i for i, t in enumerate(queue) if t.id == track.id), None)
        if idx is None:
            self.local_queue.insert(0, track)
            idx = 0
        self._refill_shuffle_pool(exclude=idx)
        self._load_and_play_local(idx, record_history=False)

    def _refill_shuffle_pool(self, exclude: int | None = None) -> None:
        pool = [i for i in range(len(self.local_queue)) if i != exclude]
        random.shuffle(pool)
        self.local_shuffle_unplayed = pool

    def _load_and_play_local(self, index: int, record_history: bool = True) -> None:
        if not (0 <= index < len(self.local_queue)):
            return
        if record_history and self.local_queue_index is not None:
            self.local_shuffle_history.append(self.local_queue_index)
            if len(self.local_shuffle_history) > 200:
                self.local_shuffle_history.pop(0)
        self.local_queue_index = index
        track = self.local_queue[index]
        self.progress_seconds = 0.0
        self.progress_duration = max(track.length_ms / 1000.0, 0.1)

        url = self.proxy.playable_url(track)
        if not url:
            self.show_toast(f"Unable to build stream URL for {track.display_title}", is_error=True)
            return

        self.player.set_uri(url, autoplay=True)
        self.local_is_playing = True
        self._emit("playback")
        self._emit_progress(0.0, self.progress_duration)
        self._update_mpris()

    def _advance_local(self, manual: bool) -> None:
        if not self.local_queue or self.local_queue_index is None:
            self.local_is_playing = False
            self._emit("playback")
            return
        if not manual and self.local_repeat_mode is RepeatMode.SINGLE:
            self.seek_to_seconds(0.0)
            self.player.play()
            self.local_is_playing = True
            self._emit("playback")
            return
        if self.local_shuffle and len(self.local_queue) > 1:
            if not self.local_shuffle_unplayed:
                if self.local_repeat_mode is RepeatMode.ALL or manual:
                    self._refill_shuffle_pool(exclude=self.local_queue_index)
                else:
                    self.player.pause()
                    self.local_is_playing = False
                    self._emit("playback")
                    self._update_mpris()
                    return
            next_idx = self.local_shuffle_unplayed.pop()
            self._load_and_play_local(next_idx, record_history=True)
            return
        nxt = self.local_queue_index + 1
        if nxt < len(self.local_queue):
            self._load_and_play_local(nxt, record_history=True)
        elif self.local_repeat_mode is RepeatMode.ALL:
            self._load_and_play_local(0, record_history=True)
        else:
            self.player.pause()
            self.local_is_playing = False
            self._emit("playback")
            self._update_mpris()

    def _on_local_eos(self) -> None:
        self._advance_local(manual=False)

    def _on_local_error(self, message: str) -> None:
        self.local_is_playing = False
        self._emit("playback")
        self._update_mpris()
        self.show_toast(f"Playback failed: {message}", is_error=True)

    def _on_local_state_change(self, playing: bool) -> None:
        if self.local_is_playing != playing:
            self.local_is_playing = playing
            self._emit("playback")
            self._update_mpris()

    def _interpolated_remote_progress(self) -> float:
        ps = self.remote_player_state
        if ps is None:
            return 0.0
        base = ps.item_progress_ms / 1000.0
        if ps.is_playing and self._remote_state_timestamp > 0:
            base += max(0.0, time.monotonic() - self._remote_state_timestamp)
        dur = ps.item_length_ms / 1000.0
        if dur > 0:
            return min(base, dur)
        return base

    def _sync_progress_timer(self) -> None:
        should_run = (
            self.local_is_playing
            if self.playback_target is PlaybackTarget.LOCAL
            else bool(self.remote_player_state and self.remote_player_state.is_playing)
        )
        if should_run and not self._progress_source_id:
            self._progress_source_id = GLib.timeout_add(500, self._tick_progress)
        elif not should_run and self._progress_source_id:
            GLib.source_remove(self._progress_source_id)
            self._progress_source_id = 0

    def _tick_progress(self) -> bool:
        if self.playback_target is PlaybackTarget.LOCAL:
            if not self.local_is_playing:
                self._progress_source_id = 0
                return False
            pos = self.player.position_seconds()
            dur = self.player.duration_seconds()
            changed = False
            if pos is not None and abs(pos - self.progress_seconds) >= 0.25:
                self.progress_seconds = pos
                changed = True
            if dur is not None and dur > 0 and abs(dur - self.progress_duration) >= 0.25:
                self.progress_duration = dur
                changed = True
            if changed:
                self._emit_progress(self.progress_seconds, max(self.progress_duration, 0.1))
        else:
            ps = self.remote_player_state
            if ps is None or not ps.is_playing:
                self._progress_source_id = 0
                return False
            cur = self._interpolated_remote_progress()
            dur = max(ps.item_length_ms / 1000.0, 0.1)
            self._emit_progress(cur, dur)
        return True

    def _update_mpris(self) -> None:
        if self.playback_target is PlaybackTarget.LOCAL:
            track = self.current_local_track
            status = "Playing" if self.local_is_playing else ("Paused" if track else "Stopped")
            self.mpris.update(
                status=status,
                title=track.display_title if track else None,
                artist=track.artist if track else None,
                album=track.album if track else None,
                track_id=track.id if track else 0,
                duration_sec=self.progress_duration,
                position_sec=self.progress_seconds,
                art_url=self.server_config.resolved_artwork_url(track.artwork_url) if track else None,
                volume=self.local_volume,
                shuffle=self.local_shuffle,
                repeat_mode=self.local_repeat_mode.value,
            )
        else:
            ps = self.remote_player_state
            item = self.current_remote_queue_item
            status = "Playing" if (ps and ps.is_playing) else ("Paused" if item else "Stopped")
            self.mpris.update(
                status=status,
                title=item.display_title if item else None,
                artist=item.artist if item else None,
                album=item.album if item else None,
                track_id=item.id if item else 0,
                duration_sec=(ps.item_length_ms / 1000.0) if ps else 0.0,
                position_sec=self._interpolated_remote_progress(),
                art_url=self.server_config.resolved_artwork_url(item.artwork_url) if item else None,
                volume=(ps.volume / 100.0) if ps else 1.0,
                shuffle=ps.shuffle if ps else False,
                repeat_mode=ps.repeat_mode if ps else "off",
            )

    # MARK: Remote server polling & actions

    def _start_remote_polling(self) -> None:
        self._stop_remote_polling()
        self._remote_poll_source_id = GLib.timeout_add(1500, self._poll_remote_tick)

    def _stop_remote_polling(self) -> None:
        if self._remote_poll_source_id:
            GLib.source_remove(self._remote_poll_source_id)
            self._remote_poll_source_id = 0

    def _poll_remote_tick(self) -> bool:
        if self.playback_target is not PlaybackTarget.REMOTE:
            self._remote_poll_source_id = 0
            return False
        self.refresh_remote_state()
        return True

    def refresh_remote_state(self) -> None:
        if not self.is_connected:
            return

        def fetch() -> tuple[PlayerState, tuple[QueueItem, ...], tuple[AudioOutput, ...]]:
            ps = self.client.fetch_player_state()
            qr = self.client.fetch_queue()
            outs = tuple(self.client.fetch_outputs())
            return ps, qr.items, outs

        def done(res: Any, err: Exception | None) -> None:
            if err is not None:
                return
            ps, items, outs = res
            self._remote_state_timestamp = time.monotonic()
            changed = False
            if self.remote_player_state != ps:
                self.remote_player_state = ps
                changed = True
            if self.remote_queue != items:
                self.remote_queue = items
                changed = True
                self._emit("sidebar")
            if self.remote_outputs != outs:
                self.remote_outputs = outs
                changed = True
            if changed:
                self._emit("remote")
                self._emit("playback")
                self._update_mpris()
                if self.playback_target is PlaybackTarget.REMOTE:
                    self._emit_progress(
                        ps.item_progress_ms / 1000.0,
                        max(ps.item_length_ms / 1000.0, 0.1),
                    )

        self._run_bg(fetch, done)

    def play_on_server(
        self,
        tracks: list[Track],
        context: list[Track] | None = None,
        clicked: Track | None = None,
    ) -> None:
        if context is not None and clicked is not None:
            idx = next((i for i, t in enumerate(context) if t.id == clicked.id), None)
            queue_source = context[idx:] if idx is not None else tracks
        else:
            queue_source = tracks

        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Remote play failed: {err}", is_error=True)
            else:
                self.set_playback_target(PlaybackTarget.REMOTE)
                self.refresh_remote_state()
                self.show_toast(f"Playing on {self.server_display_name}")

        self._run_bg(
            lambda: self.client.remote_add_to_queue(
                [t.uri for t in queue_source], clear=True, start_playback=True
            ),
            done,
        )

    def add_to_server_queue(self, tracks: list[Track], start: bool = False) -> None:
        if not tracks:
            return

        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Queue failed: {err}", is_error=True)
            else:
                self.refresh_remote_state()
                self.show_toast(f"Added {len(tracks)} track(s) to server queue")

        self._run_bg(
            lambda: self.client.remote_add_to_queue([t.uri for t in tracks], clear=False, start_playback=start),
            done,
        )

    def queue_remote_playlist_on_server(self, playlist: RemotePlaylist) -> None:
        def work() -> int:
            tracks = self.client.fetch_playlist_tracks(playlist.id)
            self.client.remote_add_to_queue([t.uri for t in tracks], clear=False, start_playback=False)
            return len(tracks)

        def done(count: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Queue failed: {err}", is_error=True)
            else:
                self.refresh_remote_state()
                self.show_toast(f"Queued {count} track(s) from '{playlist.name}'")

        self._run_bg(work, done)

    def play_remote_queue_item(self, item: QueueItem) -> None:
        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Failed to play queue item: {err}", is_error=True)
            else:
                self.set_playback_target(PlaybackTarget.REMOTE)
                self.refresh_remote_state()

        self._run_bg(lambda: self.client.remote_play_queue_item(item.id), done)

    def remove_remote_queue_item(self, item: QueueItem) -> None:
        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Remove failed: {err}", is_error=True)
            else:
                self.refresh_remote_state()

        self._run_bg(lambda: self.client.remote_remove_queue_item(item.id), done)

    def clear_remote_queue(self) -> None:
        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Clear queue failed: {err}", is_error=True)
            else:
                self.refresh_remote_state()
                self.show_toast("Server queue cleared")

        self._run_bg(self.client.remote_clear_queue, done)

    def toggle_remote_output(self, output: AudioOutput) -> None:
        ids = [o.id for o in self.remote_outputs if o.selected]
        if output.selected:
            ids = [oid for oid in ids if oid != output.id]
        else:
            ids.append(output.id)

        def done(_res: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Output switch failed: {err}", is_error=True)
            else:
                self.refresh_remote_state()

        self._run_bg(lambda: self.client.remote_set_outputs(ids), done)

    # MARK: Local & remote playlists

    def _persist_local_playlists(self) -> None:
        try:
            self.playlist_store.save(self.local_playlists)
        except OSError as exc:
            self.show_toast(f"Failed to save playlists: {exc}", is_error=True)

    def create_local_playlist(self, name: str, tracks: list[Track] | None = None) -> LocalPlaylist:
        trimmed = name.strip() or "New Playlist"
        pl = LocalPlaylist(name=trimmed, tracks=list(tracks or []))
        self.local_playlists.append(pl)
        self._persist_local_playlists()
        self._emit("sidebar")
        self.show_toast(f"Created local playlist '{pl.name}'")
        return pl

    def create_remote_playlist(
        self,
        name: str,
        tracks: list[Track],
        on_complete: Callable[[bool], None] | None = None,
    ) -> None:
        def work() -> list[RemotePlaylist]:
            self.client.remote_create_playlist_from_tracks(name, tracks)
            return self.client.fetch_playlists()

        def done(playlists: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(str(err), is_error=True)
                if on_complete:
                    on_complete(False)
            else:
                self.remote_playlists = playlists
                self._emit("sidebar")
                self.refresh_remote_state()
                self.show_toast(f"Created remote playlist '{name}' on {self.server_display_name}")
                if on_complete:
                    on_complete(True)

        self._run_bg(work, done)

    def rename_local_playlist(self, playlist_id: str, new_name: str) -> None:
        pl = self.get_local_playlist(playlist_id)
        trimmed = new_name.strip()
        if pl is None or not trimmed:
            return
        pl.name = trimmed
        pl.updated_at = now_iso()
        self._persist_local_playlists()
        self._emit("sidebar")
        self._emit("content")

    def delete_local_playlist(self, playlist_id: str) -> None:
        self.local_playlists = [pl for pl in self.local_playlists if pl.id != playlist_id]
        self._persist_local_playlists()
        if self.selection.kind == "local_playlist" and self.selection.ref == playlist_id:
            self.selection = SidebarSection.all_tracks()
            self.load_selection()
        self._emit("sidebar")
        self._emit("content")

    def add_tracks_to_local_playlist(self, playlist_id: str, tracks: list[Track]) -> None:
        pl = self.get_local_playlist(playlist_id)
        if pl is None:
            return
        existing = {t.id for t in pl.tracks}
        to_add = [t for t in tracks if t.id not in existing]
        if not to_add:
            self.show_toast(f"Already in '{pl.name}'")
            return
        pl.tracks.extend(to_add)
        pl.updated_at = now_iso()
        self._persist_local_playlists()
        self._emit("sidebar")
        self._emit("content")
        self.show_toast(f"Added {len(to_add)} track(s) to '{pl.name}'")

    def remove_track_from_local_playlist(self, playlist_id: str, track_id: int) -> None:
        pl = self.get_local_playlist(playlist_id)
        if pl is None:
            return
        pl.tracks = [t for t in pl.tracks if t.id != track_id]
        pl.updated_at = now_iso()
        self._persist_local_playlists()
        self._emit("sidebar")
        self._emit("content")

    def save_remote_playlist_locally(self, playlist: RemotePlaylist) -> None:
        def done(tracks: Any, err: Exception | None) -> None:
            if err:
                self.show_toast(f"Failed to copy playlist: {err}", is_error=True)
            else:
                self.create_local_playlist(playlist.name, tracks)

        self._run_bg(lambda: self.client.fetch_playlist_tracks(playlist.id), done)

    def save_remote_queue_locally(self, name: str) -> None:
        converted = [item.to_track() for item in self.remote_queue]
        if not converted:
            self.show_toast("Server queue is empty", is_error=True)
            return
        self.create_local_playlist(name, converted)

    def stream_url_for_track(self, track: Track) -> str | None:
        if track.is_remote_url_stream and track.path:
            return track.path
        return self.server_config.daap_stream_url(track)

    # MARK: Shutdown

    def shutdown(self) -> None:
        if self._progress_source_id:
            GLib.source_remove(self._progress_source_id)
            self._progress_source_id = 0
        if self._search_source_id:
            GLib.source_remove(self._search_source_id)
            self._search_source_id = 0
        if self._remote_vol_source_id:
            GLib.source_remove(self._remote_vol_source_id)
            self._remote_vol_source_id = 0
        self._stop_remote_polling()
        self.player.shutdown()
        self.mpris.shutdown()
        self.proxy.stop()
        self.artwork.shutdown()
