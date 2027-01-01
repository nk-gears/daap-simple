/* DaapSimple Web Client - Strict ES5 for iOS 9.3.5 (iPad 2/3) & iOS 10.3.3 (iPad 4) Safari */
(function () {
  "use strict";

  var state = {
    connected: false,
    config: null,
    stats: null,
    target: "local", // "local" or "remote"
    section: "allTracks",
    activePlaylistId: null,
    activeArtistName: null,
    activeAlbum: null,
    searchQuery: "",
    searchTimer: null,
    pollTimer: null,
    toastTimer: null,

    allTracks: [],
    allTracksTotal: 0,
    ratingFilter: "any", // any | 5 | 4+ | 3+ | 2+ | 1+ | 0
    artists: [],
    albums: [],
    remotePlaylists: [],
    localPlaylists: [],
    currentTracks: [],

    // Local HTML5 audio queue
    localQueue: [],
    localIndex: -1,
    localShuffle: false,
    localRepeat: "off", // off | all | single
    localVolume: 0.85,
    seeking: false,

    // Remote OwnTone state
    remotePlayer: null,
    remoteQueue: [],
    remoteOutputs: []
  };

  var audio = document.getElementById("audio-player");
  var STATE_KEY = "daap_ui_state_v1";
  var pendingRestoreTime = 0;
  var lastStateSaveAt = 0;
  var stateReady = false;

  function slimTrack(t) {
    if (!t) return null;
    return {
      id: t.id,
      title: t.title || "",
      artist: t.artist || "",
      album: t.album || "",
      length_ms: t.length_ms || 0,
      type: t.type || "mp3",
      data_kind: t.data_kind || "",
      path: t.path || "",
      uri: t.uri || "",
      artwork_url: t.artwork_url || "",
      rating: t.rating || 0
    };
  }

  function readSavedUIState() {
    try {
      var raw = window.localStorage.getItem(STATE_KEY);
      if (!raw) return null;
      return JSON.parse(raw);
    } catch (e) {
      return null;
    }
  }

  function saveUIState(force) {
    if (!stateReady) return;
    var now = (new Date()).getTime();
    if (!force && now - lastStateSaveAt < 3000) return;
    lastStateSaveAt = now;

    // Cap stored queue at 200 tracks around localIndex to stay well within iOS 9 localStorage quota
    var qSlice = [];
    var savedIdx = -1;
    if (state.localQueue && state.localQueue.length) {
      var maxQ = 200;
      var start = 0;
      var end = state.localQueue.length;
      if (end > maxQ) {
        var anchor = state.localIndex >= 0 ? state.localIndex : 0;
        start = Math.max(0, anchor - 50);
        end = Math.min(state.localQueue.length, start + maxQ);
        start = Math.max(0, end - maxQ);
      }
      for (var i = start; i < end; i++) {
        qSlice.push(slimTrack(state.localQueue[i]));
      }
      if (state.localIndex >= start && state.localIndex < end) {
        savedIdx = state.localIndex - start;
      }
    }

    var savedAlbum = null;
    if (state.activeAlbum) {
      savedAlbum = {
        id: state.activeAlbum.id,
        name: state.activeAlbum.name || "",
        artist: state.activeAlbum.artist || "",
        artwork_url: state.activeAlbum.artwork_url || ""
      };
    }

    var curTime = 0;
    if (pendingRestoreTime > 0) {
      curTime = pendingRestoreTime;
    } else if (audio && audio.currentTime && isFinite(audio.currentTime) && audio.currentTime > 0) {
      curTime = Math.floor(audio.currentTime);
    }

    var payload = {
      target: state.target,
      section: state.section,
      activePlaylistId: state.activePlaylistId,
      activeArtistName: state.activeArtistName,
      activeAlbum: savedAlbum,
      ratingFilter: state.ratingFilter,
      localShuffle: !!state.localShuffle,
      localRepeat: state.localRepeat || "off",
      localQueue: qSlice,
      localIndex: savedIdx,
      localTime: curTime
    };
    try {
      window.localStorage.setItem(STATE_KEY, JSON.stringify(payload));
    } catch (e) {}
  }

  function el(id) {
    return document.getElementById(id);
  }

  function trim(s) {
    return String(s || "").replace(/^\s+|\s+$/g, "");
  }

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatMs(ms) {
    var n = parseInt(ms, 10) || 0;
    if (n <= 0) return "0:00";
    var total = Math.floor(n / 1000);
    var h = Math.floor(total / 3600);
    var m = Math.floor((total % 3600) / 60);
    var s = total % 60;
    var sStr = s < 10 ? "0" + s : "" + s;
    if (h > 0) {
      var mStr = m < 10 ? "0" + m : "" + m;
      return h + ":" + mStr + ":" + sStr;
    }
    return m + ":" + sStr;
  }

  function safeDecode(s) {
    var str = String(s || "");
    try {
      return decodeURIComponent(str);
    } catch (e) {
      return str;
    }
  }

  function trackTitle(t) {
    return safeDecode(t.title || ("Track " + t.id));
  }

  function resolveArtwork(raw) {
    if (!raw) return "";
    var s = trim(raw);
    if (!s) return "";
    if (s.indexOf("http://") === 0 || s.indexOf("https://") === 0) return s;
    if (s.indexOf("./") === 0) s = s.substring(2);
    if (s.indexOf("/") !== 0) s = "/" + s;
    return s;
  }

  function trackStreamUrl(t) {
    if (t.data_kind === "url" && t.path) {
      var lp = String(t.path).toLowerCase();
      if (lp.indexOf("http://") === 0 || lp.indexOf("https://") === 0) {
        // Proxy external HTTPS streams through the server so iOS 9/10 avoids old TLS root cert errors
        return "/stream-url?url=" + encodeURIComponent(t.path);
      }
    }
    var ext = String(t.type || "mp3").toLowerCase();
    if (ext === "alac") ext = "m4a";
    if (!ext || ext.length > 5) ext = "mp3";
    return "/stream/" + t.id + "." + ext;
  }

  function trackUri(t) {
    return t.uri || ("library:track:" + t.id);
  }

  function xhrJSON(method, url, body, cb) {
    var xhr = new XMLHttpRequest();
    xhr.open(method, url, true);
    if (body !== null && body !== undefined) {
      xhr.setRequestHeader("Content-Type", "application/json");
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      if (xhr.status >= 200 && xhr.status < 300) {
        var data = null;
        if (xhr.responseText) {
          try {
            data = JSON.parse(xhr.responseText);
          } catch (e) {
            data = null;
          }
        }
        cb(null, data, xhr.status);
      } else {
        cb("HTTP " + xhr.status + (xhr.responseText ? ": " + xhr.responseText.substring(0, 120) : ""), null, xhr.status);
      }
    };
    xhr.onerror = function () {
      cb("Network error", null, 0);
    };
    if (body !== null && body !== undefined) {
      xhr.send(JSON.stringify(body));
    } else {
      xhr.send();
    }
  }

  function showToast(msg, isErr) {
    var t = el("toast");
    t.textContent = msg;
    t.className = isErr ? "error" : "";
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(function () {
      t.className = "hidden";
    }, isErr ? 4200 : 2400);
  }

  function toggleSidebar(open) {
    var sb = el("sidebar");
    var bd = el("sidebar-backdrop");
    if (open) {
      sb.className = "open";
      bd.className = "";
    } else {
      sb.className = "";
      bd.className = "hidden";
    }
  }

  function openModal(title, renderFn) {
    el("modal-title").textContent = title;
    var body = el("modal-body");
    body.innerHTML = "";
    renderFn(body);
    el("modal-overlay").className = "";
  }

  function closeModal() {
    el("modal-overlay").className = "hidden";
  }

  function makeButton(text, cls, onClick) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.textContent = text;
    b.onclick = onClick;
    return b;
  }

  function findLocalPlaylist(id) {
    for (var i = 0; i < state.localPlaylists.length; i++) {
      if (state.localPlaylists[i].id === id) return state.localPlaylists[i];
    }
    return null;
  }

  function findRemotePlaylist(id) {
    for (var i = 0; i < state.remotePlaylists.length; i++) {
      if (state.remotePlaylists[i].id === id) return state.remotePlaylists[i];
    }
    return null;
  }

  function findCurrentRemoteItem() {
    if (!state.remotePlayer || !state.remotePlayer.item_id) return null;
    for (var i = 0; i < state.remoteQueue.length; i++) {
      if (state.remoteQueue[i].id === state.remotePlayer.item_id) {
        return state.remoteQueue[i];
      }
    }
    return null;
  }

  function canModifyRemote() {
    return !!(state.config && state.config.allow_modifying_stored_playlists);
  }

  // --- Initial Load ---
  function restoreInitialSection(saved) {
    stateReady = true;
    if (!saved) {
      selectSection("allTracks");
      return;
    }
    var sec = saved.section || "allTracks";
    if (sec === "localPlaylist" && saved.activePlaylistId && findLocalPlaylist(saved.activePlaylistId)) {
      state.activePlaylistId = saved.activePlaylistId;
      selectSection("localPlaylist");
    } else if (sec === "remotePlaylist" && saved.activePlaylistId && findRemotePlaylist(saved.activePlaylistId)) {
      state.activePlaylistId = saved.activePlaylistId;
      selectSection("remotePlaylist");
    } else if (sec === "albums" && saved.activeAlbum && saved.activeAlbum.id) {
      state.section = "albums";
      updateSidebarHighlight();
      loadAlbumTracks(saved.activeAlbum);
    } else if (sec === "artists" && saved.activeArtistName) {
      state.section = "artists";
      updateSidebarHighlight();
      loadArtistTracks({ name: saved.activeArtistName });
    } else if (sec === "artists" || sec === "albums" || sec === "topRated" || sec === "serverQueue" || sec === "allTracks") {
      selectSection(sec);
    } else {
      selectSection("allTracks");
    }
    if (saved.target === "remote") {
      setTarget("remote");
    } else {
      updatePlayerBar();
    }
  }

  function bootstrap() {
    try {
      var savedVol = window.localStorage.getItem("daap_vol");
      if (savedVol !== null) {
        var pv = parseFloat(savedVol);
        if (!isNaN(pv) && pv >= 0 && pv <= 1) state.localVolume = pv;
      }
    } catch (e) {}
    audio.volume = state.localVolume;
    el("vol-slider").value = Math.round(state.localVolume * 100);

    var saved = readSavedUIState();
    if (saved) {
      if (saved.ratingFilter) state.ratingFilter = saved.ratingFilter;
      state.localShuffle = !!saved.localShuffle;
      if (saved.localRepeat === "off" || saved.localRepeat === "all" || saved.localRepeat === "single") {
        state.localRepeat = saved.localRepeat;
      }
      if (saved.localQueue && saved.localQueue.length && typeof saved.localIndex === "number" && saved.localIndex >= 0 && saved.localIndex < saved.localQueue.length) {
        state.localQueue = saved.localQueue;
        state.localIndex = saved.localIndex;
        pendingRestoreTime = (typeof saved.localTime === "number" && saved.localTime > 0) ? saved.localTime : 0;
        var lt = state.localQueue[state.localIndex];
        if (lt && lt.id) {
          audio.setAttribute("src", trackStreamUrl(lt));
        }
      }
      if (saved.target === "remote") {
        state.target = "remote";
        el("target-local").className = "seg-btn";
        el("target-remote").className = "seg-btn active";
      }
      updatePlayerBar();
    }

    xhrJSON("GET", "/api/config", null, function (err, cfg) {
      if (err || !cfg) {
        state.connected = false;
        updateStatusUI();
        renderError("Unable to reach OwnTone server via proxy (" + (err || "no response") + ").");
        return;
      }
      state.connected = true;
      state.config = cfg;
      el("brand-name").textContent = cfg.library_name || "OwnTone";
      el("target-remote").textContent = cfg.library_name || "Server";
      updateStatusUI();

      loadStats();
      loadRatedCount();
      refreshRemoteState();

      var initDone = 0;
      function afterPlaylists() {
        initDone++;
        if (initDone === 2) {
          restoreInitialSection(saved);
        }
      }
      loadRemotePlaylists(afterPlaylists);
      loadLocalPlaylists(afterPlaylists);
    });
  }

  function updateStatusUI() {
    el("status-dot").className = "dot " + (state.connected ? "dot-on" : "dot-off");
    if (state.connected && state.config) {
      el("server-meta-line").textContent =
        "OwnTone " + (state.config.version || "") +
        " · Playlists: " + (canModifyRemote() ? "Read/Write" : "Read-only");
    } else {
      el("server-meta-line").textContent = "Disconnected";
    }
  }

  function loadStats() {
    xhrJSON("GET", "/api/library", null, function (err, stats) {
      if (err || !stats) return;
      state.stats = stats;
      el("badge-songs").textContent = stats.songs || 0;
      el("badge-artists").textContent = stats.artists || 0;
      el("badge-albums").textContent = stats.albums || 0;
    });
  }

  function loadRatedCount() {
    var url = "/api/search?type=track&expression=" + encodeURIComponent("media_kind is music and rating > 0") + "&limit=1";
    xhrJSON("GET", url, null, function (err, resp) {
      if (err || !resp || !resp.tracks) return;
      var badge = el("badge-rated");
      if (badge) badge.textContent = resp.tracks.total || 0;
    });
  }

  function loadRemotePlaylists(cb) {
    xhrJSON("GET", "/api/library/playlists", null, function (err, data) {
      if (!err && data) {
        state.remotePlaylists = data.items || [];
        renderSidebarPlaylists();
      }
      if (cb) cb();
    });
  }

  function loadLocalPlaylists(cb) {
    xhrJSON("GET", "/web-playlists", null, function (err, data) {
      if (!err && data) {
        state.localPlaylists = data.items || [];
        renderSidebarPlaylists();
      }
      if (cb) cb();
    });
  }

  function renderSidebarPlaylists() {
    var rWrap = el("remote-playlists-nav");
    rWrap.innerHTML = "";
    if (!state.remotePlaylists.length) {
      rWrap.innerHTML = '<div class="nav-empty">No server playlists</div>';
    } else {
      for (var i = 0; i < state.remotePlaylists.length; i++) {
        (function (pl) {
          var div = document.createElement("div");
          div.className = "nav-item" + (state.section === "remotePlaylist" && state.activePlaylistId === pl.id ? " active" : "");
          div.textContent = pl.name;
          if (pl.item_count > 0) {
            var sp = document.createElement("span");
            sp.className = "badge";
            sp.textContent = pl.item_count;
            div.appendChild(sp);
          }
          div.onclick = function () {
            state.activePlaylistId = pl.id;
            selectSection("remotePlaylist");
            toggleSidebar(false);
          };
          rWrap.appendChild(div);
        })(state.remotePlaylists[i]);
      }
    }

    var lWrap = el("local-playlists-nav");
    lWrap.innerHTML = "";
    if (!state.localPlaylists.length) {
      var empty = document.createElement("div");
      empty.className = "nav-empty";
      empty.textContent = "Tap + to create a playlist";
      lWrap.appendChild(empty);
    } else {
      for (var j = 0; j < state.localPlaylists.length; j++) {
        (function (pl) {
          var div = document.createElement("div");
          div.className = "nav-item" + (state.section === "localPlaylist" && state.activePlaylistId === pl.id ? " active" : "");
          div.textContent = pl.name;
          var sp = document.createElement("span");
          sp.className = "badge";
          sp.textContent = (pl.tracks ? pl.tracks.length : 0);
          div.appendChild(sp);
          div.onclick = function () {
            state.activePlaylistId = pl.id;
            selectSection("localPlaylist");
            toggleSidebar(false);
          };
          lWrap.appendChild(div);
        })(state.localPlaylists[j]);
      }
    }
  }

  function updateSidebarHighlight() {
    var items = document.querySelectorAll("#sidebar .nav-item[data-nav]");
    for (var i = 0; i < items.length; i++) {
      var nav = items[i].getAttribute("data-nav");
      items[i].className = "nav-item" + (state.section === nav ? " active" : "");
    }
    renderSidebarPlaylists();
  }

  function setHeader(title, subtitle, buttons) {
    el("section-title").textContent = title;
    el("section-subtitle").textContent = subtitle;
    var act = el("header-actions");
    act.innerHTML = "";
    if (buttons) {
      for (var i = 0; i < buttons.length; i++) {
        act.appendChild(buttons[i]);
      }
    }
  }

  function renderLoading(msg) {
    el("content").innerHTML = '<div class="empty-box"><div class="empty-title">' + esc(msg || "Loading...") + '</div></div>';
  }

  function renderError(msg) {
    el("content").innerHTML = '<div class="empty-box"><div class="empty-title">Error</div><div>' + esc(msg) + '</div></div>';
  }

  function selectSection(section) {
    state.section = section;
    state.activeAlbum = null;
    if (section !== "artists") state.activeArtistName = null;
    updateSidebarHighlight();
    saveUIState(true);

    if (trim(state.searchQuery)) {
      performSearch(trim(state.searchQuery));
      return;
    }

    if (section === "allTracks") {
      if (state.allTracks.length) {
        renderAllTracks();
      } else {
        loadAllTracks(false);
      }
    } else if (section === "artists") {
      loadArtists();
    } else if (section === "albums") {
      loadAlbums();
    } else if (section === "topRated") {
      loadRatedTracks(state.ratingFilter);
    } else if (section === "serverQueue") {
      renderLoading("Loading queue...");
      refreshRemoteState(function () {
        renderServerQueue();
      });
    } else if (section === "remotePlaylist") {
      loadRemotePlaylistTracks(state.activePlaylistId);
    } else if (section === "localPlaylist") {
      renderLocalPlaylist(state.activePlaylistId);
    }
  }

  // --- All Tracks ---
  function loadAllTracks(append) {
    if (!append) renderLoading("Loading tracks...");
    var offset = append ? state.allTracks.length : 0;
    var url = "/api/search?type=track&expression=" + encodeURIComponent("media_kind is music") + "&limit=150&offset=" + offset;
    xhrJSON("GET", url, null, function (err, resp) {
      if (err || !resp || !resp.tracks) {
        renderError("Failed to load tracks: " + (err || "unknown"));
        return;
      }
      var items = resp.tracks.items || [];
      state.allTracksTotal = resp.tracks.total || items.length;
      if (append) {
        for (var i = 0; i < items.length; i++) state.allTracks.push(items[i]);
      } else {
        state.allTracks = items;
      }
      if (state.section === "allTracks" && !trim(state.searchQuery)) {
        renderAllTracks();
      }
    });
  }

  function renderAllTracks() {
    var btns = [
      makeButton("Shuffle", "action-btn", function () { playTrackList(state.allTracks, true); }),
      makeButton("Play", "action-btn primary", function () { playTrackList(state.allTracks, false); })
    ];
    setHeader(
      "All Tracks",
      "Showing " + state.allTracks.length + " of " + state.allTracksTotal + " songs",
      btns
    );
    var opts = {};
    if (state.allTracks.length < state.allTracksTotal) {
      opts.onLoadMore = function () { loadAllTracks(true); };
    }
    renderTrackList(state.allTracks, opts);
  }

  // --- Artists ---
  function loadArtists() {
    if (state.artists.length) {
      renderArtistsList();
      return;
    }
    renderLoading("Loading artists...");
    xhrJSON("GET", "/api/library/artists?limit=500&offset=0", null, function (err, data) {
      if (err || !data) {
        renderError("Failed to load artists.");
        return;
      }
      state.artists = data.items || [];
      renderArtistsList();
    });
  }

  function renderArtistsList() {
    setHeader("Artists", state.artists.length + " artists", []);
    var c = el("content");
    c.innerHTML = "";
    for (var i = 0; i < state.artists.length; i++) {
      (function (artist) {
        var row = document.createElement("div");
        row.className = "artist-row";
        row.innerHTML =
          '<div class="artist-name">' + esc(artist.name) + '</div>' +
          '<div class="artist-sub">' + (artist.album_count || 0) + ' album(s) &middot; ' + (artist.track_count || 0) + ' track(s)</div>';
        row.onclick = function () {
          loadArtistTracks(artist);
        };
        c.appendChild(row);
      })(state.artists[i]);
    }
  }

  function loadArtistTracks(artist) {
    state.activeArtistName = artist.name;
    saveUIState(true);
    renderLoading("Loading " + artist.name + "...");
    var escaped = String(artist.name || "").replace(/"/g, '\\"');
    var expr = 'album_artist is "' + escaped + '" or artist is "' + escaped + '"';
    var url = "/api/search?type=track&expression=" + encodeURIComponent(expr) + "&limit=400";
    xhrJSON("GET", url, null, function (err, resp) {
      if (err || !resp) {
        renderError("Failed to load artist tracks.");
        return;
      }
      var tracks = (resp.tracks && resp.tracks.items) ? resp.tracks.items : [];
      var btns = [
        makeButton("< Artists", "action-btn", function () { state.activeArtistName = null; saveUIState(true); renderArtistsList(); }),
        makeButton("Save", "action-btn", function () { openCreatePlaylistModal(tracks); }),
        makeButton("Play", "action-btn primary", function () { playTrackList(tracks, false); })
      ];
      setHeader(artist.name, tracks.length + " track(s)", btns);
      renderTrackList(tracks, {});
    });
  }

  // --- Albums ---
  function loadAlbums() {
    if (state.albums.length) {
      renderAlbumsGrid();
      return;
    }
    renderLoading("Loading albums...");
    xhrJSON("GET", "/api/library/albums?limit=300&offset=0", null, function (err, data) {
      if (err || !data) {
        renderError("Failed to load albums.");
        return;
      }
      state.albums = data.items || [];
      renderAlbumsGrid();
    });
  }

  function renderAlbumsGrid() {
    setHeader("Albums", state.albums.length + " albums", []);
    var c = el("content");
    c.innerHTML = "";
    var wrap = document.createElement("div");
    wrap.className = "albums-wrap";
    for (var i = 0; i < state.albums.length; i++) {
      (function (album) {
        var card = document.createElement("div");
        card.className = "album-card";
        var artUrl = resolveArtwork(album.artwork_url);
        var artHtml = artUrl
          ? '<img src="' + esc(artUrl) + '" alt="">'
          : '&#9835;';
        card.innerHTML =
          '<div class="album-art-box">' + artHtml + '</div>' +
          '<div class="album-title">' + esc(album.name) + '</div>' +
          '<div class="album-artist">' + esc(album.artist) + '</div>';
        card.onclick = function () {
          loadAlbumTracks(album);
        };
        wrap.appendChild(card);
      })(state.albums[i]);
    }
    c.appendChild(wrap);
  }

  function loadAlbumTracks(album) {
    state.activeAlbum = album;
    saveUIState(true);
    renderLoading("Loading " + album.name + "...");
    xhrJSON("GET", "/api/library/albums/" + encodeURIComponent(album.id) + "/tracks", null, function (err, data) {
      if (err || !data) {
        renderError("Failed to load album tracks.");
        return;
      }
      var tracks = data.items || [];
      var btns = [
        makeButton("< Albums", "action-btn", function () { state.activeAlbum = null; saveUIState(true); renderAlbumsGrid(); }),
        makeButton("Save", "action-btn", function () { openCreatePlaylistModal(tracks); }),
        makeButton("Play", "action-btn primary", function () { playTrackList(tracks, false); })
      ];
      setHeader(album.name, album.artist + " · " + tracks.length + " track(s)", btns);
      renderTrackList(tracks, {});
    });
  }

  // --- Rated / Star Filter ---
  function ratingExprForFilter(flt) {
    if (flt === "5") return "media_kind is music and rating >= 100";
    if (flt === "4+") return "media_kind is music and rating >= 80";
    if (flt === "3+") return "media_kind is music and rating >= 60";
    if (flt === "2+") return "media_kind is music and rating >= 40";
    if (flt === "1+") return "media_kind is music and rating >= 20";
    if (flt === "0") return "media_kind is music and rating = 0";
    return "media_kind is music and rating > 0";
  }

  function loadRatedTracks(flt) {
    state.ratingFilter = flt || "any";
    saveUIState(true);
    var expr = ratingExprForFilter(state.ratingFilter);
    renderLoading("Loading rated tracks...");
    var url = "/api/search?type=track&expression=" + encodeURIComponent(expr) + "&limit=300&offset=0";
    xhrJSON("GET", url, null, function (err, resp) {
      if (err || !resp || !resp.tracks) {
        renderError("Failed to load rated tracks.");
        return;
      }
      var tracks = resp.tracks.items || [];
      var total = resp.tracks.total || tracks.length;
      if (state.ratingFilter === "any") {
        var b = el("badge-rated");
        if (b) b.textContent = total;
      }
      var btns = tracks.length ? [
        makeButton("Save", "action-btn", function () { openCreatePlaylistModal(tracks); }),
        makeButton("Shuffle", "action-btn", function () { playTrackList(tracks, true); }),
        makeButton("Play", "action-btn primary", function () { playTrackList(tracks, false); })
      ] : [];
      var title = state.ratingFilter === "0" ? "Unrated Tracks" : (state.ratingFilter === "any" ? "Rated Tracks" : ("Rated " + state.ratingFilter + " Stars"));
      setHeader(title, total + " track(s)" + (total > tracks.length ? (" (showing " + tracks.length + ")") : ""), btns);

      var c = el("content");
      c.innerHTML = "";
      var strip = document.createElement("div");
      strip.className = "outputs-strip";
      var filters = [
        { k: "any", label: "All Rated" },
        { k: "5", label: "★ 5" },
        { k: "4+", label: "★ 4+" },
        { k: "3+", label: "★ 3+" },
        { k: "2+", label: "★ 2+" },
        { k: "1+", label: "★ 1+" },
        { k: "0", label: "Unrated" }
      ];
      for (var i = 0; i < filters.length; i++) {
        (function (f) {
          var chip = document.createElement("button");
          chip.type = "button";
          chip.className = "output-chip" + (state.ratingFilter === f.k ? " selected" : "");
          chip.textContent = f.label;
          chip.onclick = function () {
            loadRatedTracks(f.k);
          };
          strip.appendChild(chip);
        })(filters[i]);
      }
      c.appendChild(strip);

      var listWrap = document.createElement("div");
      c.appendChild(listWrap);
      if (!tracks.length) {
        var empty = document.createElement("div");
        empty.className = "empty-box";
        empty.innerHTML = '<div class="empty-title">No Matching Tracks</div><div>Rate songs using the stars in Now Playing or the &hellip; menu.</div>';
        listWrap.appendChild(empty);
      } else {
        renderTrackListInto(listWrap, tracks, {});
      }
    });
  }

  // --- Remote Playlist ---
  function loadRemotePlaylistTracks(plId) {
    var pl = findRemotePlaylist(plId);
    renderLoading("Loading playlist...");
    xhrJSON("GET", "/api/library/playlists/" + encodeURIComponent(plId) + "/tracks?limit=500&offset=0", null, function (err, data) {
      if (err || !data) {
        renderError("Failed to load playlist tracks.");
        return;
      }
      var tracks = data.items || [];
      var btns = [
        makeButton("Clone", "action-btn", function () {
          createLocalPlaylist((pl ? pl.name : "Playlist"), tracks);
        }),
        makeButton("Shuffle", "action-btn", function () { playTrackList(tracks, true); }),
        makeButton("Play", "action-btn primary", function () { playTrackList(tracks, false); })
      ];
      setHeader(
        pl ? pl.name : "Server Playlist",
        tracks.length + " track(s)" + (pl && pl.smart_playlist ? " · Smart Playlist" : ""),
        btns
      );
      if (!tracks.length) {
        el("content").innerHTML = '<div class="empty-box"><div class="empty-title">No Tracks</div><div>This playlist is empty or returned 0 items.</div></div>';
      } else {
        renderTrackList(tracks, {});
      }
    });
  }

  // --- Local Shared Playlist ---
  function renderLocalPlaylist(plId) {
    var pl = findLocalPlaylist(plId);
    if (!pl) {
      selectSection("allTracks");
      return;
    }
    var tracks = pl.tracks || [];
    var btns = [
      makeButton("Options", "action-btn", function () { openPlaylistOptionsModal(pl); }),
      makeButton("Shuffle", "action-btn", function () { playTrackList(tracks, true); }),
      makeButton("Play", "action-btn primary", function () { playTrackList(tracks, false); })
    ];
    setHeader(pl.name, tracks.length + " track(s) · Saved playlist", btns);
    if (!tracks.length) {
      el("content").innerHTML = '<div class="empty-box"><div class="empty-title">Empty Playlist</div><div>Tap &hellip; on any track to add it here.</div></div>';
    } else {
      renderTrackList(tracks, { localPlaylistId: pl.id });
    }
  }

  // --- Server Queue & Outputs ---
  function renderServerQueue() {
    var btns = [
      makeButton("Save", "action-btn", function () {
        if (!state.remoteQueue.length) {
          showToast("Queue is empty", true);
          return;
        }
        var converted = [];
        for (var i = 0; i < state.remoteQueue.length; i++) {
          var q = state.remoteQueue[i];
          converted.push({
            id: q.track_id || q.id,
            title: q.title,
            artist: q.artist,
            album: q.album,
            length_ms: q.length_ms,
            uri: q.uri,
            artwork_url: q.artwork_url || ""
          });
        }
        openCreatePlaylistModal(converted);
      }),
      makeButton("Clear", "action-btn danger", function () {
        xhrJSON("PUT", "/api/queue/clear", null, function (err) {
          if (err) { showToast("Clear failed: " + err, true); return; }
          showToast("Server queue cleared");
          refreshRemoteState(renderServerQueue);
        });
      })
    ];
    setHeader(
      (state.config ? state.config.library_name : "Server") + " Queue & Outputs",
      state.remoteQueue.length + " item(s) queued",
      btns
    );

    var c = el("content");
    c.innerHTML = "";

    // Output toggles
    if (state.remoteOutputs.length) {
      var strip = document.createElement("div");
      strip.className = "outputs-strip";
      for (var i = 0; i < state.remoteOutputs.length; i++) {
        (function (out) {
          var chip = document.createElement("button");
          chip.type = "button";
          chip.className = "output-chip" + (out.selected ? " selected" : "");
          chip.textContent = out.name + " (" + out.type + " · " + out.volume + "%)";
          chip.onclick = function () {
            toggleOutput(out);
          };
          strip.appendChild(chip);
        })(state.remoteOutputs[i]);
      }
      c.appendChild(strip);
    }

    if (!state.remoteQueue.length) {
      var empty = document.createElement("div");
      empty.className = "empty-box";
      empty.innerHTML = '<div class="empty-title">Server Queue is Empty</div><div>Tap &hellip; on any track to queue or play on the server.</div>';
      c.appendChild(empty);
      return;
    }

    for (var j = 0; j < state.remoteQueue.length; j++) {
      (function (item, idx) {
        var isCurr = state.remotePlayer && state.remotePlayer.item_id === item.id;
        var row = document.createElement("div");
        row.className = "track-row" + (isCurr ? " playing" : "");
        row.innerHTML =
          '<div class="track-num">' + (isCurr ? "&#9654;" : (idx + 1)) + '</div>' +
          '<div class="track-title">' + esc(safeDecode(item.title)) + '</div>' +
          '<div class="track-sub">' + esc(item.artist) + ' &mdash; ' + esc(item.album) + '</div>' +
          '<div class="track-dur">' + formatMs(item.length_ms) + '</div>';
        row.onclick = function () {
          xhrJSON("PUT", "/api/player/play?item_id=" + encodeURIComponent(item.id), null, function () {
            setTarget("remote");
            refreshRemoteState(renderServerQueue);
          });
        };
        var del = document.createElement("button");
        del.type = "button";
        del.className = "track-more";
        del.innerHTML = "&times;";
        del.onclick = function (ev) {
          if (ev && ev.stopPropagation) ev.stopPropagation();
          xhrJSON("DELETE", "/api/queue/items/" + encodeURIComponent(item.id), null, function () {
            refreshRemoteState(renderServerQueue);
          });
        };
        row.appendChild(del);
        c.appendChild(row);
      })(state.remoteQueue[j], j);
    }
  }

  // --- Search ---
  function performSearch(query) {
    renderLoading('Searching "' + query + '"...');
    var url = "/api/search?query=" + encodeURIComponent(query) + "&type=track&limit=150";
    xhrJSON("GET", url, null, function (err, resp) {
      if (err || !resp) {
        renderError("Search failed.");
        return;
      }
      var tracks = (resp.tracks && resp.tracks.items) ? resp.tracks.items : [];
      var btns = tracks.length ? [
        makeButton("Save", "action-btn", function () { openCreatePlaylistModal(tracks); }),
        makeButton("Play", "action-btn primary", function () { playTrackList(tracks, false); })
      ] : [];
      setHeader('Search: "' + query + '"', tracks.length + " track(s) found", btns);
      if (!tracks.length) {
        el("content").innerHTML = '<div class="empty-box"><div class="empty-title">No Results</div><div>No matching tracks found.</div></div>';
      } else {
        renderTrackList(tracks, {});
      }
    });
  }

  // --- Shared Track List Renderer ---
  function ratingToStars(rating) {
    var r = parseInt(rating, 10) || 0;
    if (r <= 0) return 0;
    return Math.max(1, Math.min(5, Math.round(r / 20)));
  }

  function applyLocalRating(trackId, rating) {
    var lists = [state.allTracks, state.currentTracks, state.localQueue];
    for (var l = 0; l < lists.length; l++) {
      var arr = lists[l];
      if (!arr) continue;
      for (var i = 0; i < arr.length; i++) {
        if (arr[i] && arr[i].id === trackId) arr[i].rating = rating;
      }
    }
    for (var q = 0; q < state.remoteQueue.length; q++) {
      if (state.remoteQueue[q].track_id === trackId) {
        state.remoteQueue[q].rating = rating;
      }
    }
    saveUIState(true);
  }

  function setTrackRating(trackId, stars, cb) {
    var s = Math.max(0, Math.min(5, parseInt(stars, 10) || 0));
    var ratingVal = s * 20;
    xhrJSON("PUT", "/api/library/tracks/" + encodeURIComponent(trackId) + "?rating=" + ratingVal, null, function (err) {
      if (err) {
        showToast("Rating failed: " + err, true);
        if (cb) cb(err);
        return;
      }
      applyLocalRating(trackId, ratingVal);
      loadRatedCount();
      showToast(s === 0 ? "Rating cleared" : ("Rated " + s + " star" + (s === 1 ? "" : "s")));
      updatePlayerBar();
      highlightCurrentTrackRows();
      // Refresh visible star badges in track list
      var rowStars = document.querySelectorAll('.track-row[data-track-id="' + trackId + '"] .track-stars-badge');
      for (var i = 0; i < rowStars.length; i++) {
        rowStars[i].innerHTML = s > 0 ? ("&#9733; " + s) : "";
      }
      if (cb) cb(null, ratingVal);
    });
  }

  function renderStarControls(container, currentStars, onPick, includeClear) {
    container.innerHTML = "";
    for (var i = 1; i <= 5; i++) {
      (function (starNum) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "star-btn" + (starNum <= currentStars ? " filled" : "");
        b.innerHTML = starNum <= currentStars ? "&#9733;" : "&#9734;";
        b.title = starNum + " star" + (starNum === 1 ? "" : "s");
        b.onclick = function (ev) {
          if (ev && ev.stopPropagation) ev.stopPropagation();
          var nextStars = (includeClear && starNum === currentStars) ? 0 : starNum;
          onPick(nextStars);
        };
        container.appendChild(b);
      })(i);
    }
    if (includeClear && currentStars > 0) {
      var clr = document.createElement("button");
      clr.type = "button";
      clr.className = "star-clear";
      clr.textContent = "Clear";
      clr.onclick = function (ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        onPick(0);
      };
      container.appendChild(clr);
    }
  }

  function renderTrackList(tracks, opts) {
    var c = el("content");
    c.innerHTML = "";
    renderTrackListInto(c, tracks, opts);
  }

  function renderTrackListInto(container, tracks, opts) {
    state.currentTracks = tracks;
    var activeLocalId = (state.target === "local" && state.localQueue[state.localIndex])
      ? state.localQueue[state.localIndex].id
      : null;
    var currRemote = findCurrentRemoteItem();
    var activeRemoteId = (state.target === "remote" && currRemote) ? currRemote.track_id : null;

    for (var i = 0; i < tracks.length; i++) {
      (function (track, idx) {
        var isCurr = (activeLocalId === track.id) || (activeRemoteId === track.id);
        var row = document.createElement("div");
        row.className = "track-row" + (isCurr ? " playing" : "");
        row.setAttribute("data-track-id", track.id);

        var sub = (track.artist || "Unknown artist") + " — " + (track.album || "Unknown album");
        var stars = ratingToStars(track.rating);
        var starsHtml = '<span class="track-stars-badge">' + (stars > 0 ? ("&#9733; " + stars) : "") + '</span>';
        row.innerHTML =
          '<div class="track-num">' + (isCurr ? "&#9654;" : (idx + 1)) + '</div>' +
          '<div class="track-title">' + esc(trackTitle(track)) + starsHtml + '</div>' +
          '<div class="track-sub">' + esc(sub) + '</div>' +
          '<div class="track-dur">' + formatMs(track.length_ms) + '</div>';

        // Call audio.play() synchronously inside tap handler for iOS 9/10 Safari autoplay policy
        row.onclick = function () {
          if (state.target === "local") {
            playLocalTrack(track, tracks);
          } else {
            playOnServer(tracks, idx);
          }
        };

        var more = document.createElement("button");
        more.type = "button";
        more.className = "track-more";
        more.innerHTML = "&hellip;";
        more.onclick = function (ev) {
          if (ev && ev.stopPropagation) ev.stopPropagation();
          openTrackActionsModal(track, tracks, idx, opts && opts.localPlaylistId);
        };
        row.appendChild(more);
        container.appendChild(row);
      })(tracks[i], i);
    }

    if (opts && opts.onLoadMore) {
      var wrap = document.createElement("div");
      wrap.className = "load-more-wrap";
      wrap.appendChild(makeButton("Load More Tracks", "action-btn primary", opts.onLoadMore));
      container.appendChild(wrap);
    }
  }

  function highlightCurrentTrackRows() {
    var rows = document.querySelectorAll(".track-row[data-track-id]");
    var activeLocalId = (state.target === "local" && state.localQueue[state.localIndex])
      ? String(state.localQueue[state.localIndex].id)
      : null;
    var currRemote = findCurrentRemoteItem();
    var activeRemoteId = (state.target === "remote" && currRemote) ? String(currRemote.track_id) : null;

    for (var i = 0; i < rows.length; i++) {
      var tid = rows[i].getAttribute("data-track-id");
      var match = (activeLocalId && tid === activeLocalId) || (activeRemoteId && tid === activeRemoteId);
      rows[i].className = "track-row" + (match ? " playing" : "");
      var num = rows[i].querySelector(".track-num");
      if (num) num.innerHTML = match ? "&#9654;" : (i + 1);
    }
  }

  // --- Playback ---
  function setTarget(target) {
    state.target = target;
    el("target-local").className = "seg-btn" + (target === "local" ? " active" : "");
    el("target-remote").className = "seg-btn" + (target === "remote" ? " active" : "");
    if (target === "remote") {
      startRemotePolling();
      refreshRemoteState();
    } else {
      stopRemotePolling();
    }
    updatePlayerBar();
    highlightCurrentTrackRows();
    saveUIState(true);
  }

  function playTrackList(tracks, shuffle) {
    if (!tracks || !tracks.length) return;
    var list = tracks.slice(0);
    if (shuffle) {
      for (var i = list.length - 1; i > 0; i--) {
        var j = Math.floor(Math.random() * (i + 1));
        var tmp = list[i];
        list[i] = list[j];
        list[j] = tmp;
      }
    }
    if (state.target === "local") {
      state.localShuffle = !!shuffle;
      playLocalTrack(list[0], list);
    } else {
      playOnServer(list, 0);
    }
  }

  function playLocalTrack(track, contextList) {
    state.target = "local";
    el("target-local").className = "seg-btn active";
    el("target-remote").className = "seg-btn";
    stopRemotePolling();

    state.localQueue = contextList && contextList.length ? contextList.slice(0) : [track];
    var idx = -1;
    for (var i = 0; i < state.localQueue.length; i++) {
      if (state.localQueue[i].id === track.id) { idx = i; break; }
    }
    if (idx === -1) {
      state.localQueue.unshift(track);
      idx = 0;
    }
    loadLocalIndex(idx);
  }

  function clientLog(msg) {
    try {
      var x = new XMLHttpRequest();
      x.open("GET", "/client-log?m=" + encodeURIComponent(msg), true);
      x.send();
    } catch (e) {}
  }

  function loadLocalIndex(idx) {
    if (idx < 0 || idx >= state.localQueue.length) return;
    pendingRestoreTime = 0;
    state.localIndex = idx;
    var track = state.localQueue[idx];
    var url = trackStreamUrl(track);
    audio.pause();
    audio.setAttribute("src", url);
    try { audio.load(); } catch (e) {}
    saveUIState(true);
    clientLog("play start id=" + track.id + " url=" + url);
    try {
      var p = audio.play();
      if (p && typeof p.catch === "function") {
        p.catch(function (err) {
          clientLog("play rejected: " + (err && err.message ? err.message : err));
        });
      }
    } catch (e) {
      clientLog("play throw: " + e);
    }
    updatePlayerBar();
    highlightCurrentTrackRows();
  }

  function advanceLocal(manual) {
    if (!state.localQueue.length || state.localIndex < 0) return;
    if (!manual && state.localRepeat === "single") {
      audio.currentTime = 0;
      audio.play();
      return;
    }
    if (state.localShuffle && state.localQueue.length > 1) {
      var next = state.localIndex;
      while (next === state.localIndex) {
        next = Math.floor(Math.random() * state.localQueue.length);
      }
      loadLocalIndex(next);
      return;
    }
    var n = state.localIndex + 1;
    if (n < state.localQueue.length) {
      loadLocalIndex(n);
    } else if (state.localRepeat === "all") {
      loadLocalIndex(0);
    } else {
      updatePlayerBar();
    }
  }

  function playOnServer(tracks, startIdx) {
    var slice = tracks.slice(startIdx || 0, (startIdx || 0) + 150);
    var uris = [];
    for (var i = 0; i < slice.length; i++) uris.push(trackUri(slice[i]));
    var url = "/api/queue/items/add?uris=" + encodeURIComponent(uris.join(",")) + "&clear=true&playback=start";
    xhrJSON("POST", url, null, function (err) {
      if (err) { showToast("Server play failed: " + err, true); return; }
      setTarget("remote");
      showToast("Playing on " + (state.config ? state.config.library_name : "server"));
      refreshRemoteState();
    });
  }

  function addToServerQueue(tracks) {
    var uris = [];
    for (var i = 0; i < tracks.length; i++) uris.push(trackUri(tracks[i]));
    var url = "/api/queue/items/add?uris=" + encodeURIComponent(uris.join(",")) + "&clear=false";
    xhrJSON("POST", url, null, function (err) {
      if (err) { showToast("Queue failed: " + err, true); return; }
      showToast("Added " + tracks.length + " track(s) to server queue");
      refreshRemoteState();
    });
  }

  function togglePlayPause() {
    if (state.target === "local") {
      if (!audio.src) {
        if (state.currentTracks.length) playLocalTrack(state.currentTracks[0], state.currentTracks);
        return;
      }
      if (audio.paused) {
        try {
          var p = audio.play();
          if (p && typeof p.catch === "function") p.catch(function () {});
        } catch (e) {}
      } else {
        audio.pause();
      }
      updatePlayerBar();
    } else {
      xhrJSON("PUT", "/api/player/toggle", null, function () {
        refreshRemoteState();
      });
    }
  }

  function nextTrack() {
    if (state.target === "local") {
      advanceLocal(true);
    } else {
      xhrJSON("PUT", "/api/player/next", null, function () { refreshRemoteState(); });
    }
  }

  function prevTrack() {
    if (state.target === "local") {
      if (audio.currentTime > 3) {
        audio.currentTime = 0;
        return;
      }
      if (!state.localQueue.length) return;
      var prev = state.localIndex > 0 ? state.localIndex - 1 : (state.localRepeat === "all" ? state.localQueue.length - 1 : 0);
      loadLocalIndex(prev);
    } else {
      xhrJSON("PUT", "/api/player/previous", null, function () { refreshRemoteState(); });
    }
  }

  function cycleRepeat(mode) {
    if (mode === "off") return "all";
    if (mode === "all") return "single";
    return "off";
  }

  function toggleShuffle() {
    if (state.target === "local") {
      state.localShuffle = !state.localShuffle;
      saveUIState(true);
      updatePlayerBar();
    } else {
      var next = !(state.remotePlayer && state.remotePlayer.shuffle);
      xhrJSON("PUT", "/api/player/shuffle?state=" + (next ? "true" : "false"), null, function () {
        refreshRemoteState();
      });
    }
  }

  function toggleRepeat() {
    if (state.target === "local") {
      state.localRepeat = cycleRepeat(state.localRepeat);
      saveUIState(true);
      updatePlayerBar();
    } else {
      var curr = (state.remotePlayer && state.remotePlayer.repeat) || "off";
      var next = cycleRepeat(curr);
      xhrJSON("PUT", "/api/player/repeat?state=" + encodeURIComponent(next), null, function () {
        refreshRemoteState();
      });
    }
  }

  function toggleOutput(out) {
    var ids = [];
    for (var i = 0; i < state.remoteOutputs.length; i++) {
      var o = state.remoteOutputs[i];
      if (o.id === out.id) {
        if (!o.selected) ids.push(o.id);
      } else if (o.selected) {
        ids.push(o.id);
      }
    }
    xhrJSON("PUT", "/api/outputs/set", { outputs: ids }, function (err) {
      if (err) { showToast("Output switch failed: " + err, true); return; }
      refreshRemoteState(function () {
        if (state.section === "serverQueue") renderServerQueue();
      });
    });
  }

  function startRemotePolling() {
    stopRemotePolling();
    state.pollTimer = setInterval(function () {
      if (state.target === "remote") refreshRemoteState();
    }, 2000);
  }

  function stopRemotePolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function refreshRemoteState(cb) {
    var done = 0;
    function finish() {
      done++;
      if (done === 3) {
        el("badge-queue").textContent = state.remoteQueue.length;
        updatePlayerBar();
        if (cb) cb();
      }
    }
    xhrJSON("GET", "/api/player", null, function (e, p) { if (!e && p) state.remotePlayer = p; finish(); });
    xhrJSON("GET", "/api/queue", null, function (e, q) { if (!e && q) state.remoteQueue = q.items || []; finish(); });
    xhrJSON("GET", "/api/outputs", null, function (e, o) { if (!e && o) state.remoteOutputs = o.outputs || []; finish(); });
  }

  function trackDownloadUrl(t) {
    var base = trackStreamUrl(t);
    var sep = base.indexOf("?") === -1 ? "?" : "&";
    return base + sep + "download=1&id=" + encodeURIComponent(t.id) + "&name=" + encodeURIComponent(trackTitle(t));
  }

  function downloadCurrentTrack() {
    var url = "";
    var title = "";
    if (state.target === "local") {
      var lt = state.localQueue[state.localIndex];
      if (!lt) return;
      url = trackDownloadUrl(lt);
      title = trackTitle(lt);
    } else {
      var ri = findCurrentRemoteItem();
      if (!ri || !ri.track_id) return;
      title = safeDecode(ri.title || ("Track " + ri.track_id));
      url = "/stream/" + ri.track_id + ".mp3?download=1&id=" + encodeURIComponent(ri.track_id) + "&name=" + encodeURIComponent(title);
    }
    showToast("Preparing download: " + title);
    window.location.href = url;
  }

  function updatePlayerBar() {
    var isLocal = state.target === "local";
    var title = isLocal ? "Nothing Playing" : "Server Idle";
    var subtitle = isLocal ? "Choose a track to play here" : ("Controlling " + (state.config ? state.config.library_name : "server"));
    var art = "";
    var isPlaying = false;
    var elapsedMs = 0;
    var totalMs = 0;
    var shuf = false;
    var rep = "off";

    if (isLocal) {
      var lt = state.localQueue[state.localIndex];
      if (lt) {
        title = trackTitle(lt);
        subtitle = (lt.artist || "") + " — " + (lt.album || "");
        art = resolveArtwork(lt.artwork_url);
        totalMs = (audio.duration && isFinite(audio.duration) && audio.duration > 0)
          ? Math.floor(audio.duration * 1000)
          : (lt.length_ms || 0);
        var shownSec = pendingRestoreTime > 0 ? pendingRestoreTime : (audio.currentTime || 0);
        elapsedMs = Math.floor(shownSec * 1000);
      }
      isPlaying = !audio.paused && !!audio.src;
      shuf = state.localShuffle;
      rep = state.localRepeat;
      el("vol-slider").value = Math.round(state.localVolume * 100);
    } else {
      var ri = findCurrentRemoteItem();
      if (ri) {
        title = safeDecode(ri.title);
        subtitle = (ri.artist || "") + " — " + (ri.album || "");
        art = resolveArtwork(ri.artwork_url);
      }
      if (state.remotePlayer) {
        isPlaying = state.remotePlayer.state === "play";
        elapsedMs = state.remotePlayer.item_progress_ms || 0;
        totalMs = state.remotePlayer.item_length_ms || 0;
        shuf = !!state.remotePlayer.shuffle;
        rep = state.remotePlayer.repeat || "off";
        el("vol-slider").value = state.remotePlayer.volume || 0;
      }
    }

    el("now-title").textContent = title;
    el("now-subtitle").textContent = subtitle;
    el("btn-play").innerHTML = isPlaying ? "&#10074;&#10074;" : "&#9654;";
    el("btn-shuffle").className = "ctrl-btn" + (shuf ? " on" : "");
    el("btn-repeat").className = "ctrl-btn" + (rep !== "off" ? " on" : "");
    el("btn-repeat").textContent = rep === "single" ? "Rep1" : "Rep";

    var canDownload = isLocal ? !!state.localQueue[state.localIndex] : !!(findCurrentRemoteItem() && findCurrentRemoteItem().track_id);
    el("btn-download").disabled = !canDownload;

    var starsEl = el("now-stars");
    var activeTrackId = null;
    var activeRating = 0;
    if (isLocal && state.localQueue[state.localIndex]) {
      activeTrackId = state.localQueue[state.localIndex].id;
      activeRating = state.localQueue[state.localIndex].rating || 0;
    } else if (!isLocal) {
      var rCurr = findCurrentRemoteItem();
      if (rCurr && rCurr.track_id) {
        activeTrackId = rCurr.track_id;
        activeRating = rCurr.rating || 0;
      }
    }
    if (activeTrackId) {
      starsEl.className = "star-bar";
      renderStarControls(starsEl, ratingToStars(activeRating), function (nextStars) {
        // Tapping the currently active star toggles it off
        var curr = ratingToStars(activeRating);
        setTrackRating(activeTrackId, nextStars === curr ? 0 : nextStars);
      }, false);
    } else {
      starsEl.className = "star-bar hidden";
      starsEl.innerHTML = "";
    }

    if (art) {
      el("now-art").src = art;
      el("now-art").className = "";
      el("now-art-placeholder").className = "hidden";
    } else {
      el("now-art").className = "hidden";
      el("now-art-placeholder").className = "";
    }

    if (!state.seeking) {
      el("time-elapsed").textContent = formatMs(elapsedMs);
      el("time-total").textContent = formatMs(totalMs);
      var pct = totalMs > 0 ? Math.min(100, Math.round((elapsedMs / totalMs) * 100)) : 0;
      el("seek-slider").value = pct;
    }
  }

  // --- Playlists CRUD ---
  function createLocalPlaylist(name, tracks) {
    var payload = { name: trim(name) || "New Playlist", tracks: tracks || [] };
    xhrJSON("POST", "/web-playlists", payload, function (err, pl) {
      if (err || !pl) { showToast("Create failed: " + err, true); return; }
      state.localPlaylists.push(pl);
      renderSidebarPlaylists();
      showToast('Created "' + pl.name + '"');
    });
  }

  function addTrackToLocalPlaylist(plId, track) {
    var pl = findLocalPlaylist(plId);
    if (!pl) return;
    var tracks = (pl.tracks || []).slice(0);
    for (var i = 0; i < tracks.length; i++) {
      if (tracks[i].id === track.id) {
        showToast('Already in "' + pl.name + '"');
        return;
      }
    }
    tracks.push(track);
    xhrJSON("PUT", "/web-playlists/" + encodeURIComponent(pl.id), { tracks: tracks }, function (err, updated) {
      if (err || !updated) { showToast("Save failed: " + err, true); return; }
      pl.tracks = updated.tracks;
      renderSidebarPlaylists();
      if (state.section === "localPlaylist" && state.activePlaylistId === pl.id) {
        renderLocalPlaylist(pl.id);
      }
      showToast('Added to "' + pl.name + '"');
    });
  }

  function removeTrackFromLocalPlaylist(plId, trackId) {
    var pl = findLocalPlaylist(plId);
    if (!pl) return;
    var next = [];
    for (var i = 0; i < pl.tracks.length; i++) {
      if (pl.tracks[i].id !== trackId) next.push(pl.tracks[i]);
    }
    xhrJSON("PUT", "/web-playlists/" + encodeURIComponent(pl.id), { tracks: next }, function (err, updated) {
      if (err || !updated) { showToast("Remove failed: " + err, true); return; }
      pl.tracks = updated.tracks;
      renderSidebarPlaylists();
      renderLocalPlaylist(pl.id);
    });
  }

  function saveTracksToOwnTone(name, tracks) {
    if (!tracks || !tracks.length) {
      showToast("Add at least one track first", true);
      return;
    }
    var uris = [];
    for (var i = 0; i < tracks.length; i++) uris.push(trackUri(tracks[i]));
    var addUrl = "/api/queue/items/add?uris=" + encodeURIComponent(uris.join(",")) + "&clear=true";
    xhrJSON("POST", addUrl, null, function (err) {
      if (err) { showToast("Queue failed: " + err, true); return; }
      xhrJSON("POST", "/api/queue/save?name=" + encodeURIComponent(name), null, function (err2) {
        if (err2) { showToast("Save to OwnTone failed: " + err2, true); return; }
        loadRemotePlaylists();
        showToast('Saved "' + name + '" to OwnTone');
      });
    });
  }

  // --- Modals ---
  function openTrackActionsModal(track, contextList, idx, localPlaylistId) {
    openModal(trackTitle(track), function (body) {
      var starLbl = document.createElement("div");
      starLbl.className = "modal-label";
      starLbl.textContent = "Rating (saved to OwnTone):";
      body.appendChild(starLbl);

      var starWrap = document.createElement("div");
      starWrap.className = "modal-stars";
      var paintStars = function (rVal) {
        renderStarControls(starWrap, ratingToStars(rVal), function (picked) {
          setTrackRating(track.id, picked, function (err, updatedVal) {
            if (!err) paintStars(updatedVal);
          });
        }, true);
      };
      paintStars(track.rating || 0);
      body.appendChild(starWrap);

      body.appendChild(makeButton("Play on This Device", "modal-action primary", function () {
        closeModal();
        playLocalTrack(track, contextList);
      }));
      body.appendChild(makeButton("Play on Server", "modal-action", function () {
        closeModal();
        playOnServer(contextList, idx);
      }));
      body.appendChild(makeButton("Play Next (This Device)", "modal-action", function () {
        closeModal();
        if (state.localIndex >= 0) {
          state.localQueue.splice(state.localIndex + 1, 0, track);
        } else {
          playLocalTrack(track, [track]);
        }
        showToast("Playing next: " + trackTitle(track));
      }));
      body.appendChild(makeButton("Add to Server Queue", "modal-action", function () {
        closeModal();
        addToServerQueue([track]);
      }));

      var lbl = document.createElement("div");
      lbl.className = "modal-label";
      lbl.textContent = "Add to Saved Playlist:";
      body.appendChild(lbl);

      for (var i = 0; i < state.localPlaylists.length; i++) {
        (function (pl) {
          body.appendChild(makeButton("+ " + pl.name, "modal-action", function () {
            closeModal();
            addTrackToLocalPlaylist(pl.id, track);
          }));
        })(state.localPlaylists[i]);
      }

      body.appendChild(makeButton("+ New Playlist with This Track", "modal-action", function () {
        openCreatePlaylistModal([track]);
      }));

      if (localPlaylistId) {
        body.appendChild(makeButton("Remove from Playlist", "modal-action danger", function () {
          closeModal();
          removeTrackFromLocalPlaylist(localPlaylistId, track.id);
        }));
      }
    });
  }

  function openCreatePlaylistModal(tracks) {
    openModal("New Playlist", function (body) {
      var input = document.createElement("input");
      input.type = "text";
      input.className = "modal-input";
      input.placeholder = "Playlist name";
      body.appendChild(input);

      var info = document.createElement("div");
      info.className = "modal-label";
      info.textContent = (tracks && tracks.length)
        ? ("Will include " + tracks.length + " track(s).")
        : "Creates an empty saved playlist.";
      body.appendChild(info);

      body.appendChild(makeButton("Save Shared Playlist", "modal-action primary", function () {
        var nm = trim(input.value);
        if (!nm) return;
        closeModal();
        createLocalPlaylist(nm, tracks || []);
      }));

      if (tracks && tracks.length && canModifyRemote()) {
        body.appendChild(makeButton("Save Directly to OwnTone (.m3u)", "modal-action", function () {
          var nm = trim(input.value);
          if (!nm) return;
          closeModal();
          saveTracksToOwnTone(nm, tracks);
        }));
      }
    });
  }

  function openPlaylistOptionsModal(pl) {
    openModal(pl.name, function (body) {
      var input = document.createElement("input");
      input.type = "text";
      input.className = "modal-input";
      input.value = pl.name;
      body.appendChild(input);

      body.appendChild(makeButton("Rename Playlist", "modal-action primary", function () {
        var nm = trim(input.value);
        if (!nm) return;
        xhrJSON("PUT", "/web-playlists/" + encodeURIComponent(pl.id), { name: nm }, function (err) {
          if (err) { showToast("Rename failed", true); return; }
          pl.name = nm;
          closeModal();
          renderSidebarPlaylists();
          renderLocalPlaylist(pl.id);
        });
      }));

      if (canModifyRemote() && pl.tracks && pl.tracks.length) {
        body.appendChild(makeButton("Save to OwnTone Server", "modal-action", function () {
          closeModal();
          saveTracksToOwnTone(pl.name, pl.tracks);
        }));
      }

      body.appendChild(makeButton("Download M3U (Server Paths)", "modal-action", function () {
        window.location.href = "/web-playlists/" + encodeURIComponent(pl.id) + "/m3u?mode=paths";
      }));

      body.appendChild(makeButton("Download M3U (Stream URLs)", "modal-action", function () {
        window.location.href = "/web-playlists/" + encodeURIComponent(pl.id) + "/m3u?mode=urls";
      }));

      body.appendChild(makeButton("Delete Playlist", "modal-action danger", function () {
        xhrJSON("DELETE", "/web-playlists/" + encodeURIComponent(pl.id), null, function (err) {
          if (err) { showToast("Delete failed", true); return; }
          closeModal();
          loadLocalPlaylists();
          selectSection("allTracks");
          showToast('Deleted "' + pl.name + '"');
        });
      }));
    });
  }

  function openOutputsModal() {
    openModal("Playback & Outputs", function (body) {
      body.appendChild(makeButton(
        (state.target === "local" ? "● " : "") + "Play on This Device",
        "modal-action" + (state.target === "local" ? " primary" : ""),
        function () { closeModal(); setTarget("local"); }
      ));
      body.appendChild(makeButton(
        (state.target === "remote" ? "● " : "") + "Control " + (state.config ? state.config.library_name : "Server"),
        "modal-action" + (state.target === "remote" ? " primary" : ""),
        function () { closeModal(); setTarget("remote"); }
      ));

      var lbl = document.createElement("div");
      lbl.className = "modal-label";
      lbl.textContent = "Server Audio Outputs:";
      body.appendChild(lbl);

      for (var i = 0; i < state.remoteOutputs.length; i++) {
        (function (out) {
          body.appendChild(makeButton(
            (out.selected ? "✓ " : "") + out.name + " (" + out.type + " · " + out.volume + "%)",
            "modal-action" + (out.selected ? " primary" : ""),
            function () {
              toggleOutput(out);
              closeModal();
            }
          ));
        })(state.remoteOutputs[i]);
      }
    });
  }

  // --- Wire Events ---
  function bindEvents() {
    el("menu-btn").onclick = function () {
      var isOpen = el("sidebar").className === "open";
      toggleSidebar(!isOpen);
    };
    el("sidebar-backdrop").onclick = function () { toggleSidebar(false); };
    el("modal-close").onclick = closeModal;
    el("modal-overlay").onclick = function (ev) {
      if (ev.target === el("modal-overlay")) closeModal();
    };

    el("target-local").onclick = function () { setTarget("local"); };
    el("target-remote").onclick = function () { setTarget("remote"); };
    el("refresh-btn").onclick = function () {
      showToast("Refreshing...");
      loadStats();
      loadRatedCount();
      loadRemotePlaylists();
      loadLocalPlaylists();
      refreshRemoteState();
      state.allTracks = [];
      state.artists = [];
      state.albums = [];
      selectSection(state.section);
    };

    el("new-playlist-btn").onclick = function () { openCreatePlaylistModal([]); };

    var navItems = document.querySelectorAll("#sidebar .nav-item[data-nav]");
    for (var i = 0; i < navItems.length; i++) {
      (function (node) {
        node.onclick = function () {
          state.searchQuery = "";
          el("search-input").value = "";
          el("search-clear").className = "icon-btn small-btn hidden";
          selectSection(node.getAttribute("data-nav"));
          toggleSidebar(false);
        };
      })(navItems[i]);
    }

    el("search-input").oninput = function () {
      var val = el("search-input").value;
      state.searchQuery = val;
      el("search-clear").className = trim(val) ? "icon-btn small-btn" : "icon-btn small-btn hidden";
      if (state.searchTimer) clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(function () {
        var q = trim(state.searchQuery);
        if (q) {
          performSearch(q);
        } else {
          selectSection(state.section);
        }
      }, 320);
    };

    el("search-clear").onclick = function () {
      state.searchQuery = "";
      el("search-input").value = "";
      el("search-clear").className = "icon-btn small-btn hidden";
      selectSection(state.section);
    };

    el("btn-play").onclick = togglePlayPause;
    el("btn-next").onclick = nextTrack;
    el("btn-prev").onclick = prevTrack;
    el("btn-shuffle").onclick = toggleShuffle;
    el("btn-repeat").onclick = toggleRepeat;
    el("btn-download").onclick = downloadCurrentTrack;
    el("btn-outputs").onclick = function () {
      refreshRemoteState(openOutputsModal);
    };

    var seekSlider = el("seek-slider");
    seekSlider.onmousedown = function () { state.seeking = true; };
    seekSlider.ontouchstart = function () { state.seeking = true; };
    seekSlider.onchange = function () {
      var pct = parseFloat(seekSlider.value) || 0;
      if (state.target === "local") {
        var dur = (audio.duration && isFinite(audio.duration)) ? audio.duration : 0;
        if (dur > 0) {
          pendingRestoreTime = 0;
          audio.currentTime = (pct / 100) * dur;
          saveUIState(true);
        }
      } else if (state.remotePlayer && state.remotePlayer.item_length_ms > 0) {
        var posMs = Math.round((pct / 100) * state.remotePlayer.item_length_ms);
        xhrJSON("PUT", "/api/player/seek?position_ms=" + posMs, null, function () {
          refreshRemoteState();
        });
      }
      state.seeking = false;
    };

    el("vol-slider").onchange = function () {
      var val = Math.max(0, Math.min(100, parseInt(el("vol-slider").value, 10) || 0));
      if (state.target === "local") {
        state.localVolume = val / 100;
        audio.volume = state.localVolume;
        try { window.localStorage.setItem("daap_vol", String(state.localVolume)); } catch (e) {}
      } else {
        xhrJSON("PUT", "/api/player/volume?volume=" + val, null, function () {
          refreshRemoteState();
        });
      }
    };

    // HTML5 Audio events
    audio.addEventListener("timeupdate", function () {
      if (state.target === "local" && !state.seeking) {
        updatePlayerBar();
        saveUIState(false);
      }
    });
    audio.addEventListener("play", function () {
      if (state.target === "local") updatePlayerBar();
    });
    audio.addEventListener("pause", function () {
      saveUIState(true);
      if (state.target === "local") updatePlayerBar();
    });
    audio.addEventListener("ended", function () {
      if (state.target === "local") advanceLocal(false);
    });
    audio.addEventListener("loadedmetadata", function () {
      clientLog("loadedmetadata dur=" + audio.duration + " ready=" + audio.readyState);
      if (pendingRestoreTime > 0 && audio.duration && isFinite(audio.duration) && audio.duration > 1) {
        var seekTo = Math.min(pendingRestoreTime, Math.max(0, audio.duration - 1));
        pendingRestoreTime = 0;
        try { audio.currentTime = seekTo; } catch (e) {}
      }
      if (state.target === "local") updatePlayerBar();
    });
    window.addEventListener("pagehide", function () { saveUIState(true); });
    window.addEventListener("beforeunload", function () { saveUIState(true); });
    audio.addEventListener("playing", function () {
      clientLog("playing src=" + audio.currentSrc);
      if (state.target === "local") updatePlayerBar();
    });
    audio.addEventListener("error", function () {
      var code = audio.error ? audio.error.code : 0;
      var msg = audio.error && audio.error.message ? audio.error.message : "";
      clientLog("error code=" + code + " net=" + audio.networkState + " ready=" + audio.readyState + " msg=" + msg + " src=" + audio.currentSrc);
      if (state.target === "local") {
        var reason = "unknown";
        if (code === 1) reason = "aborted";
        else if (code === 2) reason = "network error";
        else if (code === 3) reason = "decode error";
        else if (code === 4) reason = "format/source unsupported";
        var lt = state.localQueue[state.localIndex];
        showToast("Audio error (" + reason + ", c=" + code + ")" + (lt ? " #" + lt.id : ""), true);
        updatePlayerBar();
      }
    });
  }

  bindEvents();
  bootstrap();
})();
