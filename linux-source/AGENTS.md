# AGENTS.md

Developer notes for `daap-simple-linux`, the native GTK 4 / libadwaita + GStreamer Linux port of `nk-gears/daap-simple`.

## Architecture

```text
daap-simple-linux/
├── daap-simple-linux               # Executable launcher
├── pyproject.toml
├── data/
│   ├── daap-simple-linux.svg
│   └── io.github.nkgears.DaapSimple.desktop
├── scripts/
│   └── install-desktop.sh          # Installs launcher, SVG icon, .desktop (--uninstall supported)
├── daap_simple/
│   ├── __init__.py                 # APP_ID & version
│   ├── __main__.py                 # Adw.Application, CSS, keyboard actions
│   ├── models.py                   # Dataclasses, ServerConfig (HTTP/HTTPS), formatters
│   ├── owntone_client.py           # Thread-safe stdlib JSON API client w/ OwnTone 29.2 workarounds
│   ├── audio_proxy.py              # ThreadingHTTPServer 127.0.0.1 MIME/HEAD/Range proxy
│   ├── playlist_store.py           # XDG JSON config & playlists (corrupt-file backup) + M3U export
│   ├── artwork_cache.py            # Bounded LRU + 32 MB disk GET-only artwork loader
│   ├── player.py                   # GStreamer 1.0 playbin wrapper
│   ├── mpris.py                    # Native Gio D-Bus MPRIS2 service
│   ├── app_state.py                # Central controller (isolated progress callbacks, shuffle history)
│   ├── style.css
│   └── ui/
│       ├── widgets.py              # ArtworkWidget, SectionHeader, TrackListWidget
│       ├── sidebar.py              # Server status, nav, server & local playlists + context menus
│       ├── main_content.py         # Tracks, Artists, Albums, Playlists, Queue & Outputs, Search
│       ├── now_playing_bar.py      # Bottom player bar, seek bar, volume, outputs popover
│       ├── dialogs.py              # Settings, Create/Rename Playlist, M3U FileDialog
│       └── window.py               # Adw.ApplicationWindow + NavigationSplitView + ToastOverlay
└── tests/
    └── test_core.py                # unittest suite for models, client, proxy, and playlist store
```

## Verified OwnTone 29.2 API Quirks (Preserved)

1. `GET /api/library/tracks` returns `400` → use `GET /api/search?type=track&expression=media_kind is music`.
2. `GET /api/library/artists/{id}/tracks` returns `400` → use `GET /api/search?type=track&expression=album_artist is "..." or artist is "..."` (paginated).
3. `HEAD` on `/artwork/...` returns `400` → `ArtworkCache` uses `GET`.
4. Leading `./` on `artwork_url` → normalized in `ServerConfig.resolved_artwork_url`.
5. `GET /databases/1/items/{id}.mp3` sets `Content-Type: application/x-dmap-tagged` → rewritten by `AudioStreamProxy`.
6. `data_kind: "url"` tracks fail via `/databases/1/items/...` → streamed directly from `track.path`.
7. `POST /api/queue/save` creates stored playlists from the active queue → `remote_create_playlist_from_tracks` snapshots and restores the previous queue inside `try/finally`.

## Verification Commands

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q daap_simple tests
desktop-file-validate data/io.github.nkgears.DaapSimple.desktop
```
