import Foundation

enum OwnToneError: LocalizedError {
    case invalidServerURL
    case httpError(Int, String)
    case modifyingPlaylistsDisabled
    case decodingError(String)

    var errorDescription: String? {
        switch self {
        case .invalidServerURL:
            return "Invalid server host or port."
        case .httpError(let code, let body):
            let trimmed = body.trimmingCharacters(in: .whitespacesAndNewlines)
            if trimmed.isEmpty {
                return "Server returned HTTP \(code)."
            }
            return "Server returned HTTP \(code): \(trimmed.prefix(180))"
        case .modifyingPlaylistsDisabled:
            return "This OwnTone server has allow_modifying_stored_playlists = false in owntone.conf. Save as a local playlist or export M3U instead."
        case .decodingError(let msg):
            return "Failed to parse server response: \(msg)"
        }
    }
}

actor OwnToneClient {
    private var config: ServerConfig
    private let session: URLSession
    private let decoder = JSONDecoder()

    init(config: ServerConfig) {
        self.config = config
        let urlConfig = URLSessionConfiguration.default
        urlConfig.timeoutIntervalForRequest = 12
        urlConfig.timeoutIntervalForResource = 30
        urlConfig.urlCache = URLCache(
            memoryCapacity: 2 * 1024 * 1024,
            diskCapacity: 8 * 1024 * 1024
        )
        urlConfig.httpMaximumConnectionsPerHost = 4
        self.session = URLSession(configuration: urlConfig)
    }

    func updateConfig(_ newConfig: ServerConfig) {
        self.config = newConfig
    }

    private func makeURL(path: String, queryItems: [URLQueryItem] = []) throws -> URL {
        guard let base = config.baseURL,
              var components = URLComponents(url: base.appendingPathComponent(path), resolvingAgainstBaseURL: false) else {
            throw OwnToneError.invalidServerURL
        }
        if !queryItems.isEmpty {
            components.queryItems = queryItems
        }
        guard let url = components.url else {
            throw OwnToneError.invalidServerURL
        }
        return url
    }

    private func requestData(
        method: String = "GET",
        path: String,
        queryItems: [URLQueryItem] = [],
        jsonBody: Data? = nil
    ) async throws -> Data {
        let url = try makeURL(path: path, queryItems: queryItems)
        var req = URLRequest(url: url)
        req.httpMethod = method
        if !config.password.isEmpty {
            let token = Data("admin:\(config.password)".utf8).base64EncodedString()
            req.setValue("Basic \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body = jsonBody {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await session.data(for: req)
        guard let http = response as? HTTPURLResponse else {
            throw OwnToneError.httpError(-1, "No HTTP response")
        }
        if (200...299).contains(http.statusCode) {
            return data
        }
        let text = String(data: data, encoding: .utf8) ?? ""
        throw OwnToneError.httpError(http.statusCode, text)
    }

    private func getJSON<T: Decodable>(_ type: T.Type, path: String, queryItems: [URLQueryItem] = []) async throws -> T {
        let data = try await requestData(method: "GET", path: path, queryItems: queryItems)
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw OwnToneError.decodingError(error.localizedDescription)
        }
    }

    // MARK: - Server Info & Stats

    func fetchConfig() async throws -> OwnToneConfig {
        try await getJSON(OwnToneConfig.self, path: "api/config")
    }

    func fetchLibraryStats() async throws -> LibraryStats {
        try await getJSON(LibraryStats.self, path: "api/library")
    }

    func rescanLibrary() async throws {
        _ = try await requestData(method: "PUT", path: "api/update")
    }

    // MARK: - Library Browsing

    func fetchPlaylists() async throws -> [RemotePlaylist] {
        let page = try await getJSON(PagedItems<RemotePlaylist>.self, path: "api/library/playlists")
        return page.items
    }

    func fetchPlaylistTracks(id: Int) async throws -> [Track] {
        var results: [Track] = []
        var offset = 0
        let limit = 200
        while true {
            let page = try await getJSON(
                PagedItems<Track>.self,
                path: "api/library/playlists/\(id)/tracks",
                queryItems: [
                    URLQueryItem(name: "limit", value: "\(limit)"),
                    URLQueryItem(name: "offset", value: "\(offset)")
                ]
            )
            results.append(contentsOf: page.items)
            let total = page.total ?? results.count
            if page.items.isEmpty || results.count >= total { break }
            offset += page.items.count
        }
        return results
    }

    func fetchArtists() async throws -> [Artist] {
        var results: [Artist] = []
        var offset = 0
        let limit = 250
        while true {
            let page = try await getJSON(
                PagedItems<Artist>.self,
                path: "api/library/artists",
                queryItems: [
                    URLQueryItem(name: "limit", value: "\(limit)"),
                    URLQueryItem(name: "offset", value: "\(offset)")
                ]
            )
            results.append(contentsOf: page.items)
            let total = page.total ?? results.count
            if page.items.isEmpty || results.count >= total { break }
            offset += page.items.count
        }
        return results
    }

    func fetchArtistAlbums(artistId: String) async throws -> [Album] {
        let page = try await getJSON(
            PagedItems<Album>.self,
            path: "api/library/artists/\(artistId)/albums"
        )
        return page.items
    }

    func fetchArtistTracks(artistName: String) async throws -> [Track] {
        let escaped = artistName.replacingOccurrences(of: "\"", with: "\\\"")
        let expr = "album_artist is \"\(escaped)\" or artist is \"\(escaped)\""
        let resp = try await getJSON(
            SearchResponse.self,
            path: "api/search",
            queryItems: [
                URLQueryItem(name: "type", value: "track"),
                URLQueryItem(name: "expression", value: expr),
                URLQueryItem(name: "limit", value: "500")
            ]
        )
        return resp.tracks?.items ?? []
    }

    func fetchAlbums() async throws -> [Album] {
        var results: [Album] = []
        var offset = 0
        let limit = 250
        while true {
            let page = try await getJSON(
                PagedItems<Album>.self,
                path: "api/library/albums",
                queryItems: [
                    URLQueryItem(name: "limit", value: "\(limit)"),
                    URLQueryItem(name: "offset", value: "\(offset)")
                ]
            )
            results.append(contentsOf: page.items)
            let total = page.total ?? results.count
            if page.items.isEmpty || results.count >= total { break }
            offset += page.items.count
        }
        return results
    }

    func fetchAlbumTracks(albumId: String) async throws -> [Track] {
        let page = try await getJSON(
            PagedItems<Track>.self,
            path: "api/library/albums/\(albumId)/tracks"
        )
        return page.items
    }

    func fetchMusicTracks(limit: Int = 500, offset: Int = 0) async throws -> (items: [Track], total: Int) {
        let resp = try await getJSON(
            SearchResponse.self,
            path: "api/search",
            queryItems: [
                URLQueryItem(name: "type", value: "track"),
                URLQueryItem(name: "expression", value: "media_kind is music"),
                URLQueryItem(name: "limit", value: "\(limit)"),
                URLQueryItem(name: "offset", value: "\(offset)")
            ]
        )
        let items = resp.tracks?.items ?? []
        let total = resp.tracks?.total ?? items.count
        return (items, total)
    }

    func search(query: String, limit: Int = 150) async throws -> SearchResponse {
        try await getJSON(
            SearchResponse.self,
            path: "api/search",
            queryItems: [
                URLQueryItem(name: "query", value: query),
                URLQueryItem(name: "type", value: "track,album,artist"),
                URLQueryItem(name: "limit", value: "\(limit)")
            ]
        )
    }

    // MARK: - Remote Player & Queue Control

    func fetchPlayerState() async throws -> PlayerState {
        try await getJSON(PlayerState.self, path: "api/player")
    }

    func fetchQueue() async throws -> QueueResponse {
        try await getJSON(QueueResponse.self, path: "api/queue")
    }

    func fetchOutputs() async throws -> [AudioOutput] {
        let resp = try await getJSON(OutputsResponse.self, path: "api/outputs")
        return resp.outputs
    }

    func remotePlay() async throws {
        _ = try await requestData(method: "PUT", path: "api/player/play")
    }

    func remotePause() async throws {
        _ = try await requestData(method: "PUT", path: "api/player/pause")
    }

    func remoteToggle() async throws {
        _ = try await requestData(method: "PUT", path: "api/player/toggle")
    }

    func remoteStop() async throws {
        _ = try await requestData(method: "PUT", path: "api/player/stop")
    }

    func remoteNext() async throws {
        _ = try await requestData(method: "PUT", path: "api/player/next")
    }

    func remotePrevious() async throws {
        _ = try await requestData(method: "PUT", path: "api/player/previous")
    }

    func remoteSeek(positionMs: Int) async throws {
        _ = try await requestData(
            method: "PUT",
            path: "api/player/seek",
            queryItems: [URLQueryItem(name: "position_ms", value: "\(max(0, positionMs))")]
        )
    }

    func remoteSetVolume(_ volume: Int) async throws {
        let clamped = max(0, min(100, volume))
        _ = try await requestData(
            method: "PUT",
            path: "api/player/volume",
            queryItems: [URLQueryItem(name: "volume", value: "\(clamped)")]
        )
    }

    func remoteSetShuffle(_ enabled: Bool) async throws {
        _ = try await requestData(
            method: "PUT",
            path: "api/player/shuffle",
            queryItems: [URLQueryItem(name: "state", value: enabled ? "true" : "false")]
        )
    }

    func remoteSetRepeat(_ mode: RepeatMode) async throws {
        _ = try await requestData(
            method: "PUT",
            path: "api/player/repeat",
            queryItems: [URLQueryItem(name: "state", value: mode.rawValue)]
        )
    }

    func remoteAddToQueue(uris: [String], clear: Bool = false, startPlayback: Bool = false, shuffle: Bool = false) async throws {
        var items = [
            URLQueryItem(name: "uris", value: uris.joined(separator: ",")),
            URLQueryItem(name: "clear", value: clear ? "true" : "false")
        ]
        if startPlayback {
            items.append(URLQueryItem(name: "playback", value: "start"))
        }
        if shuffle {
            items.append(URLQueryItem(name: "shuffle", value: "true"))
        }
        _ = try await requestData(method: "POST", path: "api/queue/items/add", queryItems: items)
    }

    func remoteClearQueue() async throws {
        _ = try await requestData(method: "PUT", path: "api/queue/clear")
    }

    func remoteRemoveQueueItem(id: Int) async throws {
        _ = try await requestData(method: "DELETE", path: "api/queue/items/\(id)")
    }

    func remotePlayQueueItem(id: Int) async throws {
        _ = try await requestData(
            method: "PUT",
            path: "api/player/play",
            queryItems: [URLQueryItem(name: "item_id", value: "\(id)")]
        )
    }

    func remoteSetOutputs(selectedIds: [String]) async throws {
        let payload = try JSONEncoder().encode(["outputs": selectedIds])
        _ = try await requestData(method: "PUT", path: "api/outputs/set", jsonBody: payload)
    }

    func remoteSaveQueueAsPlaylist(name: String) async throws {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        do {
            _ = try await requestData(
                method: "POST",
                path: "api/queue/save",
                queryItems: [URLQueryItem(name: "name", value: trimmed)]
            )
        } catch OwnToneError.httpError(let code, _) where code == 403 || code == 405 {
            throw OwnToneError.modifyingPlaylistsDisabled
        }
    }

    func remoteCreatePlaylistFromTracks(name: String, tracks: [Track]) async throws {
        let serverConfig = try await fetchConfig()
        guard serverConfig.allowModifyingStoredPlaylists else {
            throw OwnToneError.modifyingPlaylistsDisabled
        }
        let uris = tracks.map(\.uri)
        guard !uris.isEmpty else {
            throw OwnToneError.httpError(400, "Add at least one track before saving a remote playlist.")
        }
        // Snapshot current queue? OwnTone creates playlists by saving the active queue via /api/queue/save.
        try await remoteAddToQueue(uris: uris, clear: true, startPlayback: false)
        try await remoteSaveQueueAsPlaylist(name: name)
    }
}
