# AGENTS.md

Guide for coding agents working in `/Users/Nirmal/adhoc-queries/daap-simple`.

## Project Overview

**DaapSimple** is a native macOS SwiftUI client for **OwnTone / forked-daapd** (DAAP/JSON API) servers, modeled after the classic iOS Remote / DAAP client experience. It supports:

- **Local Mac playback** via `AVPlayer` (with macOS media keys via `MPNowPlayingInfoCenter` / `MPRemoteCommandCenter`)
- **Remote server playback control** (queue, transport, seek, volume, shuffle, repeat, AirPlay/ALSA output toggles)
- **Library browsing & search** (All Tracks, Artists, Albums with artwork, Server Playlists)
- **Local & remote playlists** (local CRUD persisted as JSON, M3U export using either OwnTone `/music/...` paths or HTTP stream URLs, and saving playlists directly to OwnTone)

## Toolchain & Build

- **Platform:** macOS 12.0+ (both **Apple Silicon `arm64`** and **Intel `x86_64` macOS 12.x Monterey** builds tested)
- **Toolchain:** Swift 6.3 Command Line Tools (no `Xcode.app` required), SwiftPM `swift-tools-version: 6.0` with `.swiftLanguageMode(.v5)`
- **Packaging script:** `scripts/build-app.sh`
  - Runs `swift build -c release` (or cross-compiles both `arm64-apple-macosx12.0` and `x86_64-apple-macosx12.0` with `--releases`)
  - Generates `AppIcon.icns` via AppKit/CoreGraphics + `iconutil`
  - Assembles `.app` bundles with `Contents/Info.plist` (`LSMinimumSystemVersion = 12.0`, `NSAllowsLocalNetworking` + `NSAllowsArbitraryLoads` for LAN HTTP + `127.0.0.1` loopback proxy)
  - Ad-hoc codesigns bundles (`codesign --force --deep --sign -`) and zips both releases under `releases/`

### Common Commands

```bash
# Build local DaapSimple.app only (arm64)
./scripts/build-app.sh

# Build BOTH separate releases (arm64 macOS 12+ and Intel x86_64 macOS 12.x) + .zip archives
./scripts/build-app.sh --releases

# Launch the app
open DaapSimple.app

# Debug build check only
swift build

# Check the running app's loopback audio proxy port
lsof -iTCP -sTCP:LISTEN -n -P -p "$(pgrep DaapSimple)"
```

## Directory Layout

```text
daap-simple/
├── Package.swift
├── README.md                       # User-facing documentation & release/install guide
├── AGENTS.md                       # Agent guide, API quirks, benchmarks & verification notes
├── WebAppSpec.md                   # ES5 iOS 9/10 web app spec, deployment & streaming fixes
├── DaapSimple.app/                 # Local arm64 app bundle (rebuild via scripts/build-app.sh)
├── releases/                       # Dual release bundles & zips (--releases)
│   ├── DaapSimple-arm64-macOS12+.app / .zip
│   └── DaapSimple-x86_64-macOS12.app / .zip
├── scripts/
│   └── build-app.sh                # Release build + icon + Info.plist + ad-hoc codesign (--releases)
├── web-app/                        # ES5 iOS 9/10 Home Screen web app + Python 3 proxy
│   ├── server.py                   # Stdlib HTTP proxy (/api, /artwork, /stream, /web-playlists)
│   ├── Dockerfile                  # python:3.12-alpine container
│   ├── docker-compose.yml          # Host-network deployment on port 3690
│   └── public/
│       ├── index.html              # Home Screen meta tags & layout shell
│       ├── styles.css              # iOS 9 Safari-compatible CSS (no vars/grid/gap)
│       ├── app.js                  # Strict ES5 client (XHR, HTML5 <audio>, touch modals)
│       └── apple-touch-icon.png    # 180x180 Home Screen icon
└── Sources/DaapSimple/
    ├── DaapSimpleApp.swift         # @main entry point, URLCache cap, window & menu commands
    ├── Models.swift                # Codable/Decodable models & formatting helpers
    ├── OwnToneClient.swift         # Actor-based async/await OwnTone JSON API client
    ├── AudioStreamProxy.swift      # Shared-session 127.0.0.1 NWListener proxy (MIME + HEAD/Range)
    ├── LocalPlaylistStore.swift    # JSON persistence + M3U exporter
    ├── AppState.swift              # @MainActor ObservableObject + isolated PlaybackProgress
    └── Views/
        ├── CompatViews.swift       # macOS 12+ EmptyStateView & groupedFormStyleIfAvailable
        ├── ContentView.swift       # NavigationSplitView/NavigationView, toolbar, search, toast
        ├── SidebarView.swift       # Server status, library nav, server & local playlists
        ├── MainContentView.swift   # Track list, artists, albums, playlists, queue & outputs
        ├── NowPlayingBar.swift     # Bottom player bar, isolated SeekBarView, volume, outputs
        ├── SettingsSheet.swift     # Server host/port/password, info summary, rescan
        └── CreatePlaylistSheet.swift # Create local/remote playlist & rename local playlist
```

## Dual Releases & Compatibility (Verified 2026-12-26)

Built from a single SwiftPM package (`Package.swift` targeting `.macOS(.v12)`) using `./scripts/build-app.sh --releases` on Swift 6.3.2 (`MacOSX26.5.sdk`):

| Release Artifact | Triple / Arch | `minos` / `sdk` | Zip Size | Verification |
| :--- | :--- | :--- | :--- | :--- |
| `releases/DaapSimple-arm64-macOS12+.app` / `.zip` | `arm64-apple-macosx12.0` (`arm64`) | `12.0` / `26.5` | `1,824,669` bytes (`~1.7 MB`) | `file`, `otool -l`, `codesign --verify --deep --strict`, live launch + proxy `200 OK` |
| `releases/DaapSimple-x86_64-macOS12.app` / `.zip` | `x86_64-apple-macosx12.0` (`x86_64`) | `12.0` / `26.5` | `1,839,795` bytes (`~1.8 MB`) | `file`, `otool -l`, `codesign --verify --deep --strict` (cross-compiled only) |

- **Intel runtime note:** The `x86_64` bundle was cross-compiled and structurally verified on Apple Silicon; it has **not** yet been executed on a physical Intel macOS 12.x (Monterey) Mac.
- **Ad-hoc signing / Gatekeeper:** Both releases use ad-hoc signatures (`codesign --force --deep --sign -`). On another Mac, users may need to right-click → **Open** once or run `xattr -cr DaapSimple-*.app`.
- **macOS 12 compatibility shims:**
  - `Sources/DaapSimple/Views/CompatViews.swift`: `EmptyStateView` (replaces macOS 14 `ContentUnavailableView`) and `groupedFormStyleIfAvailable()` (replaces macOS 13 `.formStyle(.grouped)`).
  - `ContentView.swift`: Uses `NavigationSplitView` on macOS 13+ and falls back to `NavigationView` (`.columns`) on macOS 12.
  - `SidebarView.swift`: Uses an optional `Binding<SidebarSection?>` wrapper for `List(selection:)` compatibility on macOS 12.

## Performance Profile & Optimizations (Verified 2026-12-26)

A 1-second `sample` initially showed ~10–12% CPU spent in SwiftUI view graph updates (`ViewGraphRootValueUpdater.updateGraph` / `DynamicBody.updateValue()`) because the `0.5s` `AVPlayer` periodic time observer unconditionally mutated `@Published` properties on `AppState`, invalidating the entire view hierarchy twice per second.

| Metric | Before | After |
| :--- | :--- | :--- |
| **CPU (`top`)** | `10.3% – 12.0%` | **`0.1%`** |
| **Power Impact (`top`)** | `10.3` | **`0.1`** |
| **Memory Footprint (`footprint` / `top MEM`)** | `83 MB` | **`73 MB`** |
| **RSS (`ps`, incl. shared libs)** | `~173 MB` (`176,880 KB`) | **`~145 MB`** (`149,040 KB`) |
| **Threads** | `19` | **`11`** |
| **Lingering proxy sockets (`CLOSED`)** | `2` | **`0`** |

Changes applied to achieve this:
- Isolated `PlaybackProgress` (`ObservableObject`) out of `AppState` so only `SeekBarView` inside `NowPlayingBar.swift` redraws during ticks.
- Guarded `AVPlayer` observer updates to `localIsPlaying` and deltas `>= 0.25s`.
- Skipped redundant `@Published` assignments in `refreshRemoteState()` when polled state/queue/outputs are unchanged.
- Reduced initial `All Tracks` page size from `400` to `200` (infinite scroll fetches remaining pages).
- Switched `AudioStreamProxy` to a single shared ephemeral `URLSession` (`urlCache = nil`, `httpMaximumConnectionsPerHost = 2`) with clean connection teardown on completion/`HEAD`/cancel.
- Capped `URLCache.shared` (`8 MB` mem / `32 MB` disk) and `OwnToneClient`'s `URLCache` (`2 MB` mem / `8 MB` disk).

## Live Server Environment (Reference)

Do **not** store SSH passwords or secrets in this repository.

- **Server:** `http://192.168.1.13:3689` (`library_name`: `"Berry"`, `owntone/29.2`, `websocket_port`: `3688`)
- **Deployment:** Docker container named `owntone` (`owntone/owntone:latest`) running on `192.168.1.13`
- **Container bind mounts:**
  - `/mnt/cdisk2/dockerfiles/owntone/config` → `/etc/owntone` (`owntone.conf`; backup created at `owntone.conf.bak-20261226`)
  - `/mnt/cdisk2/music` → `/music` (indexed library dir; playlists dir is `/music/BK-Songs/custom-playlist`, owned by `owntone:owntone`, `drwxrwxrwx`)
  - `/mnt/cdisk2/dockerfiles/owntone/cache` → `/var/cache/owntone`
- **Remote playlist configuration (enabled on 2026-12-26):**
  - `allow_modifying_stored_playlists = true`
  - `default_playlist_directory = "/music/BK-Songs/custom-playlist"`
  - Verified live via `GET http://192.168.1.13:3689/api/config`
- **Web app container (`daap-simple-web`):** Deployed at `/mnt/cdisk2/dockerfiles/daap-simple-web` on `192.168.1.13` (`http://192.168.1.13:3690` → `http://127.0.0.1:3689`, `CPU=0.02%`, `MEM=15.38 MiB`). See **[WebAppSpec.md](WebAppSpec.md)** for full endpoints, ES5/iOS 9.3.5 compatibility rules, `Range`/`206` fixes, MP3 download, and Cloudflare Tunnel security notes.
- **Library size observed:** 3,645 songs, 924 artists, 1,453 albums (~20.9 GB)
- **Outputs observed:** `DietPi` (AirPlay 1, `alac`) and `Computer` (ALSA, `pcm`)

## Verified OwnTone 29.2 API Quirks & Gotchas

These behaviors were verified directly against `192.168.1.13:3689` — preserve the workarounds when modifying `OwnToneClient` or `AudioStreamProxy`:

1. **`GET /api/library/tracks` returns `400 Bad Request`.**
   - Use `GET /api/search?type=track&expression=media_kind is music&limit=<n>&offset=<n>` instead (implemented in `fetchMusicTracks`).
2. **`GET /api/library/artists/{id}/tracks` returns `400 Bad Request`.**
   - Use `GET /api/search?type=track&expression=album_artist is "<name>" or artist is "<name>"&limit=500` (implemented in `fetchArtistTracks`).
   - `GET /api/library/artists/{id}/albums` and `GET /api/library/albums/{id}/tracks` work normally.
3. **`HEAD` on `/artwork/...` and `/api/library/playlists/{id}` returns `400 Bad Request`.**
   - Use `GET` requests for artwork (`200 OK` JPEG or `204 No Content`).
4. **Leading `./` on group `artwork_url` values.**
   - Artist/album artwork URLs come back like `"./artwork/group/222"`. Always normalize via `ServerConfig.resolvedArtworkURL(_:)`.
5. **DAAP stream `Content-Type` header.**
   - `GET /databases/1/items/{id}.mp3` returns valid raw MP3 bytes (starts with `ID3`) and supports `Range` (`206 Partial Content`), **but** sets `Content-Type: application/x-dmap-tagged`.
   - `AudioStreamProxy` binds on `127.0.0.1:<ephemeral>`, forwards `Range` headers, handles `HEAD` via `GET Range: bytes=0-0`, and rewrites `Content-Type` to `audio/mpeg`, `audio/mp4`, `audio/flac`, `audio/wav`, `audio/ogg`, etc. so `AVPlayer` plays and seeks reliably.
6. **Non-file URL tracks (`data_kind: "url"`).**
   - Requesting `/databases/1/items/{id}.mp3` for a URL track returns `500 Cannot stream non-file content`.
   - `AudioStreamProxy.playableURL(for:)` returns `track.path` directly when `data_kind == "url"` and `path` starts with `http://` or `https://`.
7. **Remote playlist creation uses the play queue.**
   - OwnTone creates stored `.m3u` playlists via `POST /api/queue/save?name=<name>` (requires `allow_modifying_stored_playlists = true` and `default_playlist_directory`).
   - Note: `OwnToneClient.remoteCreatePlaylistFromTracks` currently replaces the active server queue (`clear: true, startPlayback: false`) before calling `POST /api/queue/save`.
8. **Smart playlists may return `0` items via the API** (observed on `BK Murli` and `Recently Added` depending on server rules/content).

## Persistence

- **Server config (`ServerConfig`):** `UserDefaults.standard` under key `"DaapSimple.ServerConfig"` (defaults to `192.168.1.13:3689`).
- **Local playlists:** `~/Library/Application Support/DaapSimple/playlists.json` (ISO-8601 dates, atomic writes).

## Key Implementation Notes & Known Caveats

- `DaapSimpleApp` calls `NSApplication.shared.setActivationPolicy(.regular)` so the app activates cleanly with a Dock icon and menu bar when launched directly or via `open DaapSimple.app`, and caps `URLCache.shared` (`8 MB` mem / `32 MB` disk).
- `NSSavePanel` uses `nameFieldStringValue` (not `nameFieldString`).
- `PlaybackProgress` is isolated from `AppState` so only `SeekBarView` redraws during playback ticks (reduced idle CPU from ~10–12% to ~0.1%, memory footprint ~73 MB).
- `OwnToneClient` is an `actor` with bounded `URLCache` (`2 MB` mem / `8 MB` disk); `AudioStreamProxy` uses `NWListener` + a single shared ephemeral `URLSession` with semaphore backpressure and clean socket shutdown.
- **macOS 12 compatibility:** `ContentView` falls back to `NavigationView` (`.columns`) below macOS 13; `CompatViews.swift` provides `EmptyStateView` (instead of macOS 14 `ContentUnavailableView`) and `groupedFormStyleIfAvailable()`; `SidebarView` uses an optional `Binding<SidebarSection?>`.
- Remote polling runs every `1.5s` only while `playbackTarget == .remoteServer` and skips publishing unchanged state.
- No automated XCTest/Swift Testing target exists yet.

## Verification Checklist After Changes

1. Run `./scripts/build-app.sh` (or `./scripts/build-app.sh --releases` when shipping) — confirm clean release compile, `AppIcon.icns` generation, and ad-hoc signature.
2. When building dual releases, verify both artifacts:
   - `file releases/DaapSimple-arm64-macOS12+.app/Contents/MacOS/DaapSimple` → `arm64`
   - `file releases/DaapSimple-x86_64-macOS12.app/Contents/MacOS/DaapSimple` → `x86_64`
   - `otool -l <binary> | grep -A 4 LC_BUILD_VERSION` → `minos 12.0`
   - `codesign --verify --deep --strict releases/DaapSimple-*.app`
3. Launch `open DaapSimple.app` and verify process is running (`pgrep DaapSimple`).
4. Verify the proxy port from `lsof` (`awk '/DaapSimpl.*LISTEN/ {print $9}'`) responds cleanly:
   - `curl -sS -I "http://127.0.0.1:<port>/item/3772.mp3"` → `200 OK`, `Content-Type: audio/mpeg`, `Accept-Ranges: bytes`
   - `curl -sS -r 0-63 -D - -o /dev/null "http://127.0.0.1:<port>/item/3772.mp3"` → `206 Partial Content`
   - Check `lsof -iTCP -n -P -p "$(pgrep DaapSimple)"` shows no lingering `CLOSED` sockets.
5. Verify OwnTone server reachability when testing API changes:
   - `curl -sS "http://192.168.1.13:3689/api/config"`
   - Confirm `allow_modifying_stored_playlists` matches expectations before testing remote playlist writes.
