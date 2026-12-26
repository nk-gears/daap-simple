"""Loopback HTTP proxy rewriting OwnTone's application/x-dmap-tagged MIME type.

Uses ThreadingHTTPServer so each stream/HEAD/range request executes on its own
thread without blocking unrelated requests or deadlocking on client cancel.
"""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .models import ServerConfig, Track

_ITEM_PATH_RE = re.compile(r"^/item/(\d+)\.([a-zA-Z0-9]+)$")

MIME_MAP = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "mp4": "audio/mp4",
    "alac": "audio/mp4",
    "aac": "audio/aac",
    "flac": "audio/flac",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "opus": "audio/ogg",
    "aiff": "audio/aiff",
    "aif": "audio/aiff",
}


def mime_type_for_ext(ext: str) -> str:
    return MIME_MAP.get(ext.lower().lstrip("."), "audio/mpeg")


class _LoopbackProxyServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, proxy: "AudioStreamProxy") -> None:
        self.proxy = proxy
        super().__init__(("127.0.0.1", 0), _ProxyHandler)


class _ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_HEAD(self) -> None:
        self._handle(is_head=True)

    def do_GET(self) -> None:
        self._handle(is_head=False)

    def _send_plain(self, status: int, message: str) -> None:
        body = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _handle(self, is_head: bool) -> None:
        parsed_path = urlparse(self.path).path
        match = _ITEM_PATH_RE.match(parsed_path)
        if not match:
            self._send_plain(404, "Not found")
            return

        item_id, ext = match.group(1), match.group(2).lower()
        mime = mime_type_for_ext(ext)

        proxy: AudioStreamProxy = self.server.proxy  # type: ignore[attr-defined]
        cfg = proxy.current_config()
        base = cfg.base_url
        if not base:
            self._send_plain(502, "Invalid server configuration")
            return

        upstream_url = f"{base}/databases/1/items/{item_id}.{ext}"
        headers: dict[str, str] = {}
        if cfg.password:
            creds = f"{cfg.username or 'admin'}:{cfg.password}".encode("utf-8")
            headers["Authorization"] = f"Basic {base64.b64encode(creds).decode('ascii')}"

        # OwnTone rejects HEAD on some endpoints, so handle HEAD via GET Range: bytes=0-0.
        if is_head:
            headers["Range"] = "bytes=0-0"
        else:
            req_range = self.headers.get("Range")
            if req_range:
                headers["Range"] = req_range

        req = Request(upstream_url, headers=headers, method="GET")

        try:
            resp = urlopen(req, timeout=20.0)
        except HTTPError as exc:
            self._send_plain(exc.code, exc.reason or f"Upstream HTTP {exc.code}")
            return
        except (URLError, TimeoutError, OSError) as exc:
            self._send_plain(502, f"Upstream error: {exc}")
            return

        with resp:
            status = getattr(resp, "status", 200)
            content_range = resp.headers.get("Content-Range")
            content_length = resp.headers.get("Content-Length")

            if is_head and status in (200, 206):
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Accept-Ranges", "bytes")
                if content_range and "/" in content_range:
                    total = content_range.rsplit("/", 1)[-1].strip()
                    if total and total != "*":
                        self.send_header("Content-Length", total)
                elif content_length:
                    self.send_header("Content-Length", content_length)
                self.send_header("Connection", "close")
                self.end_headers()
                return

            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            if content_length:
                self.send_header("Content-Length", content_length)
            if content_range:
                self.send_header("Content-Range", content_range)
            self.send_header("Connection", "close")
            self.end_headers()

            if is_head:
                return

            try:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError, OSError):
                return


class AudioStreamProxy:
    """Manages the local loopback HTTP proxy for GStreamer playback."""

    def __init__(self, config: ServerConfig) -> None:
        self._lock = threading.Lock()
        self._config = config
        self._server: _LoopbackProxyServer | None = None
        self._thread: threading.Thread | None = None
        self.start()

    def update_config(self, config: ServerConfig) -> None:
        with self._lock:
            self._config = config

    def current_config(self) -> ServerConfig:
        with self._lock:
            return self._config

    @property
    def port(self) -> int:
        with self._lock:
            if self._server is None:
                return 0
            return int(self._server.server_address[1])

    def start(self) -> None:
        with self._lock:
            if self._server is not None:
                return
            server = _LoopbackProxyServer(self)
            thread = threading.Thread(
                target=server.serve_forever,
                name="daapsimple-stream-proxy",
                daemon=True,
            )
            thread.start()
            self._server = server
            self._thread = thread

    def stop(self) -> None:
        with self._lock:
            server = self._server
            self._server = None
            self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()

    def playable_url(self, track: Track) -> str | None:
        if track.is_remote_url_stream and track.path:
            return track.path
        active_port = self.port
        if active_port > 0:
            return f"http://127.0.0.1:{active_port}/item/{track.id}.{track.file_extension}"
        return self.current_config().daap_stream_url(track)
