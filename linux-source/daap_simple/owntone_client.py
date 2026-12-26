"""OwnTone / forked-daapd JSON API client using Python stdlib only."""

from __future__ import annotations

import base64
import json
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from .models import (
    Album,
    Artist,
    AudioOutput,
    LibraryStats,
    OwnToneConfig,
    PlayerState,
    QueueResponse,
    RemotePlaylist,
    RepeatMode,
    SearchResponse,
    ServerConfig,
    Track,
)


class OwnToneError(Exception):
    """Error raised when communicating with or parsing OwnTone."""


class ModifyingPlaylistsDisabledError(OwnToneError):
    def __init__(self) -> None:
        super().__init__(
            "This OwnTone server has allow_modifying_stored_playlists = false in owntone.conf. "
            "Save as a local playlist or export M3U instead."
        )


class OwnToneClient:
    """Thread-safe OwnTone JSON API client preserving OwnTone 29.2 quirks."""

    def __init__(self, config: ServerConfig, timeout: float = 12.0) -> None:
        self._lock = threading.Lock()
        self._config = config
        self._timeout = timeout

    def update_config(self, config: ServerConfig) -> None:
        with self._lock:
            self._config = config

    def get_config(self) -> ServerConfig:
        with self._lock:
            return self._config

    def _request_bytes(
        self,
        method: str = "GET",
        path: str = "",
        query: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> bytes:
        cfg = self.get_config()
        base = cfg.base_url
        if not base:
            raise OwnToneError("Invalid server host or port.")

        url = f"{base}/{path.lstrip('/')}"
        if query:
            url = f"{url}?{urlencode(query)}"

        headers: dict[str, str] = {"Accept": "application/json"}
        if cfg.password:
            creds = f"{cfg.username or 'admin'}:{cfg.password}".encode("utf-8")
            headers["Authorization"] = f"Basic {base64.b64encode(creds).decode('ascii')}"

        data: bytes | None = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=self._timeout) as resp:
                return resp.read()
        except HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                body = ""
            if exc.code in (403, 405) and path.rstrip("/") == "api/queue/save":
                raise ModifyingPlaylistsDisabledError() from exc
            if body:
                raise OwnToneError(f"Server returned HTTP {exc.code}: {body[:180]}") from exc
            raise OwnToneError(f"Server returned HTTP {exc.code}.") from exc
        except URLError as exc:
            raise OwnToneError(f"Connection failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise OwnToneError("Request timed out.") from exc
        except OSError as exc:
            raise OwnToneError(f"Network error: {exc}") from exc

    def _get_json(self, path: str, query: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = self._request_bytes("GET", path, query=query)
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise OwnToneError(f"Failed to parse server response: {exc}") from exc
        if not isinstance(parsed, dict):
            raise OwnToneError("Unexpected JSON response format from server.")
        return parsed

    # MARK: Server info & stats

    def fetch_config(self) -> OwnToneConfig:
        return OwnToneConfig.from_dict(self._get_json("api/config"))

    def fetch_library_stats(self) -> LibraryStats:
        return LibraryStats.from_dict(self._get_json("api/library"))

    def rescan_library(self) -> None:
        self._request_bytes("PUT", "api/update")

    # MARK: Library browsing (with OwnTone 29.2 workarounds)

    def fetch_playlists(self) -> list[RemotePlaylist]:
        data = self._get_json("api/library/playlists")
        items = data.get("items") or []
        return [RemotePlaylist.from_dict(x) for x in items if isinstance(x, dict)]

    def fetch_playlist_tracks(self, playlist_id: int) -> list[Track]:
        results: list[Track] = []
        offset = 0
        limit = 200
        while True:
            data = self._get_json(
                f"api/library/playlists/{playlist_id}/tracks",
                {"limit": limit, "offset": offset},
            )
            page_items = [Track.from_dict(x) for x in (data.get("items") or []) if isinstance(x, dict)]
            results.extend(page_items)
            total = data.get("total")
            total_int = int(total) if total is not None else len(results)
            if not page_items or len(results) >= total_int:
                break
            offset += len(page_items)
        return results

    def fetch_artists(self) -> list[Artist]:
        results: list[Artist] = []
        offset = 0
        limit = 250
        while True:
            data = self._get_json("api/library/artists", {"limit": limit, "offset": offset})
            page_items = [Artist.from_dict(x) for x in (data.get("items") or []) if isinstance(x, dict)]
            results.extend(page_items)
            total = data.get("total")
            total_int = int(total) if total is not None else len(results)
            if not page_items or len(results) >= total_int:
                break
            offset += len(page_items)
        return results

    def fetch_artist_albums(self, artist_id: str) -> list[Album]:
        data = self._get_json(f"api/library/artists/{quote(str(artist_id), safe='')}/albums")
        return [Album.from_dict(x) for x in (data.get("items") or []) if isinstance(x, dict)]

    def fetch_artist_tracks(self, artist_name: str) -> list[Track]:
        # OwnTone 29.2 returns 400 for GET /api/library/artists/{id}/tracks; use /api/search expression.
        escaped = artist_name.replace("\\", "\\\\").replace('"', '\\"')
        expr = f'album_artist is "{escaped}" or artist is "{escaped}"'
        results: list[Track] = []
        offset = 0
        limit = 250
        while True:
            data = self._get_json(
                "api/search",
                {"type": "track", "expression": expr, "limit": limit, "offset": offset},
            )
            tracks_section = data.get("tracks") or {}
            page_items = [Track.from_dict(x) for x in (tracks_section.get("items") or []) if isinstance(x, dict)]
            results.extend(page_items)
            total = tracks_section.get("total")
            total_int = int(total) if total is not None else len(results)
            if not page_items or len(results) >= total_int:
                break
            offset += len(page_items)
        return results

    def fetch_albums(self) -> list[Album]:
        results: list[Album] = []
        offset = 0
        limit = 250
        while True:
            data = self._get_json("api/library/albums", {"limit": limit, "offset": offset})
            page_items = [Album.from_dict(x) for x in (data.get("items") or []) if isinstance(x, dict)]
            results.extend(page_items)
            total = data.get("total")
            total_int = int(total) if total is not None else len(results)
            if not page_items or len(results) >= total_int:
                break
            offset += len(page_items)
        return results

    def fetch_album_tracks(self, album_id: str) -> list[Track]:
        data = self._get_json(f"api/library/albums/{quote(str(album_id), safe='')}/tracks")
        return [Track.from_dict(x) for x in (data.get("items") or []) if isinstance(x, dict)]

    def fetch_music_tracks(self, limit: int = 200, offset: int = 0) -> tuple[list[Track], int]:
        # OwnTone 29.2 returns 400 for GET /api/library/tracks; use /api/search expression.
        data = self._get_json(
            "api/search",
            {
                "type": "track",
                "expression": "media_kind is music",
                "limit": limit,
                "offset": offset,
            },
        )
        tracks_section = data.get("tracks") or {}
        items = [Track.from_dict(x) for x in (tracks_section.get("items") or []) if isinstance(x, dict)]
        total = int(tracks_section["total"]) if tracks_section.get("total") is not None else len(items)
        return items, total

    def search(self, query: str, limit: int = 200) -> SearchResponse:
        data = self._get_json(
            "api/search",
            {"query": query, "type": "track,album,artist", "limit": limit},
        )
        return SearchResponse.from_dict(data)

    # MARK: Remote player & queue control

    def fetch_player_state(self) -> PlayerState:
        return PlayerState.from_dict(self._get_json("api/player"))

    def fetch_queue(self) -> QueueResponse:
        return QueueResponse.from_dict(self._get_json("api/queue"))

    def fetch_outputs(self) -> list[AudioOutput]:
        data = self._get_json("api/outputs")
        return [AudioOutput.from_dict(x) for x in (data.get("outputs") or []) if isinstance(x, dict)]

    def remote_play(self) -> None:
        self._request_bytes("PUT", "api/player/play")

    def remote_pause(self) -> None:
        self._request_bytes("PUT", "api/player/pause")

    def remote_toggle(self) -> None:
        self._request_bytes("PUT", "api/player/toggle")

    def remote_stop(self) -> None:
        self._request_bytes("PUT", "api/player/stop")

    def remote_next(self) -> None:
        self._request_bytes("PUT", "api/player/next")

    def remote_previous(self) -> None:
        self._request_bytes("PUT", "api/player/previous")

    def remote_seek(self, position_ms: int) -> None:
        self._request_bytes("PUT", "api/player/seek", {"position_ms": max(0, int(position_ms))})

    def remote_set_volume(self, volume: int) -> None:
        clamped = max(0, min(100, int(volume)))
        self._request_bytes("PUT", "api/player/volume", {"volume": clamped})

    def remote_set_shuffle(self, enabled: bool) -> None:
        self._request_bytes("PUT", "api/player/shuffle", {"state": "true" if enabled else "false"})

    def remote_set_repeat(self, mode: RepeatMode) -> None:
        self._request_bytes("PUT", "api/player/repeat", {"state": mode.value})

    def remote_add_to_queue(
        self,
        uris: list[str],
        clear: bool = False,
        start_playback: bool = False,
        shuffle: bool = False,
    ) -> None:
        if not uris:
            if clear:
                self.remote_clear_queue()
            return
        # Chunk large queues to avoid hitting URL length limits on OwnTone HTTP parser.
        chunk_size = 150
        for idx in range(0, len(uris), chunk_size):
            chunk = uris[idx : idx + chunk_size]
            query: dict[str, Any] = {
                "uris": ",".join(chunk),
                "clear": "true" if (clear and idx == 0) else "false",
            }
            if start_playback and idx == 0:
                query["playback"] = "start"
            if shuffle and idx == 0:
                query["shuffle"] = "true"
            self._request_bytes("POST", "api/queue/items/add", query)

    def remote_clear_queue(self) -> None:
        self._request_bytes("PUT", "api/queue/clear")

    def remote_remove_queue_item(self, item_id: int) -> None:
        self._request_bytes("DELETE", f"api/queue/items/{item_id}")

    def remote_play_queue_item(self, item_id: int) -> None:
        self._request_bytes("PUT", "api/player/play", {"item_id": item_id})

    def remote_set_outputs(self, selected_ids: list[str]) -> None:
        self._request_bytes("PUT", "api/outputs/set", json_body={"outputs": selected_ids})

    def remote_save_queue_as_playlist(self, name: str) -> None:
        trimmed = name.strip()
        if not trimmed:
            raise OwnToneError("Playlist name cannot be empty.")
        self._request_bytes("POST", "api/queue/save", {"name": trimmed})

    def remote_create_playlist_from_tracks(self, name: str, tracks: list[Track]) -> None:
        """Create a stored playlist on OwnTone via POST /api/queue/save, restoring the prior queue."""
        trimmed = name.strip()
        if not trimmed:
            raise OwnToneError("Playlist name cannot be empty.")
        uris = [t.uri for t in tracks if t.uri]
        if not uris:
            raise OwnToneError("Add at least one track before saving a remote playlist.")

        server_cfg = self.fetch_config()
        if not server_cfg.allow_modifying_stored_playlists:
            raise ModifyingPlaylistsDisabledError()

        # Snapshot existing queue so saving a new playlist doesn't silently wipe it.
        prev_queue_uris: list[str] = []
        try:
            prev_queue = self.fetch_queue()
            prev_queue_uris = [item.uri for item in prev_queue.items if item.uri]
        except OwnToneError:
            prev_queue_uris = []

        try:
            self.remote_add_to_queue(uris, clear=True, start_playback=False)
            self.remote_save_queue_as_playlist(trimmed)
        finally:
            try:
                if prev_queue_uris:
                    self.remote_add_to_queue(prev_queue_uris, clear=True, start_playback=False)
                else:
                    self.remote_clear_queue()
            except OwnToneError:
                pass
