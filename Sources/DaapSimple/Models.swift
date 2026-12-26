import Foundation

enum PlaybackTarget: String, CaseIterable, Identifiable, Codable {
    case localMac = "local"
    case remoteServer = "remote"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .localMac: return "This Mac"
        case .remoteServer: return "Server"
        }
    }

    var systemImage: String {
        switch self {
        case .localMac: return "laptopcomputer"
        case .remoteServer: return "hifispeaker.2"
        }
    }
}

enum RepeatMode: String, CaseIterable, Codable {
    case off
    case all
    case single

    var next: RepeatMode {
        switch self {
        case .off: return .all
        case .all: return .single
        case .single: return .off
        }
    }

    var systemImage: String {
        switch self {
        case .off: return "repeat"
        case .all: return "repeat"
        case .single: return "repeat.1"
        }
    }
}

struct ServerConfig: Codable, Equatable {
    var host: String
    var port: Int
    var password: String

    static let defaultConfig = ServerConfig(host: "192.168.1.13", port: 3689, password: "")

    var baseURL: URL? {
        var trimmed = host.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.hasPrefix("http://") {
            trimmed = String(trimmed.dropFirst("http://".count))
        } else if trimmed.hasPrefix("https://") {
            trimmed = String(trimmed.dropFirst("https://".count))
        }
        while trimmed.hasSuffix("/") {
            trimmed.removeLast()
        }
        guard !trimmed.isEmpty, port > 0, port <= 65535 else { return nil }
        return URL(string: "http://\(trimmed):\(port)")
    }

    func resolvedArtworkURL(_ raw: String?) -> URL? {
        guard let raw = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !raw.isEmpty else {
            return nil
        }
        if raw.hasPrefix("http://") || raw.hasPrefix("https://") {
            return URL(string: raw)
        }
        guard let base = baseURL else { return nil }
        var cleaned = raw
        if cleaned.hasPrefix("./") {
            cleaned = String(cleaned.dropFirst(2))
        }
        if cleaned.hasPrefix("/") {
            cleaned = String(cleaned.dropFirst(1))
        }
        return base.appendingPathComponent(cleaned)
    }

    func daapStreamURL(for track: Track) -> URL? {
        guard let base = baseURL else { return nil }
        let ext = track.fileExtension
        return base.appendingPathComponent("databases/1/items/\(track.id).\(ext)")
    }
}

struct OwnToneConfig: Decodable, Equatable {
    let libraryName: String
    let version: String
    let allowModifyingStoredPlaylists: Bool
    let websocketPort: Int?

    enum CodingKeys: String, CodingKey {
        case libraryName = "library_name"
        case version
        case allowModifyingStoredPlaylists = "allow_modifying_stored_playlists"
        case websocketPort = "websocket_port"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        libraryName = try c.decodeIfPresent(String.self, forKey: .libraryName) ?? "OwnTone"
        version = try c.decodeIfPresent(String.self, forKey: .version) ?? "unknown"
        allowModifyingStoredPlaylists = try c.decodeIfPresent(Bool.self, forKey: .allowModifyingStoredPlaylists) ?? false
        websocketPort = try c.decodeIfPresent(Int.self, forKey: .websocketPort)
    }
}

struct LibraryStats: Decodable, Equatable {
    let songs: Int
    let artists: Int
    let albums: Int
    let dbPlaytime: Int?
    let fileSize: Int64?
    let updating: Bool?

    enum CodingKeys: String, CodingKey {
        case songs, artists, albums, updating
        case dbPlaytime = "db_playtime"
        case fileSize = "file_size"
    }
}

struct Track: Identifiable, Codable, Hashable {
    let id: Int
    let title: String
    let artist: String
    let album: String
    let albumId: String?
    let albumArtist: String?
    let genre: String?
    let year: Int?
    let trackNumber: Int?
    let discNumber: Int?
    let lengthMs: Int
    let type: String?
    let samplerate: Int?
    let bitrate: Int?
    let channels: Int?
    let mediaKind: String?
    let dataKind: String?
    let path: String?
    let uri: String
    let artworkURL: String?

    enum CodingKeys: String, CodingKey {
        case id, title, artist, album, genre, year, type, samplerate, bitrate, channels, path, uri
        case albumId = "album_id"
        case albumArtist = "album_artist"
        case trackNumber = "track_number"
        case discNumber = "disc_number"
        case lengthMs = "length_ms"
        case mediaKind = "media_kind"
        case dataKind = "data_kind"
        case artworkURL = "artwork_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? "Untitled"
        artist = try c.decodeIfPresent(String.self, forKey: .artist) ?? "Unknown artist"
        album = try c.decodeIfPresent(String.self, forKey: .album) ?? "Unknown album"
        albumId = try c.decodeIfPresent(String.self, forKey: .albumId)
        albumArtist = try c.decodeIfPresent(String.self, forKey: .albumArtist)
        genre = try c.decodeIfPresent(String.self, forKey: .genre)
        year = try c.decodeIfPresent(Int.self, forKey: .year)
        trackNumber = try c.decodeIfPresent(Int.self, forKey: .trackNumber)
        discNumber = try c.decodeIfPresent(Int.self, forKey: .discNumber)
        lengthMs = try c.decodeIfPresent(Int.self, forKey: .lengthMs) ?? 0
        type = try c.decodeIfPresent(String.self, forKey: .type)
        samplerate = try c.decodeIfPresent(Int.self, forKey: .samplerate)
        bitrate = try c.decodeIfPresent(Int.self, forKey: .bitrate)
        channels = try c.decodeIfPresent(Int.self, forKey: .channels)
        mediaKind = try c.decodeIfPresent(String.self, forKey: .mediaKind)
        dataKind = try c.decodeIfPresent(String.self, forKey: .dataKind)
        path = try c.decodeIfPresent(String.self, forKey: .path)
        uri = try c.decodeIfPresent(String.self, forKey: .uri) ?? "library:track:\(id)"
        artworkURL = try c.decodeIfPresent(String.self, forKey: .artworkURL)
    }

    var displayTitle: String {
        let decoded = title.removingPercentEncoding ?? title
        return decoded.isEmpty ? "Track \(id)" : decoded
    }

    var isRemoteURLStream: Bool {
        guard dataKind == "url", let p = path?.lowercased() else { return false }
        return p.hasPrefix("http://") || p.hasPrefix("https://")
    }

    var fileExtension: String {
        let raw = (type ?? "mp3").lowercased()
        switch raw {
        case "mp3", "m4a", "mp4", "aac", "alac", "flac", "wav", "ogg", "opus", "aiff":
            return raw == "alac" ? "m4a" : raw
        default:
            if let p = path {
                let ext = URL(fileURLWithPath: p).pathExtension.lowercased()
                if !ext.isEmpty { return ext }
            }
            return "mp3"
        }
    }

    var durationFormatted: String {
        formatMilliseconds(lengthMs)
    }

    var formatBadge: String {
        let ext = (type ?? (isRemoteURLStream ? "url" : "audio")).uppercased()
        if dataKind == "url" { return "\(ext) · URL" }
        if let br = bitrate, br > 0 { return "\(ext) \(br)k" }
        return ext
    }
}

struct Artist: Identifiable, Decodable, Hashable {
    let id: String
    let name: String
    let albumCount: Int
    let trackCount: Int
    let lengthMs: Int
    let uri: String
    let artworkURL: String?

    enum CodingKeys: String, CodingKey {
        case id, name, uri
        case albumCount = "album_count"
        case trackCount = "track_count"
        case lengthMs = "length_ms"
        case artworkURL = "artwork_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "Unknown artist"
        albumCount = try c.decodeIfPresent(Int.self, forKey: .albumCount) ?? 0
        trackCount = try c.decodeIfPresent(Int.self, forKey: .trackCount) ?? 0
        lengthMs = try c.decodeIfPresent(Int.self, forKey: .lengthMs) ?? 0
        uri = try c.decodeIfPresent(String.self, forKey: .uri) ?? "library:artist:\(id)"
        artworkURL = try c.decodeIfPresent(String.self, forKey: .artworkURL)
    }
}

struct Album: Identifiable, Decodable, Hashable {
    let id: String
    let name: String
    let artist: String
    let artistId: String?
    let trackCount: Int
    let lengthMs: Int
    let year: Int?
    let uri: String
    let artworkURL: String?

    enum CodingKeys: String, CodingKey {
        case id, name, artist, year, uri
        case artistId = "artist_id"
        case trackCount = "track_count"
        case lengthMs = "length_ms"
        case artworkURL = "artwork_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "Unknown album"
        artist = try c.decodeIfPresent(String.self, forKey: .artist) ?? "Unknown artist"
        artistId = try c.decodeIfPresent(String.self, forKey: .artistId)
        trackCount = try c.decodeIfPresent(Int.self, forKey: .trackCount) ?? 0
        lengthMs = try c.decodeIfPresent(Int.self, forKey: .lengthMs) ?? 0
        year = try c.decodeIfPresent(Int.self, forKey: .year)
        uri = try c.decodeIfPresent(String.self, forKey: .uri) ?? "library:album:\(id)"
        artworkURL = try c.decodeIfPresent(String.self, forKey: .artworkURL)
    }
}

struct RemotePlaylist: Identifiable, Decodable, Hashable {
    let id: Int
    let name: String
    let path: String?
    let type: String
    let smartPlaylist: Bool
    let itemCount: Int
    let uri: String

    enum CodingKeys: String, CodingKey {
        case id, name, path, type, uri
        case smartPlaylist = "smart_playlist"
        case itemCount = "item_count"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "Playlist \(id)"
        path = try c.decodeIfPresent(String.self, forKey: .path)
        type = try c.decodeIfPresent(String.self, forKey: .type) ?? "plain"
        smartPlaylist = try c.decodeIfPresent(Bool.self, forKey: .smartPlaylist) ?? false
        itemCount = try c.decodeIfPresent(Int.self, forKey: .itemCount) ?? 0
        uri = try c.decodeIfPresent(String.self, forKey: .uri) ?? "library:playlist:\(id)"
    }
}

struct LocalPlaylist: Identifiable, Codable, Hashable {
    let id: UUID
    var name: String
    var tracks: [Track]
    var createdAt: Date
    var updatedAt: Date

    init(id: UUID = UUID(), name: String, tracks: [Track] = [], createdAt: Date = Date(), updatedAt: Date = Date()) {
        self.id = id
        self.name = name
        self.tracks = tracks
        self.createdAt = createdAt
        self.updatedAt = updatedAt
    }

    var totalLengthMs: Int {
        tracks.reduce(0) { $0 + $1.lengthMs }
    }
}

struct QueueItem: Identifiable, Decodable, Hashable {
    let id: Int
    let position: Int
    let trackId: Int?
    let title: String
    let artist: String
    let album: String
    let lengthMs: Int
    let artworkURL: String?
    let uri: String

    enum CodingKeys: String, CodingKey {
        case id, position, title, artist, album, uri
        case trackId = "track_id"
        case lengthMs = "length_ms"
        case artworkURL = "artwork_url"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        position = try c.decodeIfPresent(Int.self, forKey: .position) ?? 0
        trackId = try c.decodeIfPresent(Int.self, forKey: .trackId)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? "Untitled"
        artist = try c.decodeIfPresent(String.self, forKey: .artist) ?? "Unknown artist"
        album = try c.decodeIfPresent(String.self, forKey: .album) ?? "Unknown album"
        lengthMs = try c.decodeIfPresent(Int.self, forKey: .lengthMs) ?? 0
        artworkURL = try c.decodeIfPresent(String.self, forKey: .artworkURL)
        uri = try c.decodeIfPresent(String.self, forKey: .uri) ?? ""
    }

    var displayTitle: String {
        title.removingPercentEncoding ?? title
    }

    func toTrackFallback() -> Track? {
        let json: [String: Any] = [
            "id": trackId ?? id,
            "title": title,
            "artist": artist,
            "album": album,
            "length_ms": lengthMs,
            "uri": uri,
            "artwork_url": artworkURL ?? ""
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: json) else { return nil }
        return try? JSONDecoder().decode(Track.self, from: data)
    }
}

struct QueueResponse: Decodable {
    let version: Int
    let count: Int
    let items: [QueueItem]
}

struct PlayerState: Decodable, Equatable {
    let state: String
    let repeatMode: String
    let consume: Bool
    let shuffle: Bool
    let volume: Int
    let itemId: Int
    let itemLengthMs: Int
    let itemProgressMs: Int

    enum CodingKeys: String, CodingKey {
        case state, consume, shuffle, volume
        case repeatMode = "repeat"
        case itemId = "item_id"
        case itemLengthMs = "item_length_ms"
        case itemProgressMs = "item_progress_ms"
    }

    var isPlaying: Bool { state == "play" }
}

struct AudioOutput: Identifiable, Decodable, Hashable {
    let id: String
    let name: String
    let type: String
    let selected: Bool
    let volume: Int
    let format: String?
}

struct OutputsResponse: Decodable {
    let outputs: [AudioOutput]
}

struct PagedItems<T: Decodable>: Decodable {
    let items: [T]
    let total: Int?
    let offset: Int?
    let limit: Int?
}

struct SearchResponse: Decodable {
    let tracks: PagedItems<Track>?
    let artists: PagedItems<Artist>?
    let albums: PagedItems<Album>?
}

enum SidebarSection: Hashable {
    case allTracks
    case artists
    case albums
    case serverQueue
    case remotePlaylist(Int)
    case localPlaylist(UUID)
}

func formatMilliseconds(_ ms: Int) -> String {
    guard ms > 0 else { return "0:00" }
    let totalSeconds = ms / 1000
    let hours = totalSeconds / 3600
    let minutes = (totalSeconds % 3600) / 60
    let seconds = totalSeconds % 60
    if hours > 0 {
        return String(format: "%d:%02d:%02d", hours, minutes, seconds)
    }
    return String(format: "%d:%02d", minutes, seconds)
}

func formatBytes(_ bytes: Int64) -> String {
    let formatter = ByteCountFormatter()
    formatter.countStyle = .file
    return formatter.string(fromByteCount: bytes)
}
