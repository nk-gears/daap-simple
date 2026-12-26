import SwiftUI

struct MainContentView: View {
    @EnvironmentObject var appState: AppState

    var body: some View {
        Group {
            if !appState.isConnected && !appState.isConnecting {
                disconnectedView
            } else if !appState.searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                searchResultsView
            } else {
                switch appState.selection {
                case .allTracks:
                    allTracksView
                case .artists:
                    artistsView
                case .albums:
                    albumsView
                case .serverQueue:
                    serverQueueView
                case .remotePlaylist(let id):
                    remotePlaylistView(id: id)
                case .localPlaylist(let id):
                    localPlaylistView(id: id)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    // MARK: - Disconnected State

    private var disconnectedView: some View {
        EmptyStateView(
            "Not Connected to OwnTone",
            systemImage: "wifi.slash",
            description: appState.connectionError ?? "Unable to reach \(appState.serverConfig.host):\(appState.serverConfig.port)"
        ) {
            HStack {
                Button("Retry") {
                    Task { await appState.connectAndLoad() }
                }
                .buttonStyle(.borderedProminent)
                Button("Server Settings…") {
                    appState.showingSettings = true
                }
            }
        }
    }

    // MARK: - Search Results

    private var searchResultsView: some View {
        VStack(spacing: 0) {
            SectionHeader(
                title: "Search: “\(appState.searchText)”",
                subtitle: appState.isSearching
                    ? "Searching…"
                    : "\(appState.searchResults.count) tracks · \(appState.searchAlbums.count) albums · \(appState.searchArtists.count) artists",
                tracks: appState.searchResults
            )
            Divider()
            if appState.isSearching && appState.searchResults.isEmpty {
                ProgressView("Searching library…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if appState.searchResults.isEmpty {
                EmptyStateView(
                    "No Results",
                    systemImage: "magnifyingglass",
                    description: "No tracks matched “\(appState.searchText)”."
                )
            } else {
                TrackListView(tracks: appState.searchResults)
            }
        }
    }

    // MARK: - All Tracks

    private var allTracksView: some View {
        VStack(spacing: 0) {
            SectionHeader(
                title: "All Tracks",
                subtitle: "Showing \(appState.allTracks.count) of \(appState.allTracksTotal) music tracks",
                tracks: appState.allTracks
            ) {
                if appState.allTracks.count < appState.allTracksTotal {
                    Button {
                        Task { await appState.loadMoreAllTracksIfNeeded() }
                    } label: {
                        if appState.isLoadingMoreTracks {
                            ProgressView().controlSize(.small)
                        } else {
                            Text("Load More")
                        }
                    }
                    .disabled(appState.isLoadingMoreTracks)
                }
            }
            Divider()
            if appState.isLoadingContent && appState.allTracks.isEmpty {
                ProgressView("Loading tracks…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                TrackListView(tracks: appState.allTracks, onReachEnd: {
                    Task { await appState.loadMoreAllTracksIfNeeded() }
                })
            }
        }
    }

    // MARK: - Artists

    private var artistsView: some View {
        HSplitView {
            List(appState.artists, selection: Binding(
                get: { appState.selectedArtist?.id },
                set: { newId in
                    if let artist = appState.artists.first(where: { $0.id == newId }) {
                        Task { await appState.selectArtist(artist) }
                    }
                }
            )) { artist in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(artist.name)
                            .lineLimit(1)
                        Text("\(artist.albumCount) album(s) · \(artist.trackCount) track(s)")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                }
                .padding(.vertical, 2)
                .tag(artist.id)
            }
            .frame(minWidth: 200, idealWidth: 240, maxWidth: 320)

            VStack(spacing: 0) {
                if let artist = appState.selectedArtist {
                    SectionHeader(
                        title: artist.name,
                        subtitle: "\(appState.artistTracks.count) track(s)",
                        tracks: appState.artistTracks
                    )
                    Divider()
                    if appState.isLoadingContent && appState.artistTracks.isEmpty {
                        ProgressView("Loading artist tracks…")
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        TrackListView(tracks: appState.artistTracks)
                    }
                } else {
                    EmptyStateView("Select an Artist", systemImage: "music.mic")
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    // MARK: - Albums

    private var albumsView: some View {
        VStack(spacing: 0) {
            if let album = appState.selectedAlbum {
                HStack(spacing: 16) {
                    Button {
                        Task { await appState.selectAlbum(nil) }
                    } label: {
                        Label("Albums", systemImage: "chevron.left")
                    }

                    ArtworkView(url: appState.serverConfig.resolvedArtworkURL(album.artworkURL), size: 64)

                    VStack(alignment: .leading, spacing: 4) {
                        Text(album.name)
                            .font(.title2.weight(.semibold))
                            .lineLimit(1)
                        Text("\(album.artist) · \(album.trackCount) track(s)\(album.year.map { $0 > 0 ? " · \($0)" : "" } ?? "")")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    }

                    Spacer()

                    Button {
                        appState.playTracks(appState.albumTracks)
                    } label: {
                        Label("Play", systemImage: "play.fill")
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(appState.albumTracks.isEmpty)

                    Button {
                        appState.playTracks(appState.albumTracks, shuffle: true)
                    } label: {
                        Label("Shuffle", systemImage: "shuffle")
                    }
                    .disabled(appState.albumTracks.isEmpty)
                }
                .padding()

                Divider()

                if appState.isLoadingContent && appState.albumTracks.isEmpty {
                    ProgressView("Loading album tracks…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    TrackListView(tracks: appState.albumTracks)
                }
            } else {
                SectionHeader(
                    title: "Albums",
                    subtitle: "\(appState.albums.count) albums",
                    tracks: []
                )
                Divider()
                if appState.isLoadingContent && appState.albums.isEmpty {
                    ProgressView("Loading albums…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 155, maximum: 195), spacing: 16)], spacing: 20) {
                            ForEach(appState.albums) { album in
                                Button {
                                    Task { await appState.selectAlbum(album) }
                                } label: {
                                    VStack(alignment: .leading, spacing: 6) {
                                        ArtworkView(
                                            url: appState.serverConfig.resolvedArtworkURL(album.artworkURL),
                                            size: 150
                                        )
                                        Text(album.name)
                                            .font(.callout.weight(.medium))
                                            .lineLimit(1)
                                            .foregroundStyle(.primary)
                                        Text(album.artist)
                                            .font(.caption)
                                            .lineLimit(1)
                                            .foregroundStyle(.secondary)
                                    }
                                    .frame(width: 150, alignment: .leading)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding()
                    }
                }
            }
        }
    }

    // MARK: - Remote Playlist

    private func remotePlaylistView(id: Int) -> some View {
        let playlist = appState.remotePlaylists.first(where: { $0.id == id })
        return VStack(spacing: 0) {
            SectionHeader(
                title: playlist?.name ?? "Server Playlist",
                subtitle: "\(appState.selectedRemotePlaylistTracks.count) track(s)" +
                    ((playlist?.smartPlaylist ?? false) ? " · Smart Playlist" : "") +
                    (appState.canModifyRemotePlaylists ? "" : " · Read-only on server"),
                tracks: appState.selectedRemotePlaylistTracks
            ) {
                if let playlist {
                    Button {
                        Task { await appState.saveRemotePlaylistLocally(playlist) }
                    } label: {
                        Label("Clone Local", systemImage: "doc.on.doc")
                    }
                    .help("Save an editable copy to your Local Playlists")
                }
            }
            Divider()
            if appState.isLoadingContent && appState.selectedRemotePlaylistTracks.isEmpty {
                ProgressView("Loading playlist…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if appState.selectedRemotePlaylistTracks.isEmpty {
                EmptyStateView(
                    "No Tracks",
                    systemImage: "music.note.list",
                    description: "This playlist is empty or returned 0 items from OwnTone."
                )
            } else {
                TrackListView(tracks: appState.selectedRemotePlaylistTracks)
            }
        }
    }

    // MARK: - Local Playlist

    private func localPlaylistView(id: UUID) -> some View {
        guard let playlist = appState.localPlaylists.first(where: { $0.id == id }) else {
            return AnyView(EmptyStateView("Playlist Deleted", systemImage: "list.star"))
        }
        return AnyView(
            VStack(spacing: 0) {
                SectionHeader(
                    title: playlist.name,
                    subtitle: "\(playlist.tracks.count) track(s) · \(formatMilliseconds(playlist.totalLengthMs)) · Saved locally",
                    tracks: playlist.tracks
                ) {
                    Menu {
                        Button("Rename…") {
                            appState.renamingLocalPlaylist = playlist
                        }
                        Divider()
                        Button("Export M3U (OwnTone /music paths)") {
                            appState.exportM3U(for: playlist, serverPaths: true)
                        }
                        Button("Export M3U (HTTP stream URLs)") {
                            appState.exportM3U(for: playlist, serverPaths: false)
                        }
                        if appState.canModifyRemotePlaylists {
                            Divider()
                            Button("Save to OwnTone Server") {
                                Task { await appState.createRemotePlaylist(name: playlist.name, tracks: playlist.tracks) }
                            }
                        }
                        Divider()
                        Button("Delete Playlist", role: .destructive) {
                            appState.deleteLocalPlaylist(id: playlist.id)
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                }
                Divider()
                if playlist.tracks.isEmpty {
                    EmptyStateView(
                        "Empty Playlist",
                        systemImage: "list.star",
                        description: "Right-click any track in your library to add it to “\(playlist.name)”."
                    )
                } else {
                    TrackListView(
                        tracks: playlist.tracks,
                        removableLocalPlaylistId: playlist.id
                    )
                }
            }
        )
    }

    // MARK: - Server Queue & Outputs

    private var serverQueueView: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(appState.serverDisplayName) Queue & Outputs")
                        .font(.title2.weight(.semibold))
                    Text("\(appState.remoteQueue.count) item(s) queued on server")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button {
                    Task { await appState.refreshRemoteState() }
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                Button {
                    appState.saveRemoteQueueAsLocalPlaylist(name: "Server Queue \(shortDate())")
                } label: {
                    Label("Save Locally", systemImage: "square.and.arrow.down")
                }
                .disabled(appState.remoteQueue.isEmpty)
                Button(role: .destructive) {
                    Task { await appState.clearRemoteQueue() }
                } label: {
                    Label("Clear", systemImage: "trash")
                }
                .disabled(appState.remoteQueue.isEmpty)
            }
            .padding()

            if !appState.remoteOutputs.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) {
                        ForEach(appState.remoteOutputs) { output in
                            Button {
                                Task { await appState.toggleRemoteOutput(output) }
                            } label: {
                                HStack(spacing: 6) {
                                    Image(systemName: output.selected ? "hifispeaker.fill" : "hifispeaker")
                                        .foregroundStyle(output.selected ? .white : .secondary)
                                    VStack(alignment: .leading, spacing: 0) {
                                        Text(output.name)
                                            .font(.callout.weight(.medium))
                                        Text("\(output.type) · \(output.volume)%")
                                            .font(.caption2)
                                            .opacity(0.8)
                                    }
                                }
                                .padding(.horizontal, 12)
                                .padding(.vertical, 7)
                                .background(
                                    output.selected ? Color.accentColor : Color.secondary.opacity(0.14),
                                    in: RoundedRectangle(cornerRadius: 8)
                                )
                                .foregroundStyle(output.selected ? .white : .primary)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal)
                    .padding(.bottom, 10)
                }
            }

            Divider()

            if appState.remoteQueue.isEmpty {
                EmptyStateView(
                    "Server Queue is Empty",
                    systemImage: "list.bullet.rectangle",
                    description: "Right-click any track and choose “Add to Server Queue” or “Play on Server”."
                )
            } else {
                List {
                    ForEach(appState.remoteQueue) { item in
                        let isCurrent = appState.remotePlayerState?.itemId == item.id
                        HStack(spacing: 12) {
                            Image(systemName: isCurrent ? "speaker.wave.2.fill" : "music.note")
                                .foregroundStyle(isCurrent ? Color.accentColor : Color.secondary)
                                .frame(width: 20)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.displayTitle)
                                    .font(.body.weight(isCurrent ? .semibold : .regular))
                                    .lineLimit(1)
                                Text("\(item.artist) — \(item.album)")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                            Spacer()
                            Text(formatMilliseconds(item.lengthMs))
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                            Button {
                                Task { await appState.removeRemoteQueueItem(item) }
                            } label: {
                                Image(systemName: "xmark.circle")
                                    .foregroundStyle(.secondary)
                            }
                            .buttonStyle(.plain)
                        }
                        .contentShape(Rectangle())
                        .onTapGesture(count: 2) {
                            Task { await appState.playRemoteQueueItem(item) }
                        }
                    }
                }
                .listStyle(.inset)
            }
        }
    }

    private func shortDate() -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH:mm"
        return f.string(from: Date())
    }
}

// MARK: - Section Header

struct SectionHeader<Trailing: View>: View {
    @EnvironmentObject var appState: AppState
    let title: String
    let subtitle: String
    let tracks: [Track]
    @ViewBuilder var trailing: () -> Trailing

    init(
        title: String,
        subtitle: String,
        tracks: [Track],
        @ViewBuilder trailing: @escaping () -> Trailing = { EmptyView() }
    ) {
        self.title = title
        self.subtitle = subtitle
        self.tracks = tracks
        self.trailing = trailing
    }

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.title2.weight(.semibold))
                    .lineLimit(1)
                Text(subtitle)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }

            Spacer()

            trailing()

            if !tracks.isEmpty {
                Button {
                    appState.promptNewPlaylist(with: tracks)
                } label: {
                    Label("Save Playlist", systemImage: "plus.rectangle.on.rectangle")
                }
                .help("Save these tracks as a playlist")

                Button {
                    appState.playTracks(tracks, shuffle: true)
                } label: {
                    Label("Shuffle", systemImage: "shuffle")
                }

                Button {
                    appState.playTracks(tracks, shuffle: false)
                } label: {
                    Label("Play", systemImage: "play.fill")
                }
                .buttonStyle(.borderedProminent)
            }
        }
        .padding(.horizontal)
        .padding(.vertical, 12)
    }
}

// MARK: - Track List

struct TrackListView: View {
    @EnvironmentObject var appState: AppState
    let tracks: [Track]
    var removableLocalPlaylistId: UUID? = nil
    var onReachEnd: (() -> Void)? = nil

    @State private var selectedTrackId: Int?

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text("#").frame(width: 30, alignment: .trailing)
                Text("Title").frame(maxWidth: .infinity, alignment: .leading)
                Text("Artist").frame(width: 170, alignment: .leading)
                Text("Album").frame(width: 170, alignment: .leading)
                Text("Format").frame(width: 78, alignment: .trailing)
                Text("Time").frame(width: 54, alignment: .trailing)
            }
            .font(.caption.weight(.medium))
            .foregroundStyle(.secondary)
            .padding(.horizontal, 16)
            .padding(.vertical, 6)
            .background(Color.secondary.opacity(0.06))

            Divider()

            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(Array(tracks.enumerated()), id: \.element.id) { index, track in
                        TrackRowView(
                            index: index,
                            track: track,
                            isSelected: selectedTrackId == track.id,
                            isNowPlaying: isNowPlaying(track),
                            removableLocalPlaylistId: removableLocalPlaylistId,
                            allTracks: tracks
                        )
                        .onTapGesture {
                            selectedTrackId = track.id
                        }
                        .onTapGesture(count: 2) {
                            appState.playTrack(track, in: tracks)
                        }
                        .onAppear {
                            if index == tracks.count - 1 {
                                onReachEnd?()
                            }
                        }
                        Divider()
                            .padding(.leading, 56)
                    }
                }
            }
        }
    }

    private func isNowPlaying(_ track: Track) -> Bool {
        if appState.playbackTarget == .localMac {
            return appState.currentLocalTrack?.id == track.id
        }
        return appState.currentRemoteQueueItem?.trackId == track.id
    }
}

private struct TrackRowView: View {
    @EnvironmentObject var appState: AppState
    let index: Int
    let track: Track
    let isSelected: Bool
    let isNowPlaying: Bool
    let removableLocalPlaylistId: UUID?
    let allTracks: [Track]

    var body: some View {
        HStack(spacing: 12) {
            Group {
                if isNowPlaying {
                    Image(systemName: "speaker.wave.2.fill")
                        .foregroundStyle(Color.accentColor)
                } else {
                    Text("\(index + 1)")
                        .foregroundStyle(.secondary)
                }
            }
            .font(.caption.monospacedDigit())
            .frame(width: 30, alignment: .trailing)

            Text(track.displayTitle)
                .font(.body.weight(isNowPlaying ? .semibold : .regular))
                .foregroundStyle(isNowPlaying ? Color.accentColor : .primary)
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)

            Text(track.artist)
                .font(.callout)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .frame(width: 170, alignment: .leading)

            Text(track.album)
                .font(.callout)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .frame(width: 170, alignment: .leading)

            Text(track.formatBadge)
                .font(.caption2.monospaced())
                .foregroundStyle(.tertiary)
                .lineLimit(1)
                .frame(width: 78, alignment: .trailing)

            Text(track.durationFormatted)
                .font(.callout.monospacedDigit())
                .foregroundStyle(.secondary)
                .frame(width: 54, alignment: .trailing)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
        .background(isSelected ? Color.accentColor.opacity(0.16) : Color.clear)
        .contentShape(Rectangle())
        .contextMenu {
            Button("Play on This Mac") {
                appState.playLocally(track, in: allTracks)
            }
            Button("Play on \(appState.serverDisplayName) Server") {
                Task { await appState.playOnServer([track], context: allTracks, clicked: track) }
            }
            Divider()
            Button("Play Next") {
                appState.playNextOnActiveTarget(track)
            }
            Button("Add to Server Queue") {
                Task { await appState.addToServerQueue([track]) }
            }
            Divider()
            Menu("Add to Local Playlist") {
                if appState.localPlaylists.isEmpty {
                    Button("New Playlist…") {
                        appState.promptNewPlaylist(with: [track])
                    }
                } else {
                    ForEach(appState.localPlaylists) { pl in
                        Button(pl.name) {
                            appState.addTracks([track], toLocalPlaylist: pl.id)
                        }
                    }
                    Divider()
                    Button("New Playlist…") {
                        appState.promptNewPlaylist(with: [track])
                    }
                }
            }
            Button("Copy Stream URL") {
                appState.copyStreamURL(for: track)
            }
            if let plId = removableLocalPlaylistId {
                Divider()
                Button("Remove from Playlist", role: .destructive) {
                    appState.removeTrack(trackId: track.id, fromLocalPlaylist: plId)
                }
            }
        }
    }
}

// MARK: - Artwork Helper

struct ArtworkView: View {
    let url: URL?
    let size: CGFloat

    var body: some View {
        Group {
            if let url {
                AsyncImage(url: url) { phase in
                    switch phase {
                    case .success(let image):
                        image
                            .resizable()
                            .aspectRatio(contentMode: .fill)
                    default:
                        placeholder
                    }
                }
            } else {
                placeholder
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: max(6, size * 0.08)))
        .overlay(
            RoundedRectangle(cornerRadius: max(6, size * 0.08))
                .strokeBorder(Color.primary.opacity(0.08), lineWidth: 0.5)
        )
    }

    private var placeholder: some View {
        ZStack {
            LinearGradient(
                colors: [Color.accentColor.opacity(0.28), Color.secondary.opacity(0.18)],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            Image(systemName: "music.note")
                .font(.system(size: size * 0.36))
                .foregroundStyle(.secondary)
        }
    }
}
