# DaapSimple for Linux

A lightweight, native **GTK 4 / libadwaita + GStreamer** client for **OwnTone / forked-daapd** (DAAP & JSON API) music libraries — the Linux port of [daap-simple](https://github.com/nk-gears/daap-simple) (macOS).

- **Dual playback:** Stream directly to **This Computer** (GStreamer `playbin` + MPRIS2 media keys / GNOME Shell controls) or remotely control your **OwnTone server** (queue, transport, seek, debounced volume, shuffle, repeat, and AirPlay/ALSA outputs).
- **Library browsing & search:** All Tracks (paginated with infinite scroll), Artists (fully paginated), Albums with cached live artwork, Server Playlists, and debounced search.
- **Local & remote playlists:** Create/rename/delete local playlists (XDG JSON, compatible with macOS `playlists.json`), clone server playlists locally, export `.m3u` (with either OwnTone `/music/...` paths or HTTP stream URLs), and save playlists directly to OwnTone (safely restoring your previous server queue).
- **Zero third-party Python dependencies:** Uses only Python 3 stdlib + system GTK 4, libadwaita, GStreamer 1.0, and Gio D-Bus bindings.

## Requirements

On Debian / Ubuntu / Zorin OS:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
  gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav
```

*(Zorin OS 18.1 already ships these packages pre-installed.)*

## Getting Started

Run directly from this repository:

```bash
./daap-simple-linux
```

Or install the desktop launcher, app icon, and `~/.local/bin/daap-simple-linux` symlink:

```bash
./scripts/install-desktop.sh
```

To uninstall desktop integration later:

```bash
./scripts/install-desktop.sh --uninstall
```

### Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl+Space` | Play / Pause |
| `Ctrl+→` | Next Track |
| `Ctrl+←` | Previous Track |
| `Ctrl+F` | Focus Search |
| `Ctrl+N` | New Playlist |
| `Ctrl+R` | Refresh Library |
| `Ctrl+,` | Server Settings |
| `Ctrl+Q` | Quit |

## Configuration & Data (XDG)

- **Server config:** `~/.config/daap-simple-linux/config.json` (defaults to `http://192.168.1.13:3689`; also supports HTTPS and custom Basic Auth username)
- **Local playlists:** `~/.local/share/daap-simple-linux/playlists.json` (atomic writes; corrupt files are automatically backed up instead of overwritten)
- **Artwork cache:** `~/.cache/daap-simple-linux/artwork/` (bounded to 32 MB on disk)

## Improvements Over the macOS v1.0 Port

- **Non-blocking loopback proxy (`ThreadingHTTPServer`)** — concurrent stream/range/`HEAD` requests cannot stall or deadlock one another, preserves upstream error codes on `HEAD`, and strictly validates `/item/<id>.<ext>` paths.
- **Queue-safe remote playlist creation** — snapshots and restores the existing OwnTone queue around `POST /api/queue/save`.
- **No silent 200-track truncation** when playing large lists on the server (automatically chunked in batches of 150 URIs).
- **Proper shuffle pool + history** — avoids repeating tracks before cycling the queue, and `Previous` walks back through shuffle history.
- **HTTPS & configurable Basic Auth username** preserved in `ServerConfig`.
- **Debounced remote volume** (120 ms), **optimistic remote seek**, and **smooth progress interpolation** between `1.5s` polls.
- **Full MPRIS2 D-Bus integration** for both local and remote playback targets.
- **Automated unit tests** (`tests/test_core.py`).

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## How Streaming Works

OwnTone 29.2 serves DAAP file streams (`/databases/1/items/{id}.mp3`) with `Content-Type: application/x-dmap-tagged` and rejects `HEAD` on some endpoints. `AudioStreamProxy` (`daap_simple/audio_proxy.py`) binds on `127.0.0.1:<ephemeral>` using `ThreadingHTTPServer`:

- Forwards `Range` requests (`206 Partial Content`) for instant seeking
- Handles `HEAD` requests via `GET Range: bytes=0-0` (preserving upstream error statuses)
- Rewrites `Content-Type` to `audio/mpeg`, `audio/mp4`, `audio/flac`, `audio/wav`, `audio/ogg`, etc.
- Streams `data_kind: "url"` tracks directly from their source `http(s)://` URL
