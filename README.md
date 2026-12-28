# DaapSimple

A lightweight, native macOS SwiftUI client for **OwnTone / forked-daapd** (DAAP & JSON API) music libraries — inspired by the classic iOS Remote app.

- **Dual playback:** Stream directly to **This Mac** (`AVPlayer` + macOS media keys) or remotely control your **OwnTone server** (queue, transport, seek, volume, shuffle, repeat, and AirPlay/ALSA outputs).
- **Library browsing & search:** All Tracks (paginated with infinite scroll), Artists, Albums with live artwork, Server Playlists, and debounced search.
- **Local & remote playlists:** Create/rename/delete local playlists (stored as JSON), clone server playlists locally, export `.m3u` (with either OwnTone `/music/...` paths or HTTP stream URLs), and save playlists directly to OwnTone.
- **Lightweight:** ~`0.1%` idle CPU, ~`73 MB` memory footprint, zero third-party dependencies.

## Screenshots

### macOS Screenshots

![DaapSimple macOS — All Tracks](assets/screenshots/macos/01-all-tracks.png)

![DaapSimple macOS — New Playlist](assets/screenshots/macos/04-new-playlist-sheet.png)

![DaapSimple macOS — OwnTone Server Settings](assets/screenshots/macos/05-settings-sheet.png)

## Other Platforms & Self-Hosting

- **Linux:** refer to [linux-source/](linux-source/)
- **Self-Hosting Web App:** refer to [web-app/](web-app/) (details in [WebAppSpec.md](WebAppSpec.md))

## Releases (macOS 12.0+)

Pre-built bundles and `.zip` archives are generated in `releases/`:

| Release | Architecture | Minimum macOS | Archive |
| :--- | :--- | :--- | :--- |
| **Apple Silicon** | `arm64` | macOS 12.0+ | `releases/DaapSimple-arm64-macOS12+.zip` (~1.7 MB) |
| **Intel (Monterey)** | `x86_64` | macOS 12.0+ | `releases/DaapSimple-x86_64-macOS12.zip` (~1.8 MB) |

### First Launch on Another Mac

Release bundles are ad-hoc signed. If macOS Gatekeeper blocks the first launch:

- **Right-click** the `.app` → **Open** → confirm **Open**, **or**
- Remove the quarantine attribute in Terminal:
  ```bash
  xattr -cr DaapSimple-*.app
  ```

*(Note: The `x86_64` bundle is cross-compiled and verified structurally with `file`, `otool -l`, and `codesign --verify --deep --strict` on Apple Silicon; test on your target Intel macOS 12.x Mac.)*

## Getting Started

1. Open `DaapSimple.app` (or drag it into `/Applications`).
2. By default, DaapSimple connects to `http://192.168.1.13:3689` (`Berry`). Click the server status row in the sidebar or the **Server Settings (`⌘,`)** toolbar button to change the host, port, or optional password.
3. Use the toolbar segmented control to switch between **This Mac** and your **OwnTone Server**.

### Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `⌘Space` | Play / Pause |
| `⌘→` | Next Track |
| `⌘←` | Previous Track |
| `⌘N` | New Playlist |
| `⌘,` | Server Settings |

## Playlists & Remote Editing

- **Local playlists** are saved automatically to:
  ```text
  ~/Library/Application Support/DaapSimple/playlists.json
  ```
- **M3U Export** supports two formats:
  - **Server Paths** (`/music/...`) for dropping directly into OwnTone's library directory
  - **HTTP Stream URLs** for playing from VLC or other players
- **Remote playlists on OwnTone:** Creating/saving stored `.m3u` playlists directly on the server requires these settings in `owntone.conf` (followed by restarting OwnTone):
  ```conf
  allow_modifying_stored_playlists = true
  default_playlist_directory = "/music/BK-Songs/custom-playlist"
  ```
  *(OwnTone saves playlists via `POST /api/queue/save`, which saves the current server queue. In DaapSimple, creating a remote playlist from a set of tracks replaces the active server queue with those tracks before saving.)*

## Building from Source

Requires macOS with Swift 6+ Command Line Tools (`Xcode.app` is not required).

```bash
# Build local arm64 DaapSimple.app only
./scripts/build-app.sh

# Build BOTH separate releases (arm64 + x86_64 macOS 12.0+) and .zip archives
./scripts/build-app.sh --releases

# Debug build check only
swift build
```

## How Streaming Works

OwnTone 29.2 serves DAAP file streams (`/databases/1/items/{id}.mp3`) with `Content-Type: application/x-dmap-tagged` and rejects `HEAD` on some endpoints. DaapSimple runs a tiny loopback proxy on `127.0.0.1` (`AudioStreamProxy.swift`) using a single shared ephemeral `URLSession` that:

- Forwards `Range` requests (`206 Partial Content`) for instant seeking
- Handles `HEAD` requests via `GET Range: bytes=0-0`
- Rewrites `Content-Type` to `audio/mpeg`, `audio/mp4`, `audio/flac`, `audio/wav`, `audio/ogg`, etc. so `AVPlayer` plays reliably
- Streams `data_kind: "url"` tracks directly from their source `http(s)://` URL

## iOS 9.3.5 / 10.3.3 Web App (iPad 2, iPad 3, iPad 4)

Because older 32-bit iPads cannot run SwiftUI (iOS 13+) and free sideloaded apps expire after 7 days, `web-app/` provides a **strict ES5** web client with **zero expiry** and **no jailbreak**:

- **Live URL (LAN):** `http://192.168.1.13:3690`
- **Add to Home Screen:** Open in Safari on iPad 2/3/4 → **Share → Add to Home Screen** for fullscreen launch with icon (`apple-touch-icon.png`).
- **Features:** Dual playback (`This Device` HTML5 `<audio>` / `Server` OwnTone control), All Tracks, Artists, Albums with artwork, Search, Server Queue & Output toggles, and shared Saved Playlists (persisted in `web-app/data/playlists.json` on the server with M3U download and Save to OwnTone).
- **Zero-dep backend (`web-app/server.py`):** Python 3 stdlib proxy running in Docker (`python:3.12-alpine`, `--network host`) that proxies `/api/*` and `/artwork/*` (no CORS issues) and `/stream/<id>.<ext>` (rewriting `application/x-dmap-tagged` + handling `HEAD`/`Range` `206` for Safari `<audio>`).

```bash
cd web-app
docker compose up -d --build
```

## Technical Notes

For contributors and coding agents, see [AGENTS.md](AGENTS.md) for the full project layout, verified OwnTone 29.2 API quirks, macOS 12 compatibility shims, performance benchmarks, and verification checklist.
