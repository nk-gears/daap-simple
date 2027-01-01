# WebAppSpec.md

Technical specification and operational guide for the **DaapSimple ES5 Web App** (`web-app/`), built for legacy **iOS 9.3.5 (iPad 2 / iPad 3)** and **iOS 10.3.3 (iPad 4)** Safari as well as modern browsers — **no jailbreak, no 7-day sideload expiry**.

---

## 1. Overview & Features

- **Home Screen Web App (Safari-backed):** Add to Home Screen via Safari **Share → Add to Home Screen** (`180×180` `apple-touch-icon.png`). `apple-mobile-web-app-capable` is intentionally **omitted** so iOS 9/10 opens the icon in regular Safari — enabling background audio on Smart Cover close / app switch and preserving the tab instead of cold-reloading. `localStorage` also restores the last view, target, queue (capped at 200 tracks), active track, and position after any full reload.
- **Dual Playback:**
  - **This Device:** HTML5 `<audio>` streaming via the local proxy (or proxied external URL streams).
  - **OwnTone Server:** Remote control of OwnTone player, queue, seek, volume, shuffle, repeat, and AirPlay/ALSA outputs (`DietPi` / `Computer`), polling every `2s` only while in Server mode.
- **Library & Search:** All Tracks (paginated, 150/page + `Load More`), Artists, Albums with artwork, **Rated** (filter chips: `All Rated`, `★ 5`, `★ 4+`, `★ 3+`, `★ 2+`, `★ 1+`, `Unrated` via OwnTone `rating` expressions), Server Playlists, Server Queue & Outputs, and debounced search.
- **Shared Saved Playlists:** Server-persisted JSON playlists shared across all devices (create, rename, delete, clone server playlist, save directly to OwnTone `.m3u`, and download `.m3u`).
- **Now Playing MP3 Download & Ratings:** `MP3 ↓` button next to `Outputs` downloads the active track with embedded metadata + cover art + `POPM` rating; 5-star ratings save directly to OwnTone via `PUT /api/library/tracks/<id>?rating=<0|20|40|60|80|100>` (Now Playing bar, track rows, and `…` action modal).
- **Responsive UI:** Fixed sidebar on iPad landscape (`> 820px`), slide-out drawer with hamburger menu on portrait/phones (`<= 820px`), touch-friendly `…` action modals.

---

## 2. Directory Layout

```text
web-app/
├── server.py                   # Python 3 stdlib HTTP server & proxy (zero pip deps)
├── Dockerfile                  # python:3.12-alpine + mutagen (195 KB) with /health check
├── docker-compose.yml          # Host-network deployment on port 3690
└── public/
    ├── index.html              # Home Screen meta tags, layout shell, ?v=8 cache-busters
    ├── styles.css              # iOS 9 Safari-safe CSS (no vars/grid/gap/backdrop-filter)
    ├── app.js                  # Strict ES5 client (XMLHttpRequest, HTML5 <audio>)
    └── apple-touch-icon.png    # 180x180 Home Screen icon
```

Runtime data (ignored by git): `web-app/data/playlists.json`.

---

## 3. Deployment (`192.168.1.13`)

Do **not** store SSH passwords or secrets in this repository.

- **Live URL (LAN):** `http://192.168.1.13:3690`
- **Container:** `daap-simple-web` (`python:3.12-alpine`), `restart: unless-stopped`
- **Host path:** `/mnt/cdisk2/dockerfiles/daap-simple-web`
- **Network mode:** `host` (`PORT=3690` → `OWNTONE_URL=http://127.0.0.1:3689`)
- **Persistent volume:** `./data:/data` (`/mnt/cdisk2/dockerfiles/daap-simple-web/data/playlists.json`)
- **Observed resource usage:** `CPU=0.02%`, `MEM=15.38 MiB`

### Deploy / Update

```bash
cd web-app
python3 -m py_compile server.py && rm -rf __pycache__
# Copy server.py, Dockerfile, docker-compose.yml, public/ to /mnt/cdisk2/dockerfiles/daap-simple-web
docker compose up -d --build
```

---

## 4. Backend HTTP Endpoints (`server.py`)

| Endpoint | Method(s) | Purpose |
| :--- | :--- | :--- |
| `/health` | `GET` | Healthcheck → `{"ok": true, "owntone": "..."}` |
| `/api/*` | `GET`, `POST`, `PUT`, `DELETE` | Same-origin proxy to OwnTone JSON API (eliminates CORS) |
| `/artwork/*` | `GET`, `HEAD` | Proxies OwnTone artwork (`GET` upstream; handles `204` and caches 24h) |
| `/stream/<id>.<ext>` | `GET`, `HEAD` | Proxies `/databases/1/items/<id>.<ext>` with MIME rewrite + RFC-7233 `206` ranges. Supports `?download=1&name=<title>` |
| `/stream-url?url=<enc>` | `GET`, `HEAD` | Proxies `data_kind: "url"` external `http(s)://` tracks so iOS 9 avoids expired TLS root certs. Supports `?download=1&name=<title>` |
| `/web-playlists` | `GET`, `POST` | List or create shared custom playlists |
| `/web-playlists/<id>` | `GET`, `PUT`, `DELETE` | Read, rename/update tracks, or delete a shared playlist |
| `/web-playlists/<id>/m3u` | `GET` | Export `.m3u` (`?mode=paths` for OwnTone `/music/...` paths, `?mode=urls` for HTTP stream URLs) |
| `/client-log?m=<msg>` | `GET` | Debug beacon logging client playback events, `audio.error.code`, and `User-Agent` to container stdout |
| `/*` | `GET`, `HEAD` | Serves static assets from `public/` (safe subpath check) |

---

## 5. Strict iOS 9.3.5 / 10.3.3 Compatibility Rules

When editing `web-app/public/`:

- **JavaScript (`app.js`) — strict ES5 only:**
  - Use `var`, `function () {}`, `XMLHttpRequest`, string `+` concatenation, and classic `for` loops.
  - **Do NOT use:** `let`, `const`, arrow functions (`=>`), template literals (`` ` ``), `fetch()`, `Promise`, `async`/`await`, `class`, `for..of`, destructuring, spread `...`, `Object.assign`, `.includes()`, or `.find()`.
  - Wrap `window.localStorage` access in `try/catch` (iOS 9 throws in Private Browsing).
  - Always call `audio.play()` **synchronously** inside the user tap handler (iOS 9 autoplay restriction).
  - Bump query string versions (currently `?v=4`) in `index.html` whenever updating `app.js` or `styles.css` so Safari reloads assets immediately.
- **CSS (`styles.css`) — iOS 9 Safari safe:**
  - **Do NOT use:** CSS custom properties (`var(--x)`), CSS Grid (`display: grid`), flexbox `gap`, `backdrop-filter`, `inset`, or `aspect-ratio`.
  - Use classic absolute/inline-block layouts, `-webkit-overflow-scrolling: touch`, and `44px+` touch targets.

---

## 6. Verified Streaming & Playback Fixes

Confirmed live on a real **iPad running iOS 9.3.5** (`iPad; CPU OS 9_3_5`, `AppleWebKit/601.1.46`):

1. **OwnTone 29.2 `Range` quirks:**
   - `Range: bytes=0-` (open-ended) and `Range: bytes=0-0` return **`200 OK` without `Content-Range`** from OwnTone 29.2. iOS 9 Safari `<audio>` requires strict `206 Partial Content` + `Content-Range`.
   - `server.py` probes total size with `Range: bytes=0-1`, converts open-ended / `0-0` requests into explicit `bytes=<start>-<end>`, and slices upstream responses if needed so every ranged request returns exact `206 Partial Content`, `Content-Range`, `Content-Length`, and `Accept-Ranges: bytes`.
2. **MIME rewrite:**
   - Replaces OwnTone's `Content-Type: application/x-dmap-tagged` with `audio/mpeg`, `audio/mp4`, `audio/flac`, `audio/wav`, `audio/ogg`, `audio/aac`, or `audio/aiff`.
3. **Cache header & `<audio>` reuse:**
   - Serves audio streams with `Cache-Control: public, max-age=3600` (older iOS CoreMedia dislikes `no-cache` on progressive `<audio>`).
   - `loadLocalIndex()` calls `audio.pause(); audio.setAttribute("src", url); audio.load(); audio.play();`.
4. **Live-verified iPad 9.3.5 playback trace (track `3325.mp3`):**
   - `Range=bytes=0-1` → `206 0-1/12028704`
   - `Range=bytes=0-12028703` → `206 0-12028703/12028704`
   - `loadedmetadata dur=299.976 ready=1` → `playing`
   - Scrubbing (`bytes=557480-`, `5832704-`, `10092544-`) → all `206`.
5. **Tagged MP3/M4A/FLAC download (`v5`):**
   - When `?download=1&id=<track_id>` is passed, `server.py` fetches full metadata from `/api/library/tracks/<id>` and cover art (`/artwork/item/<id>`, falling back to `/artwork/group/<album_id>`), losslessly embeds all tags + cover JPEG using **`mutagen`** (ID3v2.3 for MP3: `TIT2`, `TPE1`, `TALB`, `TPE2`, `TCOM`, `TCON`, `TRCK`, `TPOS`, `TDRC`, `COMM`, `USLT`, `APIC`; plus MP4 & FLAC), and sends **`Artist - Title.<ext>`** (omitting `Unknown artist` and duplicate extensions) via both ASCII `filename=` and RFC 5987 **`filename*=UTF-8''...`**.
   - Normal streaming (without `download=1`) stays zero-overhead direct byte proxying.
   - **iOS 9.3.5 Safari caveat:** Has no Files app / download manager, so tapping `MP3 ↓` opens/plays the stream rather than saving to disk (desktop, Android, and modern iOS/iPadOS download directly).

---

## 7. Cloudflare Tunnel & Security Notes

- **Relative URLs:** All client requests are same-origin relative paths (`/api/*`, `/artwork/*`, `/stream/*`, `/web-playlists`), so pointing a Cloudflare Tunnel hostname to `http://127.0.0.1:3690` works cleanly on modern devices without CORS/WebSocket issues.
- **iOS 9.3.5 TLS caveat:** Cloudflare edge HTTPS uses modern root CAs and TLS ciphers that iOS 9.3.5 Safari frequently rejects. Keep using `http://192.168.1.13:3690` on LAN (or a VPN/WireGuard/Tailscale subnet route) for iPad 2/3.
- **Before exposing publicly:**
  - `daap-simple-web` has **no built-in authentication** — protect it with **Cloudflare Access (Zero Trust)** on public hostnames.
  - **Harden `/stream-url`:** Currently proxies arbitrary `http(s)://` URLs (SSRF / open-proxy risk if public). Restrict it to an allowlist or look up URLs by OwnTone `track_id` before exposing externally.
  - **M3U URLs:** Update `m3u?mode=urls` to respect `X-Forwarded-Proto` if serving over HTTPS.
  - **Optional cleanup:** Remove `/client-log` once debugging is no longer needed.

---

## 8. Verification Checklist

```bash
# Syntax & ES5/CSS compatibility
python3 -m py_compile web-app/server.py && rm -rf web-app/__pycache__
grep -nE "\b(let|const|class|async|await)\b|=>|\`|\bfetch\(|\bPromise\b|\.includes\(|\.find\(|Object\.assign" web-app/public/app.js
grep -nE "var\(|display:\s*grid|backdrop-filter|\bgap:|aspect-ratio" web-app/public/styles.css

# Live checks against http://192.168.1.13:3690
curl -sS "http://192.168.1.13:3690/health"
curl -sS -I "http://192.168.1.13:3690/stream/5797.mp3"
curl -sS -r 0-0 -D - -o /dev/null "http://192.168.1.13:3690/stream/5797.mp3"      # expect 206 0-0/...
curl -sS -r 0-1 -D - -o /dev/null "http://192.168.1.13:3690/stream/5797.mp3"      # expect 206 0-1/...
curl -sS -m 2 -r 0- -D - -o /dev/null "http://192.168.1.13:3690/stream/5797.mp3"  # expect 206 0-...
curl -sS -I "http://192.168.1.13:3690/stream/5493.mp3?download=1&name=Test"       # expect Content-Disposition: attachment
```
