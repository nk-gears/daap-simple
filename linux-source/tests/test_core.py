"""Unit & integration tests for DaapSimple Linux core modules."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from daap_simple.audio_proxy import AudioStreamProxy, mime_type_for_ext
from daap_simple.models import (
    LocalPlaylist,
    QueueItem,
    ServerConfig,
    Track,
    format_bytes,
    format_milliseconds,
)
from daap_simple.owntone_client import (
    ModifyingPlaylistsDisabledError,
    OwnToneClient,
    OwnToneError,
)
from daap_simple.playlist_store import ConfigStore, LocalPlaylistStore


class MockOwnToneHandler(BaseHTTPRequestHandler):
    requests_log: list[tuple[str, str, dict[str, str]]] = []
    allow_modify_playlists = True
    initial_queue_uris: list[str] = ["library:track:999"]
    force_save_status: int | None = None

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: object) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_HEAD(self) -> None:
        # Mimic OwnTone rejecting HEAD with 400.
        self.send_response(400)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        self.requests_log.append(("GET", self.path, {k.lower(): v for k, v in self.headers.items()}))

        if parsed.path == "/databases/1/items/3772.mp3":
            payload = b"ID3" + b"\x00" * 100
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng[6:].split("-", 1)
                start = int(spec[0] or 0)
                end = int(spec[1]) if spec[1] else len(payload) - 1
                end = min(end, len(payload) - 1)
                chunk = payload[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", "application/x-dmap-tagged")
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-dmap-tagged")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if parsed.path == "/databases/1/items/99999.mp3":
            self.send_response(404)
            self.end_headers()
            return

        if parsed.path == "/api/config":
            self._send_json(
                200,
                {
                    "library_name": "TestBerry",
                    "version": "29.2",
                    "allow_modifying_stored_playlists": self.allow_modify_playlists,
                    "websocket_port": 3688,
                },
            )
            return

        if parsed.path == "/api/queue":
            items = [
                {
                    "id": i + 1,
                    "position": i,
                    "track_id": 900 + i,
                    "title": f"Queued {i}",
                    "artist": "Artist",
                    "album": "Album",
                    "length_ms": 120000,
                    "uri": uri,
                }
                for i, uri in enumerate(self.initial_queue_uris)
            ]
            self._send_json(200, {"version": 1, "count": len(items), "items": items})
            return

        if parsed.path == "/api/search":
            offset = int((qs.get("offset") or ["0"])[0])
            limit = int((qs.get("limit") or ["10"])[0])
            expr = (qs.get("expression") or [""])[0]
            if "artist is" in expr:
                # Simulate 2-page artist results (total 3, max 2 per request).
                all_items = [
                    {
                        "id": idx + 1,
                        "title": f"Song {idx + 1}",
                        "artist": "Asha",
                        "album": "Hits",
                        "length_ms": 180000,
                        "uri": f"library:track:{idx + 1}",
                    }
                    for idx in range(3)
                ]
                page = all_items[offset : offset + min(limit, 2)]
                self._send_json(
                    200,
                    {"tracks": {"items": page, "total": 3, "offset": offset, "limit": limit}},
                )
                return
            self._send_json(
                200,
                {
                    "tracks": {
                        "items": [
                            {
                                "id": 10,
                                "title": "Hello%20World",
                                "artist": "Tester",
                                "album": "Demo",
                                "length_ms": 200000,
                                "type": "mp3",
                                "bitrate": 320,
                                "uri": "library:track:10",
                                "artwork_url": "./artwork/group/42",
                            }
                        ],
                        "total": 1,
                        "offset": offset,
                        "limit": limit,
                    }
                },
            )
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        self.requests_log.append(("POST", self.path, {k.lower(): v for k, v in self.headers.items()}))
        if parsed.path == "/api/queue/save" and self.force_save_status:
            self._send_json(self.force_save_status, {"error": "forbidden"})
            return
        self._send_json(200, {})

    def do_PUT(self) -> None:
        self.requests_log.append(("PUT", self.path, {k.lower(): v for k, v in self.headers.items()}))
        self._send_json(200, {})


class ModelsAndConfigTests(unittest.TestCase):
    def test_server_config_preserves_https(self) -> None:
        cfg = ServerConfig.from_dict({"host": "https://music.example.com/", "port": 8443})
        self.assertEqual(cfg.base_url, "https://music.example.com:8443")

    def test_server_config_normalizes_artwork_url(self) -> None:
        cfg = ServerConfig(host="192.168.1.13", port=3689)
        self.assertEqual(
            cfg.resolved_artwork_url("./artwork/group/222"),
            "http://192.168.1.13:3689/artwork/group/222",
        )
        self.assertEqual(
            cfg.resolved_artwork_url("https://cdn.example.com/art.jpg"),
            "https://cdn.example.com/art.jpg",
        )
        self.assertIsNone(cfg.resolved_artwork_url("   "))

    def test_server_config_invalid_port(self) -> None:
        self.assertIsNone(ServerConfig(host="127.0.0.1", port=0).base_url)
        self.assertIsNone(ServerConfig(host="127.0.0.1", port=70000).base_url)

    def test_track_helpers(self) -> None:
        t = Track.from_dict(
            {
                "id": 7,
                "title": "My%20Song",
                "artist": "Artist",
                "album": "Album",
                "length_ms": 125000,
                "type": "alac",
                "bitrate": 900,
                "uri": "library:track:7",
            }
        )
        self.assertEqual(t.display_title, "My Song")
        self.assertEqual(t.file_extension, "m4a")
        self.assertEqual(t.duration_formatted, "2:05")
        self.assertEqual(t.format_badge, "ALAC 900k")
        self.assertEqual(Track.from_dict(t.to_dict()), t)

    def test_queue_item_to_track(self) -> None:
        qi = QueueItem.from_dict(
            {
                "id": 99,
                "position": 0,
                "track_id": 42,
                "title": "Test",
                "artist": "A",
                "album": "B",
                "length_ms": 5000,
                "uri": "library:track:42",
                "artwork_url": "",
            }
        )
        tr = qi.to_track()
        self.assertEqual(tr.id, 42)
        self.assertIsNone(tr.artwork_url)

    def test_formatters(self) -> None:
        self.assertEqual(format_milliseconds(0), "0:00")
        self.assertEqual(format_milliseconds(3_661_000), "1:01:01")
        self.assertEqual(format_bytes(500), "500 B")
        self.assertEqual(format_bytes(2_500_000), "2.5 MB")

    def test_mime_types(self) -> None:
        self.assertEqual(mime_type_for_ext("mp3"), "audio/mpeg")
        self.assertEqual(mime_type_for_ext("alac"), "audio/mp4")
        self.assertEqual(mime_type_for_ext("flac"), "audio/flac")
        self.assertEqual(mime_type_for_ext("opus"), "audio/ogg")


class PlaylistAndConfigStoreTests(unittest.TestCase):
    def test_config_store_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(Path(tmp) / "config.json")
            cfg = ServerConfig(host="music.local", port=3689, password="secret", use_https=True, username="alice")
            store.save(cfg)
            self.assertEqual(store.load(), cfg)

    def test_playlist_store_roundtrip_and_macos_compat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "playlists.json"
            macos_json = [
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "name": "Mac Favorites",
                    "createdAt": "2026-12-01T10:00:00Z",
                    "updatedAt": "2026-12-02T10:00:00Z",
                    "tracks": [
                        {
                            "id": 1,
                            "title": "Track One",
                            "artist": "Artist A",
                            "album": "Album A",
                            "length_ms": 180000,
                            "type": "mp3",
                            "path": "/music/Artist A/Track One.mp3",
                            "uri": "library:track:1",
                        }
                    ],
                }
            ]
            path.write_text(json.dumps(macos_json), encoding="utf-8")
            store = LocalPlaylistStore(path)
            loaded = store.load()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].name, "Mac Favorites")
            self.assertEqual(loaded[0].tracks[0].path, "/music/Artist A/Track One.mp3")

            store.save(loaded)
            reloaded = store.load()
            self.assertEqual(reloaded[0].name, "Mac Favorites")
            self.assertEqual(len(reloaded[0].tracks), 1)

    def test_corrupt_playlists_backed_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "playlists.json"
            path.write_text("{corrupt json", encoding="utf-8")
            store = LocalPlaylistStore(path)
            loaded = store.load()
            self.assertEqual(loaded, [])
            self.assertIsNotNone(store.last_load_warning)
            backups = list(Path(tmp).glob("playlists.json.corrupt-*"))
            self.assertEqual(len(backups), 1)

    def test_m3u_export_modes(self) -> None:
        t_file = Track(
            id=5,
            title="Song",
            artist="Singer",
            album="LP",
            length_ms=95000,
            uri="library:track:5",
            type="mp3",
            path="/music/Singer/Song.mp3",
        )
        t_url = Track(
            id=6,
            title="Radio",
            artist="FM",
            album="Stream",
            length_ms=0,
            uri="library:track:6",
            data_kind="url",
            path="https://stream.example.com/live.mp3",
        )
        pl = LocalPlaylist(name="Mix", tracks=[t_file, t_url])
        cfg = ServerConfig(host="192.168.1.13", port=3689)

        paths_m3u = LocalPlaylistStore.generate_m3u(pl, server_paths=True, server_config=cfg)
        self.assertIn("/music/Singer/Song.mp3", paths_m3u)
        self.assertIn("#EXTINF:95,Singer - Song", paths_m3u)

        urls_m3u = LocalPlaylistStore.generate_m3u(pl, server_paths=False, server_config=cfg)
        self.assertIn("http://192.168.1.13:3689/databases/1/items/5.mp3", urls_m3u)
        self.assertIn("https://stream.example.com/live.mp3", urls_m3u)


class MockServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockOwnToneHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.config = ServerConfig(host="127.0.0.1", port=cls.port)
        cls.proxy = AudioStreamProxy(cls.config)
        cls.client = OwnToneClient(cls.config, timeout=5.0)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proxy.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        MockOwnToneHandler.requests_log = []
        MockOwnToneHandler.allow_modify_playlists = True
        MockOwnToneHandler.initial_queue_uris = ["library:track:999"]
        MockOwnToneHandler.force_save_status = None

    def test_proxy_rewrites_mime_and_handles_head_via_range(self) -> None:
        req = Request(f"http://127.0.0.1:{self.proxy.port}/item/3772.mp3", method="HEAD")
        with urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "audio/mpeg")
            self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
            self.assertEqual(resp.headers.get("Content-Length"), "103")
        self.assertTrue(
            any(m == "GET" and hdrs.get("range") == "bytes=0-0" for m, p, hdrs in MockOwnToneHandler.requests_log)
        )

    def test_proxy_forwards_range_206(self) -> None:
        req = Request(
            f"http://127.0.0.1:{self.proxy.port}/item/3772.mp3",
            headers={"Range": "bytes=0-9"},
            method="GET",
        )
        with urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 206)
            self.assertEqual(resp.headers.get("Content-Type"), "audio/mpeg")
            self.assertEqual(resp.headers.get("Content-Range"), "bytes 0-9/103")
            self.assertEqual(len(resp.read()), 10)

    def test_proxy_preserves_404_on_head(self) -> None:
        req = Request(f"http://127.0.0.1:{self.proxy.port}/item/99999.mp3", method="HEAD")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 404)

    def test_proxy_rejects_invalid_path(self) -> None:
        req = Request(f"http://127.0.0.1:{self.proxy.port}/item/notanid.mp3", method="GET")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 404)

    def test_proxy_direct_url_for_url_stream_track(self) -> None:
        tr = Track(
            id=1,
            title="Live",
            artist="Radio",
            album="Web",
            length_ms=0,
            uri="library:track:1",
            data_kind="url",
            path="https://stream.example.com/radio.mp3",
        )
        self.assertEqual(self.proxy.playable_url(tr), "https://stream.example.com/radio.mp3")

    def test_client_music_tracks_uses_search_expression(self) -> None:
        items, total = self.client.fetch_music_tracks(limit=50, offset=0)
        self.assertEqual(total, 1)
        self.assertEqual(items[0].display_title, "Hello World")
        self.assertTrue(
            any("expression=media_kind+is+music" in p for _m, p, _h in MockOwnToneHandler.requests_log)
        )

    def test_client_artist_tracks_paginates(self) -> None:
        tracks = self.client.fetch_artist_tracks("Asha")
        self.assertEqual(len(tracks), 3)

    def test_client_chunks_large_queue_add(self) -> None:
        uris = [f"library:track:{i}" for i in range(320)]
        self.client.remote_add_to_queue(uris, clear=True, start_playback=True)
        adds = [p for m, p, _h in MockOwnToneHandler.requests_log if m == "POST" and p.startswith("/api/queue/items/add")]
        self.assertEqual(len(adds), 3)
        self.assertIn("clear=true", adds[0])
        self.assertIn("playback=start", adds[0])
        self.assertIn("clear=false", adds[1])
        self.assertNotIn("playback=start", adds[1])

    def test_client_create_remote_playlist_restores_queue(self) -> None:
        tr = Track(id=10, title="New", artist="A", album="B", length_ms=1000, uri="library:track:10")
        self.client.remote_create_playlist_from_tracks("Roadtrip", [tr])
        post_paths = [p for m, p, _h in MockOwnToneHandler.requests_log if m == "POST"]
        self.assertEqual(len(post_paths), 3)
        self.assertIn("library%3Atrack%3A10", post_paths[0])
        self.assertTrue(post_paths[1].startswith("/api/queue/save?name=Roadtrip"))
        self.assertIn("library%3Atrack%3A999", post_paths[2])

    def test_client_create_remote_playlist_empty_fails_before_config(self) -> None:
        with self.assertRaises(OwnToneError):
            self.client.remote_create_playlist_from_tracks("Empty", [])
        self.assertEqual(MockOwnToneHandler.requests_log, [])

    def test_client_modifying_disabled_raises_specific_error(self) -> None:
        MockOwnToneHandler.force_save_status = 403
        with self.assertRaises(ModifyingPlaylistsDisabledError):
            self.client.remote_save_queue_as_playlist("Test")


if __name__ == "__main__":
    unittest.main()
