"""Data models, server configuration, and formatting helpers for DaapSimple."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
from typing import Any
from urllib.parse import quote, unquote, urlparse
import uuid


class PlaybackTarget(str, Enum):
    LOCAL = "local"
    REMOTE = "remote"

    @property
    def label(self) -> str:
        return "This Computer" if self is PlaybackTarget.LOCAL else "Server"

    @property
    def icon_name(self) -> str:
        return "computer-symbolic" if self is PlaybackTarget.LOCAL else "audio-speakers-symbolic"


class RepeatMode(str, Enum):
    OFF = "off"
    ALL = "all"
    SINGLE = "single"

    @property
    def next(self) -> "RepeatMode":
        if self is RepeatMode.OFF:
            return RepeatMode.ALL
        if self is RepeatMode.ALL:
            return RepeatMode.SINGLE
        return RepeatMode.OFF

    @property
    def icon_name(self) -> str:
        if self is RepeatMode.SINGLE:
            return "media-playlist-repeat-song-symbolic"
        return "media-playlist-repeat-symbolic"


def format_milliseconds(ms: int | float) -> str:
    if not ms or ms <= 0:
        return "0:00"
    total_seconds = int(ms) // 1000
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def format_bytes(num_bytes: int) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1000.0
    return f"{value:.1f} TB"


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class ServerConfig:
    host: str = "192.168.1.13"
    port: int = 3689
    password: str = ""
    use_https: bool = False
    username: str = "admin"

    @classmethod
    def default(cls) -> "ServerConfig":
        return cls()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ServerConfig":
        raw_host = str(data.get("host", "192.168.1.13")).strip()
        use_https = bool(data.get("use_https", False))
        if raw_host.lower().startswith("https://"):
            use_https = True
        try:
            port = int(data.get("port", 3689))
        except (TypeError, ValueError):
            port = 3689
        return cls(
            host=raw_host,
            port=port,
            password=str(data.get("password", "")),
            use_https=use_https,
            username=str(data.get("username", "admin") or "admin"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "password": self.password,
            "use_https": self.use_https,
            "username": self.username,
        }

    @property
    def scheme(self) -> str:
        trimmed = self.host.strip().lower()
        if trimmed.startswith("https://") or self.use_https:
            return "https"
        return "http"

    @property
    def clean_host(self) -> str:
        trimmed = self.host.strip()
        if trimmed.lower().startswith("http://"):
            trimmed = trimmed[7:]
        elif trimmed.lower().startswith("https://"):
            trimmed = trimmed[8:]
        trimmed = trimmed.rstrip("/")
        if "/" in trimmed:
            trimmed = trimmed.split("/", 1)[0]
        return trimmed

    @property
    def base_url(self) -> str | None:
        host = self.clean_host
        if not host or not (1 <= self.port <= 65535):
            return None
        return f"{self.scheme}://{host}:{self.port}"

    def resolved_artwork_url(self, raw: str | None) -> str | None:
        if not raw:
            return None
        cleaned = raw.strip()
        if not cleaned:
            return None
        if cleaned.startswith("http://") or cleaned.startswith("https://"):
            return cleaned
        base = self.base_url
        if not base:
            return None
        if cleaned.startswith("./"):
            cleaned = cleaned[2:]
        cleaned = cleaned.lstrip("/")
        if not cleaned:
            return None
        return f"{base}/{quote(cleaned, safe='/:?=&%')}"

    def daap_stream_url(self, track: "Track") -> str | None:
        base = self.base_url
        if not base:
            return None
        return f"{base}/databases/1/items/{track.id}.{track.file_extension}"


@dataclass(frozen=True)
class OwnToneConfig:
    library_name: str = "OwnTone"
    version: str = "unknown"
    allow_modifying_stored_playlists: bool = False
    websocket_port: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OwnToneConfig":
        ws = data.get("websocket_port")
        return cls(
            library_name=str(data.get("library_name") or "OwnTone"),
            version=str(data.get("version") or "unknown"),
            allow_modifying_stored_playlists=bool(data.get("allow_modifying_stored_playlists", False)),
            websocket_port=int(ws) if ws is not None else None,
        )


@dataclass(frozen=True)
class LibraryStats:
    songs: int = 0
    artists: int = 0
    albums: int = 0
    db_playtime: int | None = None
    file_size: int | None = None
    updating: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LibraryStats":
        return cls(
            songs=int(data.get("songs") or 0),
            artists=int(data.get("artists") or 0),
            albums=int(data.get("albums") or 0),
            db_playtime=int(data["db_playtime"]) if data.get("db_playtime") is not None else None,
            file_size=int(data["file_size"]) if data.get("file_size") is not None else None,
            updating=bool(data.get("updating", False)),
        )


_KNOWN_EXTS = {"mp3", "m4a", "mp4", "aac", "alac", "flac", "wav", "ogg", "opus", "aiff", "aif"}


@dataclass(frozen=True)
class Track:
    id: int
    title: str
    artist: str
    album: str
    length_ms: int
    uri: str
    album_id: str | None = None
    album_artist: str | None = None
    genre: str | None = None
    year: int | None = None
    track_number: int | None = None
    disc_number: int | None = None
    type: str | None = None
    samplerate: int | None = None
    bitrate: int | None = None
    channels: int | None = None
    media_kind: str | None = None
    data_kind: str | None = None
    path: str | None = None
    artwork_url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Track":
        track_id = int(data.get("id") or 0)
        raw_art = data.get("artwork_url")
        art = str(raw_art).strip() if raw_art else None
        return cls(
            id=track_id,
            title=str(data.get("title") or "Untitled"),
            artist=str(data.get("artist") or "Unknown artist"),
            album=str(data.get("album") or "Unknown album"),
            length_ms=int(data.get("length_ms") or 0),
            uri=str(data.get("uri") or f"library:track:{track_id}"),
            album_id=str(data["album_id"]) if data.get("album_id") is not None else None,
            album_artist=str(data["album_artist"]) if data.get("album_artist") is not None else None,
            genre=str(data["genre"]) if data.get("genre") is not None else None,
            year=int(data["year"]) if data.get("year") is not None else None,
            track_number=int(data["track_number"]) if data.get("track_number") is not None else None,
            disc_number=int(data["disc_number"]) if data.get("disc_number") is not None else None,
            type=str(data["type"]) if data.get("type") is not None else None,
            samplerate=int(data["samplerate"]) if data.get("samplerate") is not None else None,
            bitrate=int(data["bitrate"]) if data.get("bitrate") is not None else None,
            channels=int(data["channels"]) if data.get("channels") is not None else None,
            media_kind=str(data["media_kind"]) if data.get("media_kind") is not None else None,
            data_kind=str(data["data_kind"]) if data.get("data_kind") is not None else None,
            path=str(data["path"]) if data.get("path") is not None else None,
            artwork_url=art or None,
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "artist": self.artist,
            "album": self.album,
            "length_ms": self.length_ms,
            "uri": self.uri,
        }
        for key in (
            "album_id",
            "album_artist",
            "genre",
            "year",
            "track_number",
            "disc_number",
            "type",
            "samplerate",
            "bitrate",
            "channels",
            "media_kind",
            "data_kind",
            "path",
            "artwork_url",
        ):
            val = getattr(self, key)
            if val is not None:
                d[key] = val
        return d

    @property
    def display_title(self) -> str:
        decoded = unquote(self.title)
        return decoded if decoded else f"Track {self.id}"

    @property
    def is_remote_url_stream(self) -> bool:
        if self.data_kind != "url" or not self.path:
            return False
        lower = self.path.lower()
        return lower.startswith("http://") or lower.startswith("https://")

    @property
    def file_extension(self) -> str:
        raw = (self.type or "").strip().lower()
        if raw == "alac":
            return "m4a"
        if raw in _KNOWN_EXTS:
            return raw
        if self.path:
            parsed_path = urlparse(self.path).path if "://" in self.path else self.path
            _, ext = os.path.splitext(parsed_path)
            ext = ext.lstrip(".").lower()
            if ext:
                return ext
        return "mp3"

    @property
    def duration_formatted(self) -> str:
        return format_milliseconds(self.length_ms)

    @property
    def format_badge(self) -> str:
        ext = (self.type or ("url" if self.is_remote_url_stream else "audio")).upper()
        if self.data_kind == "url":
            return f"{ext} · URL"
        if self.bitrate and self.bitrate > 0:
            return f"{ext} {self.bitrate}k"
        return ext


@dataclass(frozen=True)
class Artist:
    id: str
    name: str
    album_count: int = 0
    track_count: int = 0
    length_ms: int = 0
    uri: str = ""
    artwork_url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Artist":
        aid = str(data.get("id") or "")
        return cls(
            id=aid,
            name=str(data.get("name") or "Unknown artist"),
            album_count=int(data.get("album_count") or 0),
            track_count=int(data.get("track_count") or 0),
            length_ms=int(data.get("length_ms") or 0),
            uri=str(data.get("uri") or f"library:artist:{aid}"),
            artwork_url=str(data["artwork_url"]).strip() if data.get("artwork_url") else None,
        )


@dataclass(frozen=True)
class Album:
    id: str
    name: str
    artist: str
    artist_id: str | None = None
    track_count: int = 0
    length_ms: int = 0
    year: int | None = None
    uri: str = ""
    artwork_url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Album":
        aid = str(data.get("id") or "")
        return cls(
            id=aid,
            name=str(data.get("name") or "Unknown album"),
            artist=str(data.get("artist") or "Unknown artist"),
            artist_id=str(data["artist_id"]) if data.get("artist_id") is not None else None,
            track_count=int(data.get("track_count") or 0),
            length_ms=int(data.get("length_ms") or 0),
            year=int(data["year"]) if data.get("year") is not None else None,
            uri=str(data.get("uri") or f"library:album:{aid}"),
            artwork_url=str(data["artwork_url"]).strip() if data.get("artwork_url") else None,
        )


@dataclass(frozen=True)
class RemotePlaylist:
    id: int
    name: str
    path: str | None = None
    type: str = "plain"
    smart_playlist: bool = False
    item_count: int = 0
    uri: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RemotePlaylist":
        pid = int(data.get("id") or 0)
        return cls(
            id=pid,
            name=str(data.get("name") or f"Playlist {pid}"),
            path=str(data["path"]) if data.get("path") is not None else None,
            type=str(data.get("type") or "plain"),
            smart_playlist=bool(data.get("smart_playlist", False)),
            item_count=int(data.get("item_count") or 0),
            uri=str(data.get("uri") or f"library:playlist:{pid}"),
        )


@dataclass
class LocalPlaylist:
    name: str
    tracks: list[Track] = field(default_factory=list)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @property
    def total_length_ms(self) -> int:
        return sum(t.length_ms for t in self.tracks)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LocalPlaylist":
        raw_tracks = data.get("tracks") or []
        return cls(
            id=str(data.get("id") or uuid.uuid4()),
            name=str(data.get("name") or "Untitled Playlist"),
            tracks=[Track.from_dict(t) for t in raw_tracks if isinstance(t, dict)],
            created_at=str(data.get("created_at") or data.get("createdAt") or now_iso()),
            updated_at=str(data.get("updated_at") or data.get("updatedAt") or now_iso()),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "tracks": [t.to_dict() for t in self.tracks],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class QueueItem:
    id: int
    position: int
    title: str
    artist: str
    album: str
    length_ms: int
    uri: str
    track_id: int | None = None
    artwork_url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QueueItem":
        raw_art = data.get("artwork_url")
        art = str(raw_art).strip() if raw_art else None
        return cls(
            id=int(data.get("id") or 0),
            position=int(data.get("position") or 0),
            track_id=int(data["track_id"]) if data.get("track_id") is not None else None,
            title=str(data.get("title") or "Untitled"),
            artist=str(data.get("artist") or "Unknown artist"),
            album=str(data.get("album") or "Unknown album"),
            length_ms=int(data.get("length_ms") or 0),
            artwork_url=art or None,
            uri=str(data.get("uri") or ""),
        )

    @property
    def display_title(self) -> str:
        return unquote(self.title)

    def to_track(self) -> Track:
        return Track(
            id=self.track_id if self.track_id is not None else self.id,
            title=self.title,
            artist=self.artist,
            album=self.album,
            length_ms=self.length_ms,
            uri=self.uri or f"library:track:{self.track_id or self.id}",
            artwork_url=self.artwork_url,
        )


@dataclass(frozen=True)
class QueueResponse:
    version: int
    count: int
    items: tuple[QueueItem, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QueueResponse":
        raw_items = data.get("items") or []
        return cls(
            version=int(data.get("version") or 0),
            count=int(data.get("count") or len(raw_items)),
            items=tuple(QueueItem.from_dict(i) for i in raw_items if isinstance(i, dict)),
        )


@dataclass(frozen=True)
class PlayerState:
    state: str = "stop"
    repeat_mode: str = "off"
    consume: bool = False
    shuffle: bool = False
    volume: int = 100
    item_id: int = 0
    item_length_ms: int = 0
    item_progress_ms: int = 0

    @property
    def is_playing(self) -> bool:
        return self.state == "play"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PlayerState":
        return cls(
            state=str(data.get("state") or "stop"),
            repeat_mode=str(data.get("repeat") or "off"),
            consume=bool(data.get("consume", False)),
            shuffle=bool(data.get("shuffle", False)),
            volume=int(data.get("volume") if data.get("volume") is not None else 100),
            item_id=int(data.get("item_id") or 0),
            item_length_ms=int(data.get("item_length_ms") or 0),
            item_progress_ms=int(data.get("item_progress_ms") or 0),
        )


@dataclass(frozen=True)
class AudioOutput:
    id: str
    name: str
    type: str
    selected: bool
    volume: int
    format: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AudioOutput":
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or "Output"),
            type=str(data.get("type") or ""),
            selected=bool(data.get("selected", False)),
            volume=int(data.get("volume") if data.get("volume") is not None else 0),
            format=str(data["format"]) if data.get("format") is not None else None,
        )


@dataclass(frozen=True)
class SearchResponse:
    tracks: tuple[Track, ...] = ()
    artists: tuple[Artist, ...] = ()
    albums: tuple[Album, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SearchResponse":
        t_items = (data.get("tracks") or {}).get("items") or []
        ar_items = (data.get("artists") or {}).get("items") or []
        al_items = (data.get("albums") or {}).get("items") or []
        return cls(
            tracks=tuple(Track.from_dict(x) for x in t_items if isinstance(x, dict)),
            artists=tuple(Artist.from_dict(x) for x in ar_items if isinstance(x, dict)),
            albums=tuple(Album.from_dict(x) for x in al_items if isinstance(x, dict)),
        )


@dataclass(frozen=True)
class SidebarSection:
    kind: str  # all_tracks | artists | albums | server_queue | remote_playlist | local_playlist
    ref: int | str | None = None

    @classmethod
    def all_tracks(cls) -> "SidebarSection":
        return cls("all_tracks")

    @classmethod
    def artists(cls) -> "SidebarSection":
        return cls("artists")

    @classmethod
    def albums(cls) -> "SidebarSection":
        return cls("albums")

    @classmethod
    def server_queue(cls) -> "SidebarSection":
        return cls("server_queue")

    @classmethod
    def remote_playlist(cls, playlist_id: int) -> "SidebarSection":
        return cls("remote_playlist", playlist_id)

    @classmethod
    def local_playlist(cls, playlist_id: str) -> "SidebarSection":
        return cls("local_playlist", playlist_id)
