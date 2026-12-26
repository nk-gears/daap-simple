import Foundation

final class LocalPlaylistStore {
    private let fileURL: URL
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder

    init() {
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        let dir = appSupport.appendingPathComponent("DaapSimple", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        self.fileURL = dir.appendingPathComponent("playlists.json")

        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        enc.dateEncodingStrategy = .iso8601
        self.encoder = enc

        let dec = JSONDecoder()
        dec.dateDecodingStrategy = .iso8601
        self.decoder = dec
    }

    func load() -> [LocalPlaylist] {
        guard let data = try? Data(contentsOf: fileURL),
              let decoded = try? decoder.decode([LocalPlaylist].self, from: data) else {
            return []
        }
        return decoded
    }

    func save(_ playlists: [LocalPlaylist]) {
        guard let data = try? encoder.encode(playlists) else { return }
        try? data.write(to: fileURL, options: .atomic)
    }

    enum M3UExportMode {
        case serverPaths
        case streamURLs(ServerConfig)
    }

    func generateM3U(for playlist: LocalPlaylist, mode: M3UExportMode) -> String {
        var lines = ["#EXTM3U", "#PLAYLIST:\(playlist.name)"]
        for track in playlist.tracks {
            let secs = max(0, track.lengthMs / 1000)
            lines.append("#EXTINF:\(secs),\(track.artist) - \(track.displayTitle)")
            switch mode {
            case .serverPaths:
                if let path = track.path, !path.isEmpty {
                    lines.append(path)
                } else {
                    lines.append(track.uri)
                }
            case .streamURLs(let cfg):
                if track.isRemoteURLStream, let p = track.path {
                    lines.append(p)
                } else if let url = cfg.daapStreamURL(for: track) {
                    lines.append(url.absoluteString)
                }
            }
        }
        return lines.joined(separator: "\n") + "\n"
    }
}
