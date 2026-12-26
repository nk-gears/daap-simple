"""Bounded async artwork cache backed by GET requests (OwnTone rejects HEAD)."""

from __future__ import annotations

import base64
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import threading
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib  # noqa: E402

from .models import ServerConfig
from .playlist_store import xdg_cache_dir


class ArtworkCache:
    """Thread-safe bounded LRU texture + disk cache for album/track artwork."""

    def __init__(
        self,
        config: ServerConfig,
        max_memory_items: int = 64,
        max_disk_bytes: int = 24 * 1024 * 1024,
        cache_dir: Path | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._config = config
        self._max_memory_items = max_memory_items
        self._max_disk_bytes = max_disk_bytes
        self._cache_dir = cache_dir or (xdg_cache_dir() / "artwork")
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._mem: OrderedDict[tuple[str, int], Gdk.Texture | None] = OrderedDict()
        self._inflight: dict[str, list[tuple[int, Callable[[Gdk.Texture | None], None]]]] = {}
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="artwork")

    def update_config(self, config: ServerConfig) -> None:
        with self._lock:
            self._config = config

    def clear_memory(self) -> None:
        with self._lock:
            self._mem.clear()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _disk_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return self._cache_dir / digest

    def load(
        self,
        url: str | None,
        size: int,
        callback: Callable[[Gdk.Texture | None], None],
    ) -> None:
        if not url:
            callback(None)
            return

        key = (url, size)
        with self._lock:
            if key in self._mem:
                self._mem.move_to_end(key)
                tex = self._mem[key]
                callback(tex)
                return
            if url in self._inflight:
                self._inflight[url].append((size, callback))
                return
            self._inflight[url] = [(size, callback)]

        self._executor.submit(self._fetch_worker, url)

    def _fetch_worker(self, url: str) -> None:
        raw: bytes | None = None
        disk_path = self._disk_path(url)
        if disk_path.exists():
            try:
                raw = disk_path.read_bytes()
            except OSError:
                raw = None

        if raw is None:
            with self._lock:
                cfg = self._config
            headers: dict[str, str] = {}
            if cfg.password and cfg.base_url and url.startswith(cfg.base_url):
                creds = f"{cfg.username or 'admin'}:{cfg.password}".encode("utf-8")
                headers["Authorization"] = f"Basic {base64.b64encode(creds).decode('ascii')}"
            req = Request(url, headers=headers, method="GET")
            try:
                with urlopen(req, timeout=10.0) as resp:
                    if getattr(resp, "status", 200) == 200:
                        data = resp.read()
                        if data:
                            raw = data
                            try:
                                disk_path.write_bytes(data)
                                self._prune_disk_cache()
                            except OSError:
                                pass
            except (HTTPError, URLError, TimeoutError, OSError):
                raw = None

        GLib.idle_add(self._deliver_on_main, url, raw)

    def _deliver_on_main(self, url: str, raw: bytes | None) -> bool:
        with self._lock:
            waiters = self._inflight.pop(url, [])

        if not waiters:
            return False

        # Decode once per requested size.
        textures: dict[int, Gdk.Texture | None] = {}
        for size, cb in waiters:
            if size not in textures:
                textures[size] = self._decode_texture(raw, size) if raw else None
            tex = textures[size]
            with self._lock:
                key = (url, size)
                self._mem[key] = tex
                self._mem.move_to_end(key)
                while len(self._mem) > self._max_memory_items:
                    self._mem.popitem(last=False)
            cb(tex)
        return False

    @staticmethod
    def _decode_texture(raw: bytes, size: int) -> Gdk.Texture | None:
        try:
            loader = GdkPixbuf.PixbufLoader()
            loader.write(raw)
            loader.close()
            pb = loader.get_pixbuf()
            if pb is None:
                return None
            # Scale proportionally to exact target size to save GPU/RAM memory.
            w, h = pb.get_width(), pb.get_height()
            if w > 0 and h > 0 and (w > size or h > size):
                scale = max(size / w, size / h)
                nw = max(1, int(round(w * scale)))
                nh = max(1, int(round(h * scale)))
                pb = pb.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
            if pb is None:
                return None
            return Gdk.Texture.new_for_pixbuf(pb)
        except Exception:
            return None

    def _prune_disk_cache(self) -> None:
        try:
            entries = [p for p in self._cache_dir.iterdir() if p.is_file()]
            total = sum(p.stat().st_size for p in entries)
            if total <= self._max_disk_bytes:
                return
            entries.sort(key=lambda p: p.stat().st_mtime)
            for p in entries:
                if total <= self._max_disk_bytes:
                    break
                sz = p.stat().st_size
                try:
                    p.unlink()
                    total -= sz
                except OSError:
                    pass
        except OSError:
            pass
