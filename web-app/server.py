#!/usr/bin/env python3
"""
DaapSimple Web App Server (Python 3 stdlib, zero external dependencies).
- Serves iOS 9/10 (ES5) static web client from ./public
- Proxies /api/* and /artwork/* to OwnTone (eliminating CORS issues)
- Proxies /stream/<id>.<ext> -> /databases/1/items/<id>.<ext> while handling
  HEAD requests, Range/206 seeking, and rewriting application/x-dmap-tagged
  to proper audio MIME types for Safari HTML5 <audio> on iPad 2/3/4.
- Stores shared custom playlists in /data/playlists.json (configurable via DATA_DIR).
"""

import json
import mimetypes
import os
import posixpath
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from mutagen.flac import FLAC, Picture as FlacPicture
    from mutagen.id3 import (
        APIC,
        COMM,
        ID3,
        ID3NoHeaderError,
        POPM,
        TALB,
        TCOM,
        TCON,
        TDRC,
        TIT2,
        TPE1,
        TPE2,
        TPOS,
        TRCK,
        USLT,
    )
    from mutagen.mp4 import MP4, MP4Cover
    HAS_MUTAGEN = True
except Exception:
    HAS_MUTAGEN = False

OWNTONE_URL = os.environ.get("OWNTONE_URL", "http://127.0.0.1:3689").rstrip("/")
LISTEN_HOST = os.environ.get("LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("PORT", "3690"))
PUBLIC_DIR = os.environ.get(
    "PUBLIC_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "public"),
)
DATA_DIR = os.environ.get(
    "DATA_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
)
PLAYLISTS_FILE = os.path.join(DATA_DIR, "playlists.json")
CHUNK_SIZE = 65536
_playlists_lock = threading.Lock()

AUDIO_MIME = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".alac": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
}

STATIC_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


def load_playlists():
    with _playlists_lock:
        if not os.path.exists(PLAYLISTS_FILE):
            return []
        try:
            with open(PLAYLISTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []


def save_playlists(items):
    with _playlists_lock:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = PLAYLISTS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        os.replace(tmp, PLAYLISTS_FILE)


def guess_audio_mime(filename):
    _, ext = os.path.splitext(filename.lower())
    return AUDIO_MIME.get(ext, "audio/mpeg")


def is_safe_subpath(base, target):
    base_real = os.path.realpath(base)
    target_real = os.path.realpath(target)
    return target_real == base_real or target_real.startswith(base_real + os.sep)


class DaapWebHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        # Keep container logs concise
        if os.environ.get("DEBUG_LOGS"):
            super().log_message(format, *args)

    def send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_text(self, code, text, content_type="text/plain; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def read_request_body(self):
        length = self.headers.get("Content-Length")
        if not length:
            return None
        try:
            n = int(length)
        except ValueError:
            return None
        if n <= 0 or n > 5 * 1024 * 1024:
            return None
        return self.rfile.read(n)

    def do_HEAD(self):
        self.route_request(is_head=True)

    def do_GET(self):
        self.route_request(is_head=False)

    def do_POST(self):
        self.route_request(is_head=False)

    def do_PUT(self):
        self.route_request(is_head=False)

    def do_DELETE(self):
        self.route_request(is_head=False)

    def route_request(self, is_head=False):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path == "/health":
            self.send_json(200, {"ok": True, "owntone": OWNTONE_URL})
            return

        if path.startswith("/api/"):
            self.proxy_api(self.path)
            return

        if path.startswith("/artwork/"):
            self.proxy_artwork(self.path, is_head=is_head)
            return

        if path.startswith("/stream/"):
            self.proxy_stream(path[len("/stream/"):], parsed.query, is_head=is_head)
            return

        if path == "/client-log":
            qs = urllib.parse.parse_qs(parsed.query)
            msg = (qs.get("m", [""])[0] or "")[:500]
            ua = (self.headers.get("User-Agent") or "")[:120]
            print("[client] %s ip=%s msg=%s ua=%s" % (self.command, self.client_address[0], msg, ua), flush=True)
            self.send_json(200, {"ok": True})
            return

        if path == "/stream-url":
            self.proxy_external_stream(parsed.query, is_head=is_head)
            return

        if path == "/web-playlists" or path.startswith("/web-playlists/"):
            self.handle_web_playlists(path, parsed.query)
            return

        self.serve_static(path, is_head=is_head)

    # --- OwnTone API proxy ---
    def proxy_api(self, full_path):
        url = OWNTONE_URL + full_path
        body = self.read_request_body() if self.command in ("POST", "PUT") else None
        headers = {}
        ctype = self.headers.get("Content-Type")
        if ctype:
            headers["Content-Type"] = ctype
        auth = self.headers.get("Authorization")
        if auth:
            headers["Authorization"] = auth

        req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
                resp_ctype = resp.headers.get("Content-Type", "application/json; charset=utf-8")
                self.send_response(resp.status)
                self.send_header("Content-Type", resp_ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command != "HEAD" and data:
                    self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            return
        except urllib.error.HTTPError as e:
            err_body = e.read()
            try:
                self.send_response(e.code)
                self.send_header("Content-Type", e.headers.get("Content-Type", "text/plain; charset=utf-8"))
                self.send_header("Content-Length", str(len(err_body)))
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command != "HEAD" and err_body:
                    self.wfile.write(err_body)
            except (BrokenPipeError, ConnectionResetError):
                return
        except Exception as e:
            try:
                self.send_json(502, {"error": str(e)})
            except (BrokenPipeError, ConnectionResetError):
                return

    # --- OwnTone artwork proxy (GET upstream, handles HEAD cleanly) ---
    def proxy_artwork(self, full_path, is_head=False):
        url = OWNTONE_URL + full_path
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 204:
                    self.send_response(204)
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                data = b"" if is_head else resp.read()
                ctype = resp.headers.get("Content-Type", "image/jpeg")
                clen = resp.headers.get("Content-Length") or str(len(data))
                self.send_response(resp.status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", clen)
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Connection", "close")
                self.end_headers()
                if not is_head and data:
                    self.wfile.write(data)
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
        except Exception:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()

    # --- Audio stream proxy (RFC-7233 206 Partial Content + HEAD + MIME rewrite for iOS 9/10 Safari) ---
    def _parse_range(self, range_hdr):
        if not range_hdr:
            return None
        m = re.match(r"^\s*bytes=(\d*)-(\d*)\s*$", range_hdr, re.IGNORECASE)
        if not m:
            return None
        start_s, end_s = m.group(1), m.group(2)
        if start_s == "" and end_s == "":
            return None
        start = int(start_s) if start_s != "" else None
        end = int(end_s) if end_s != "" else None
        return (start, end)

    def _probe_total_length(self, upstream_url):
        # OwnTone 29.2 ignores Range: bytes=0-0 (returning full 200 OK),
        # whereas Range: bytes=0-1 reliably returns 206 with Content-Range.
        req = urllib.request.Request(upstream_url, headers={"Range": "bytes=0-1"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                cr = resp.headers.get("Content-Range")
                if cr and "/" in cr:
                    part = cr.rsplit("/", 1)[1].strip()
                    if part.isdigit():
                        return int(part)
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    return int(cl)
        except Exception:
            pass
        return None

    def _fetch_track_metadata(self, track_id):
        if not track_id:
            return None
        try:
            url = OWNTONE_URL + "/api/library/tracks/" + urllib.parse.quote(str(track_id))
            with urllib.request.urlopen(url, timeout=8) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception:
            pass
        return None

    def _fetch_artwork_bytes(self, meta, track_id=None):
        candidates = []
        raw_art = (meta.get("artwork_url") or "").strip() if meta else ""
        if raw_art:
            cleaned = raw_art[2:] if raw_art.startswith("./") else raw_art
            if not cleaned.startswith("/"):
                cleaned = "/" + cleaned
            candidates.append(OWNTONE_URL + cleaned)
        if track_id:
            candidates.append(OWNTONE_URL + "/artwork/item/" + urllib.parse.quote(str(track_id)))
        album_id = meta.get("album_id") if meta else None
        if album_id:
            candidates.append(OWNTONE_URL + "/artwork/group/" + urllib.parse.quote(str(album_id)))

        seen = set()
        for url in candidates:
            if url in seen:
                continue
            seen.add(url)
            try:
                with urllib.request.urlopen(url, timeout=8) as resp:
                    if resp.status == 200:
                        data = resp.read()
                        ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
                        if data and ctype.startswith("image/"):
                            return data, ctype
            except Exception:
                continue
        return None, None

    def _clean_title_for_filename(self, raw_name):
        s = urllib.parse.unquote(str(raw_name or "")).strip()
        # Strip trailing audio extension if OwnTone title came from filename (e.g. "Song.mp3")
        s = re.sub(r"\.(mp3|m4a|mp4|flac|wav|ogg|opus|aac|alac|aiff?)$", "", s, flags=re.IGNORECASE).strip()
        return s

    def _build_download_filenames(self, raw_name, fallback_ext, meta=None):
        ext = fallback_ext if fallback_ext.startswith(".") else ("." + fallback_ext)
        ext = ext.lower()
        title = ""
        artist = ""
        if meta:
            title = self._clean_title_for_filename(meta.get("title") or "")
            a = str(meta.get("artist") or "").strip()
            if a and a.lower() not in ("unknown artist", "unknown"):
                artist = a
        if not title:
            title = self._clean_title_for_filename(raw_name or "track") or "track"

        full_base = (artist + " - " + title) if artist else title
        # Remove filesystem-illegal and control chars while keeping Unicode (Hindi/Tamil/etc.)
        unicode_base = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]+', " ", full_base)
        unicode_base = re.sub(r"\s+", " ", unicode_base).strip(" ._") or "track"
        unicode_name = unicode_base[:180] + ext

        ascii_base = "".join(c if (c.isascii() and (c.isalnum() or c in " -_()")) else "_" for c in unicode_base)
        ascii_base = re.sub(r"_+", "_", ascii_base).strip(" ._") or "track"
        ascii_name = ascii_base[:180] + ext
        return ascii_name, unicode_name

    def _content_disposition(self, ascii_name, unicode_name):
        quoted_utf8 = urllib.parse.quote(unicode_name, safe="")
        return "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, quoted_utf8)

    def _embed_metadata(self, file_path, ext, meta, art_bytes, art_mime):
        if not HAS_MUTAGEN or not meta:
            return
        ext = ext.lower()
        title = self._clean_title_for_filename(meta.get("title") or "")
        artist = str(meta.get("artist") or "").strip()
        album = str(meta.get("album") or "").strip()
        album_artist = str(meta.get("album_artist") or "").strip()
        composer = str(meta.get("composer") or "").strip()
        genre = str(meta.get("genre") or "").strip()
        comment = str(meta.get("comment") or "").strip()
        lyrics = str(meta.get("lyrics") or "").strip()
        year = meta.get("year") or 0
        track_num = meta.get("track_number") or 0
        disc_num = meta.get("disc_number") or 0

        try:
            if ext == ".mp3":
                try:
                    tags = ID3(file_path)
                except ID3NoHeaderError:
                    tags = ID3()
                if title:
                    tags.delall("TIT2")
                    tags.add(TIT2(encoding=3, text=title))
                if artist and artist.lower() != "unknown artist":
                    tags.delall("TPE1")
                    tags.add(TPE1(encoding=3, text=artist))
                if album and album.lower() != "unknown album":
                    tags.delall("TALB")
                    tags.add(TALB(encoding=3, text=album))
                if album_artist and album_artist.lower() != "unknown artist":
                    tags.delall("TPE2")
                    tags.add(TPE2(encoding=3, text=album_artist))
                if composer:
                    tags.delall("TCOM")
                    tags.add(TCOM(encoding=3, text=composer))
                if genre and genre.lower() != "unknown genre":
                    tags.delall("TCON")
                    tags.add(TCON(encoding=3, text=genre))
                if comment:
                    tags.delall("COMM")
                    tags.add(COMM(encoding=3, lang="eng", desc="", text=comment))
                if lyrics:
                    tags.delall("USLT")
                    tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
                if year and int(year) > 0:
                    tags.delall("TDRC")
                    tags.add(TDRC(encoding=3, text=str(int(year))))
                if track_num and int(track_num) > 0:
                    tags.delall("TRCK")
                    tags.add(TRCK(encoding=3, text=str(int(track_num))))
                if disc_num and int(disc_num) > 0:
                    tags.delall("TPOS")
                    tags.add(TPOS(encoding=3, text=str(int(disc_num))))
                if art_bytes:
                    tags.delall("APIC")
                    tags.add(APIC(encoding=3, mime=art_mime or "image/jpeg", type=3, desc="Cover", data=art_bytes))
                rating_val = int(meta.get("rating") or 0)
                if rating_val > 0:
                    # Map OwnTone 0-100 rating to standard ID3 POPM 0-255 scale
                    popm_map = {1: 1, 2: 64, 3: 128, 4: 196, 5: 255}
                    stars = max(1, min(5, int(round(rating_val / 20.0))))
                    tags.delall("POPM")
                    tags.add(POPM(email="no@email", rating=popm_map[stars], count=int(meta.get("play_count") or 0)))
                tags.save(file_path, v2_version=3)

            elif ext in (".m4a", ".mp4", ".alac"):
                mp4 = MP4(file_path)
                if title:
                    mp4["\xa9nam"] = [title]
                if artist and artist.lower() != "unknown artist":
                    mp4["\xa9ART"] = [artist]
                if album and album.lower() != "unknown album":
                    mp4["\xa9alb"] = [album]
                if album_artist and album_artist.lower() != "unknown artist":
                    mp4["aART"] = [album_artist]
                if composer:
                    mp4["\xa9wrt"] = [composer]
                if genre and genre.lower() != "unknown genre":
                    mp4["\xa9gen"] = [genre]
                if comment:
                    mp4["\xa9cmt"] = [comment]
                if lyrics:
                    mp4["\xa9lyr"] = [lyrics]
                if year and int(year) > 0:
                    mp4["\xa9day"] = [str(int(year))]
                if track_num and int(track_num) > 0:
                    mp4["trkn"] = [(int(track_num), 0)]
                if disc_num and int(disc_num) > 0:
                    mp4["disk"] = [(int(disc_num), 0)]
                if art_bytes:
                    fmt = MP4Cover.FORMAT_PNG if art_mime == "image/png" else MP4Cover.FORMAT_JPEG
                    mp4["covr"] = [MP4Cover(art_bytes, imageformat=fmt)]
                mp4.save()

            elif ext == ".flac":
                fl = FLAC(file_path)
                if title:
                    fl["title"] = [title]
                if artist and artist.lower() != "unknown artist":
                    fl["artist"] = [artist]
                if album and album.lower() != "unknown album":
                    fl["album"] = [album]
                if album_artist and album_artist.lower() != "unknown artist":
                    fl["albumartist"] = [album_artist]
                if composer:
                    fl["composer"] = [composer]
                if genre and genre.lower() != "unknown genre":
                    fl["genre"] = [genre]
                if comment:
                    fl["comment"] = [comment]
                if lyrics:
                    fl["lyrics"] = [lyrics]
                if year and int(year) > 0:
                    fl["date"] = [str(int(year))]
                if track_num and int(track_num) > 0:
                    fl["tracknumber"] = [str(int(track_num))]
                if disc_num and int(disc_num) > 0:
                    fl["discnumber"] = [str(int(disc_num))]
                if art_bytes:
                    pic = FlacPicture()
                    pic.type = 3
                    pic.mime = art_mime or "image/jpeg"
                    pic.desc = "Cover"
                    pic.data = art_bytes
                    fl.clear_pictures()
                    fl.add_picture(pic)
                fl.save()
        except Exception as e:
            print("[download] metadata embed skipped: %s" % e, flush=True)

    def _serve_tagged_download(self, upstream_url, mime, ext, raw_name, track_id=None, is_head=False):
        meta = self._fetch_track_metadata(track_id)
        ascii_name, unicode_name = self._build_download_filenames(raw_name, ext, meta=meta)
        disposition = self._content_disposition(ascii_name, unicode_name)

        if is_head:
            total = self._probe_total_length(upstream_url)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            if total is not None:
                self.send_header("Content-Length", str(total))
            self.send_header("Content-Disposition", disposition)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            return

        if not HAS_MUTAGEN or not meta or ext.lower() not in (".mp3", ".m4a", ".mp4", ".alac", ".flac"):
            self._do_proxy_stream(upstream_url, mime, is_head=False, label="dl:" + unicode_name, download_disposition=disposition)
            return

        art_bytes, art_mime = self._fetch_artwork_bytes(meta, track_id=track_id)
        fd, tmp_path = tempfile.mkstemp(suffix=ext.lower())
        os.close(fd)
        try:
            req = urllib.request.Request(upstream_url, method="GET")
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp_path, "wb") as out:
                while True:
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    out.write(chunk)
            self._embed_metadata(tmp_path, ext, meta, art_bytes, art_mime)
            size = os.path.getsize(tmp_path)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", disposition)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            with open(tmp_path, "rb") as f:
                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            print("[download] %s (%dB, art=%s, tags=%s)" % (unicode_name, size, bool(art_bytes), True), flush=True)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            print("[download] fallback after error: %s" % e, flush=True)
            try:
                self._do_proxy_stream(upstream_url, mime, is_head=False, label="dl-fb:" + unicode_name, download_disposition=disposition)
            except (BrokenPipeError, ConnectionResetError):
                return
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    def _do_proxy_stream(self, upstream_url, mime, is_head=False, label="", download_disposition=None):
        raw_range = self.headers.get("Range")
        parsed_range = self._parse_range(raw_range)

        if is_head:
            total = self._probe_total_length(upstream_url)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            if total is not None:
                self.send_header("Content-Length", str(total))
            if download_disposition:
                self.send_header("Content-Disposition", download_disposition)
            self.send_header("Cache-Control", "public, max-age=3600")
            self.send_header("Connection", "close")
            self.end_headers()
            print("[stream] HEAD %s ip=%s -> 200 total=%s ua=%s" % (label, self.client_address[0], total, (self.headers.get("User-Agent") or "")[:80]), flush=True)
            return

        upstream_headers = {}
        explicit_start = None
        explicit_end = None
        total_len = None

        if parsed_range is not None:
            r_start, r_end = parsed_range
            # OwnTone 29.2 returns 200 OK (no Content-Range) for open-ended Range: bytes=0-
            # and for Range: bytes=0-0; Safari iOS 9/10 REQUIRES 206 Partial Content + Content-Range.
            if r_end is None or (r_start == 0 and r_end == 0):
                total_len = self._probe_total_length(upstream_url)
                if total_len is not None and total_len > 0:
                    if r_start is None:
                        explicit_start = 0
                        explicit_end = total_len - 1
                    else:
                        explicit_start = min(r_start, total_len - 1)
                        explicit_end = total_len - 1 if r_end is None else min(r_end, total_len - 1)
                    if explicit_start == 0 and explicit_end == 0 and total_len == 1:
                        upstream_headers["Range"] = "bytes=0-0"
                    else:
                        # Avoid bytes=0-0 bug in OwnTone: fetch 2 bytes if 1 byte requested
                        up_end = max(explicit_end, explicit_start + 1) if explicit_start == 0 and explicit_end == 0 else explicit_end
                        up_end = min(up_end, total_len - 1)
                        upstream_headers["Range"] = "bytes=%d-%d" % (explicit_start, up_end)
                elif raw_range:
                    upstream_headers["Range"] = raw_range
            elif r_start is None and r_end is not None:
                # Suffix range bytes=-N
                total_len = self._probe_total_length(upstream_url)
                if total_len is not None and total_len > 0:
                    explicit_start = max(0, total_len - r_end)
                    explicit_end = total_len - 1
                    upstream_headers["Range"] = "bytes=%d-%d" % (explicit_start, explicit_end)
                else:
                    upstream_headers["Range"] = raw_range
            else:
                explicit_start = r_start
                explicit_end = r_end
                upstream_headers["Range"] = "bytes=%d-%d" % (explicit_start, explicit_end)

        req = urllib.request.Request(upstream_url, headers=upstream_headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                up_status = resp.status
                up_cr = resp.headers.get("Content-Range")
                up_cl = resp.headers.get("Content-Length")

                if up_cr and "/" in up_cr:
                    part = up_cr.rsplit("/", 1)[1].strip()
                    if part.isdigit():
                        total_len = int(part)
                elif total_len is None and up_cl and up_cl.isdigit() and up_status == 200:
                    total_len = int(up_cl)

                # Decide exact response status & byte window for Safari
                skip_bytes = 0
                max_bytes = None

                if parsed_range is not None and explicit_start is not None and explicit_end is not None and total_len is not None:
                    expected_len = explicit_end - explicit_start + 1
                    max_bytes = expected_len
                    if up_status == 200:
                        skip_bytes = explicit_start
                    self.send_response(206)
                    self.send_header("Content-Type", mime)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (explicit_start, explicit_end, total_len))
                    self.send_header("Content-Length", str(expected_len))
                    if download_disposition:
                        self.send_header("Content-Disposition", download_disposition)
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    print("[stream] GET %s ip=%s Range=%s -> 206 %d-%d/%d (up=%d) ua=%s" % (label, self.client_address[0], raw_range, explicit_start, explicit_end, total_len, up_status, (self.headers.get("User-Agent") or "")[:80]), flush=True)
                else:
                    self.send_response(up_status)
                    self.send_header("Content-Type", mime)
                    self.send_header("Accept-Ranges", "bytes")
                    if up_cl:
                        self.send_header("Content-Length", up_cl)
                    if up_cr:
                        self.send_header("Content-Range", up_cr)
                    if download_disposition:
                        self.send_header("Content-Disposition", download_disposition)
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    print("[stream] GET %s ip=%s Range=%s -> %d (up=%d) ua=%s" % (label, self.client_address[0], raw_range, up_status, up_status, (self.headers.get("User-Agent") or "")[:80]), flush=True)

                # Discard prefix bytes if upstream ignored Range
                while skip_bytes > 0:
                    drop = resp.read(min(CHUNK_SIZE, skip_bytes))
                    if not drop:
                        return
                    skip_bytes -= len(drop)

                remaining = max_bytes
                while True:
                    to_read = CHUNK_SIZE if remaining is None else min(CHUNK_SIZE, remaining)
                    if to_read <= 0:
                        break
                    chunk = resp.read(to_read)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    if remaining is not None:
                        remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return
        except urllib.error.HTTPError as e:
            err = e.read()
            print("[stream] ERROR %s Range=%s -> %d" % (label, raw_range, e.code), flush=True)
            self.send_response(e.code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(err)))
            self.send_header("Connection", "close")
            self.end_headers()
            if err:
                try:
                    self.wfile.write(err)
                except (BrokenPipeError, ConnectionResetError):
                    pass
        except Exception as e:
            print("[stream] EXC %s -> %s" % (label, e), flush=True)
            try:
                self.send_text(502, "Stream proxy error: " + str(e))
            except (BrokenPipeError, ConnectionResetError):
                pass

    def proxy_stream(self, filename, query="", is_head=False):
        safe_name = os.path.basename(urllib.parse.unquote(filename))
        if not safe_name or "/" in safe_name or ".." in safe_name:
            self.send_text(400, "Invalid stream path")
            return
        qs = urllib.parse.parse_qs(query)
        upstream_url = OWNTONE_URL + "/databases/1/items/" + urllib.parse.quote(safe_name)
        stem, ext = os.path.splitext(safe_name)
        ext = (ext or ".mp3").lower()
        if (qs.get("download", [""])[0] or "") == "1":
            track_id = (qs.get("id", [""])[0] or "").strip() or (stem if stem.isdigit() else None)
            raw_title = qs.get("name", [safe_name])[0]
            self._serve_tagged_download(upstream_url, guess_audio_mime(safe_name), ext, raw_title, track_id=track_id, is_head=is_head)
            return
        self._do_proxy_stream(upstream_url, guess_audio_mime(safe_name), is_head=is_head, label=safe_name)

    def proxy_external_stream(self, query, is_head=False):
        qs = urllib.parse.parse_qs(query)
        target = (qs.get("url", [""])[0] or "").strip()
        if not (target.startswith("http://") or target.startswith("https://")):
            self.send_text(400, "Invalid external URL")
            return
        path_part = urllib.parse.urlsplit(target).path
        _, ext = os.path.splitext(path_part)
        ext = (ext or ".mp3").lower()
        if (qs.get("download", [""])[0] or "") == "1":
            track_id = (qs.get("id", [""])[0] or "").strip() or None
            raw_title = qs.get("name", [os.path.basename(path_part) or "track"])[0]
            self._serve_tagged_download(target, guess_audio_mime(path_part), ext, raw_title, track_id=track_id, is_head=is_head)
            return
        self._do_proxy_stream(target, guess_audio_mime(path_part), is_head=is_head, label="url:" + os.path.basename(path_part))

    # --- Shared custom playlists persisted on server ---
    def handle_web_playlists(self, path, query):
        parts = [p for p in path.split("/") if p]
        playlists = load_playlists()

        if len(parts) == 1:
            if self.command == "GET":
                self.send_json(200, {"items": playlists})
                return
            if self.command == "POST":
                raw = self.read_request_body() or b"{}"
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception:
                    self.send_json(400, {"error": "Invalid JSON"})
                    return
                name = str(body.get("name", "")).strip()
                if not name:
                    self.send_json(400, {"error": "Playlist name is required"})
                    return
                tracks = body.get("tracks", [])
                if not isinstance(tracks, list):
                    tracks = []
                now_ms = int(time.time() * 1000)
                pl = {
                    "id": "pl_" + str(now_ms) + "_" + str(len(playlists)),
                    "name": name,
                    "tracks": tracks,
                    "created_at": now_ms,
                    "updated_at": now_ms,
                }
                playlists.append(pl)
                save_playlists(playlists)
                self.send_json(201, pl)
                return

        if len(parts) >= 2:
            pl_id = urllib.parse.unquote(parts[1])
            idx = -1
            for i, p in enumerate(playlists):
                if p.get("id") == pl_id:
                    idx = i
                    break
            if idx == -1:
                self.send_json(404, {"error": "Playlist not found"})
                return

            # M3U export: GET /web-playlists/<id>/m3u?mode=paths|urls
            if len(parts) == 3 and parts[2] == "m3u" and self.command == "GET":
                qs = urllib.parse.parse_qs(query)
                mode = (qs.get("mode", ["paths"])[0] or "paths").lower()
                pl = playlists[idx]
                lines = ["#EXTM3U", "#PLAYLIST:" + str(pl.get("name", "Playlist"))]
                host_hdr = self.headers.get("Host", "192.168.1.13:" + str(LISTEN_PORT))
                for t in pl.get("tracks", []):
                    secs = max(0, int((t.get("length_ms") or 0) / 1000))
                    artist = str(t.get("artist") or "Unknown artist")
                    title = str(t.get("title") or "Untitled")
                    lines.append("#EXTINF:%d,%s - %s" % (secs, artist, title))
                    if mode == "urls":
                        if t.get("data_kind") == "url" and str(t.get("path", "")).startswith("http"):
                            lines.append(str(t.get("path")))
                        else:
                            ext = str(t.get("type") or "mp3").lower()
                            if ext == "alac":
                                ext = "m4a"
                            lines.append("http://%s/stream/%s.%s" % (host_hdr, t.get("id"), ext))
                    else:
                        lines.append(str(t.get("path") or t.get("uri") or ""))
                fname = "".join(c if c.isalnum() or c in " -_" else "_" for c in pl.get("name", "playlist")).strip() or "playlist"
                body = ("\n".join(lines) + "\n").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "audio/x-mpegurl; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="%s.m3u"' % fname)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                return

            if len(parts) == 2:
                if self.command == "GET":
                    self.send_json(200, playlists[idx])
                    return
                if self.command == "PUT":
                    raw = self.read_request_body() or b"{}"
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except Exception:
                        self.send_json(400, {"error": "Invalid JSON"})
                        return
                    if "name" in body:
                        nm = str(body["name"]).strip()
                        if nm:
                            playlists[idx]["name"] = nm
                    if "tracks" in body and isinstance(body["tracks"], list):
                        playlists[idx]["tracks"] = body["tracks"]
                    playlists[idx]["updated_at"] = int(time.time() * 1000)
                    save_playlists(playlists)
                    self.send_json(200, playlists[idx])
                    return
                if self.command == "DELETE":
                    playlists.pop(idx)
                    save_playlists(playlists)
                    self.send_json(200, {"deleted": pl_id})
                    return

        self.send_json(405, {"error": "Method not allowed"})

    # --- Static assets ---
    def serve_static(self, req_path, is_head=False):
        if req_path == "/" or req_path == "":
            rel = "index.html"
        else:
            rel = posixpath.normpath(urllib.parse.unquote(req_path)).lstrip("/")
        full_path = os.path.join(PUBLIC_DIR, rel)
        if not is_safe_subpath(PUBLIC_DIR, full_path) or not os.path.isfile(full_path):
            self.send_text(404, "Not found")
            return
        _, ext = os.path.splitext(full_path.lower())
        ctype = STATIC_MIME.get(ext) or mimetypes.guess_type(full_path)[0] or "application/octet-stream"
        size = os.path.getsize(full_path)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        if ext in (".png", ".jpg", ".jpeg", ".ico"):
            self.send_header("Cache-Control", "public, max-age=604800")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        if not is_head:
            with open(full_path, "rb") as f:
                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    self.wfile.write(chunk)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    server = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), DaapWebHandler)
    print("DaapSimple Web listening on http://%s:%d -> OwnTone %s" % (LISTEN_HOST, LISTEN_PORT, OWNTONE_URL), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
