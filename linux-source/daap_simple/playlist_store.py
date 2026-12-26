"""XDG JSON persistence for config & local playlists, plus M3U export."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile

from .models import LocalPlaylist, ServerConfig


def xdg_config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "daap-simple-linux"


def xdg_data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "daap-simple-linux"


def xdg_cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "daap-simple-linux"


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (xdg_config_dir() / "config.json")

    def load(self) -> ServerConfig:
        if not self.path.exists():
            return ServerConfig.default()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return ServerConfig.from_dict(raw)
        except Exception:
            pass
        return ServerConfig.default()

    def save(self, config: ServerConfig) -> None:
        _atomic_write_json(self.path, config.to_dict())


class LocalPlaylistStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (xdg_data_dir() / "playlists.json")
        self.last_load_warning: str | None = None

    def load(self) -> list[LocalPlaylist]:
        self.last_load_warning = None
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("Expected JSON list of playlists")
            return [LocalPlaylist.from_dict(item) for item in raw if isinstance(item, dict)]
        except Exception as exc:
            # Back up corrupted file instead of silently wiping it on next save.
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup = self.path.with_name(f"{self.path.name}.corrupt-{stamp}")
            try:
                shutil.copy2(self.path, backup)
                self.last_load_warning = (
                    f"Corrupt playlists.json backed up to {backup.name}: {exc}"
                )
            except OSError:
                self.last_load_warning = f"Failed to load playlists.json: {exc}"
            return []

    def save(self, playlists: list[LocalPlaylist]) -> None:
        _atomic_write_json(self.path, [pl.to_dict() for pl in playlists])

    @staticmethod
    def generate_m3u(
        playlist: LocalPlaylist,
        server_paths: bool = True,
        server_config: ServerConfig | None = None,
    ) -> str:
        lines = ["#EXTM3U", f"#PLAYLIST:{playlist.name}"]
        for track in playlist.tracks:
            secs = max(0, track.length_ms // 1000)
            lines.append(f"#EXTINF:{secs},{track.artist} - {track.display_title}")
            if server_paths:
                lines.append(track.path if track.path else track.uri)
            else:
                if track.is_remote_url_stream and track.path:
                    lines.append(track.path)
                elif server_config is not None:
                    url = server_config.daap_stream_url(track)
                    if url:
                        lines.append(url)
        return "\n".join(lines) + "\n"
