import AppKit
import AVFoundation
import Combine
import Foundation
import MediaPlayer
import SwiftUI
import UniformTypeIdentifiers

struct ToastMessage: Identifiable, Equatable {
    let id = UUID()
    let text: String
    let isError: Bool
}

@MainActor
final class PlaybackProgress: ObservableObject {
    @Published var seconds: Double = 0
    @Published var duration: Double = 0
}

@MainActor
final class AppState: ObservableObject {
    // MARK: - Connection & Server
    @Published var serverConfig: ServerConfig {
        didSet {
            saveServerConfig()
            proxy.updateConfig(serverConfig)
            Task { await client.updateConfig(serverConfig) }
        }
    }
    @Published var ownToneConfig: OwnToneConfig?
    @Published var libraryStats: LibraryStats?
    @Published var isConnected = false
    @Published var isConnecting = false
    @Published var connectionError: String?

    // MARK: - Navigation & Library Data
    @Published var selection: SidebarSection = .allTracks {
        didSet {
            if selection != oldValue {
                Task { await loadSelection() }
            }
        }
    }
    @Published var searchText = ""
    @Published var isSearching = false
    @Published var searchResults: [Track] = []
    @Published var searchAlbums: [Album] = []
    @Published var searchArtists: [Artist] = []

    @Published var allTracks: [Track] = []
    @Published var allTracksTotal = 0
    @Published var isLoadingMoreTracks = false

    @Published var artists: [Artist] = []
    @Published var selectedArtist: Artist?
    @Published var artistTracks: [Track] = []

    @Published var albums: [Album] = []
    @Published var selectedAlbum: Album?
    @Published var albumTracks: [Track] = []

    @Published var remotePlaylists: [RemotePlaylist] = []
    @Published var selectedRemotePlaylistTracks: [Track] = []

    @Published var localPlaylists: [LocalPlaylist] = []

    @Published var isLoadingContent = false
    @Published var toast: ToastMessage?

    // MARK: - Sheets
    @Published var showingSettings = false
    @Published var showingCreatePlaylist = false
    @Published var pendingTracksForNewPlaylist: [Track] = []
    @Published var renamingLocalPlaylist: LocalPlaylist?

    // MARK: - Playback Mode
    @Published var playbackTarget: PlaybackTarget = .localMac {
        didSet {
            if playbackTarget == .remoteServer {
                startRemotePolling()
            } else {
                stopRemotePolling()
            }
        }
    }

    // MARK: - Local Mac Playback State (AVPlayer)
    let playbackProgress = PlaybackProgress()
    @Published var localQueue: [Track] = []
    @Published var localQueueIndex: Int?
    @Published var localIsPlaying = false
    @Published var localVolume: Double = 0.85 {
        didSet {
            player.volume = Float(localVolume)
        }
    }
    @Published var localShuffle = false
    @Published var localRepeatMode: RepeatMode = .off
    @Published var localPlaybackError: String?

    var currentLocalTrack: Track? {
        guard let idx = localQueueIndex, localQueue.indices.contains(idx) else { return nil }
        return localQueue[idx]
    }

    // MARK: - Remote OwnTone Playback State
    @Published var remotePlayerState: PlayerState?
    @Published var remoteQueue: [QueueItem] = []
    @Published var remoteOutputs: [AudioOutput] = []

    var currentRemoteQueueItem: QueueItem? {
        guard let itemId = remotePlayerState?.itemId, itemId > 0 else { return nil }
        return remoteQueue.first(where: { $0.id == itemId })
    }

    // MARK: - Private Services
    private let client: OwnToneClient
    private let proxy: AudioStreamProxy
    private let playlistStore = LocalPlaylistStore()
    private let player = AVPlayer()
    private var timeObserver: Any?
    private var endObserver: NSObjectProtocol?
    private var statusObserver: NSKeyValueObservation?
    private var remotePollTask: Task<Void, Never>?
    private var searchTask: Task<Void, Never>?
    private var toastTask: Task<Void, Never>?
    private var cancellables = Set<AnyCancellable>()
    private static let serverConfigKey = "DaapSimple.ServerConfig"

    init() {
        let initial: ServerConfig
        if let data = UserDefaults.standard.data(forKey: Self.serverConfigKey),
           let decoded = try? JSONDecoder().decode(ServerConfig.self, from: data) {
            initial = decoded
        } else {
            initial = .defaultConfig
        }
        self.serverConfig = initial
        self.client = OwnToneClient(config: initial)
        self.proxy = AudioStreamProxy(config: initial)
        self.localPlaylists = playlistStore.load()

        player.volume = Float(localVolume)
        setupPlayerObservers()
        setupRemoteMediaKeys()
        setupSearchDebounce()

        Task {
            await connectAndLoad()
        }
    }

    deinit {
        if let obs = timeObserver {
            player.removeTimeObserver(obs)
        }
        if let endObs = endObserver {
            NotificationCenter.default.removeObserver(endObs)
        }
        remotePollTask?.cancel()
        searchTask?.cancel()
        toastTask?.cancel()
    }

    // MARK: - Connection

    private func saveServerConfig() {
        if let data = try? JSONEncoder().encode(serverConfig) {
            UserDefaults.standard.set(data, forKey: Self.serverConfigKey)
        }
    }

    func connectAndLoad() async {
        isConnecting = true
        connectionError = nil
        do {
            async let cfgTask = client.fetchConfig()
            async let statsTask = client.fetchLibraryStats()
            async let playlistsTask = client.fetchPlaylists()
            async let outputsTask = client.fetchOutputs()
            async let playerTask = client.fetchPlayerState()
            async let queueTask = client.fetchQueue()

            let (cfg, stats, playlists, outputs, pState, queue) = try await (
                cfgTask, statsTask, playlistsTask, outputsTask, playerTask, queueTask
            )
            ownToneConfig = cfg
            libraryStats = stats
            remotePlaylists = playlists
            remoteOutputs = outputs
            remotePlayerState = pState
            remoteQueue = queue.items
            isConnected = true
            isConnecting = false

            await loadSelection()
        } catch {
            isConnected = false
            isConnecting = false
            connectionError = error.localizedDescription
            showToast("Could not connect: \(error.localizedDescription)", isError: true)
        }
    }

    func refreshLibrary() async {
        await connectAndLoad()
        if case .artists = selection {
            artists = (try? await client.fetchArtists()) ?? artists
        } else if case .albums = selection {
            albums = (try? await client.fetchAlbums()) ?? albums
        }
    }

    func triggerServerRescan() async {
        do {
            try await client.rescanLibrary()
            showToast("Triggered library rescan on \(serverDisplayName)")
        } catch {
            showToast("Rescan failed: \(error.localizedDescription)", isError: true)
        }
    }

    var serverDisplayName: String {
        ownToneConfig?.libraryName ?? serverConfig.host
    }

    var canModifyRemotePlaylists: Bool {
        ownToneConfig?.allowModifyingStoredPlaylists ?? false
    }

    // MARK: - Loading Sections

    func loadSelection() async {
        guard isConnected else { return }
        isLoadingContent = true
        defer { isLoadingContent = false }

        do {
            switch selection {
            case .allTracks:
                if allTracks.isEmpty {
                    let page = try await client.fetchMusicTracks(limit: 200, offset: 0)
                    allTracks = page.items
                    allTracksTotal = page.total
                }
            case .artists:
                if artists.isEmpty {
                    artists = try await client.fetchArtists()
                }
                if selectedArtist == nil, let first = artists.first {
                    selectedArtist = first
                    artistTracks = try await client.fetchArtistTracks(artistName: first.name)
                }
            case .albums:
                if albums.isEmpty {
                    albums = try await client.fetchAlbums()
                }
            case .serverQueue:
                await refreshRemoteState()
            case .remotePlaylist(let id):
                selectedRemotePlaylistTracks = try await client.fetchPlaylistTracks(id: id)
            case .localPlaylist:
                break
            }
        } catch {
            showToast("Load error: \(error.localizedDescription)", isError: true)
        }
    }

    func loadMoreAllTracksIfNeeded() async {
        guard !isLoadingMoreTracks, allTracks.count < allTracksTotal else { return }
        isLoadingMoreTracks = true
        defer { isLoadingMoreTracks = false }
        do {
            let page = try await client.fetchMusicTracks(limit: 200, offset: allTracks.count)
            let existing = Set(allTracks.map(\.id))
            allTracks.append(contentsOf: page.items.filter { !existing.contains($0.id) })
            allTracksTotal = page.total
        } catch {
            showToast("Could not load more tracks: \(error.localizedDescription)", isError: true)
        }
    }

    func selectArtist(_ artist: Artist) async {
        selectedArtist = artist
        isLoadingContent = true
        defer { isLoadingContent = false }
        do {
            artistTracks = try await client.fetchArtistTracks(artistName: artist.name)
        } catch {
            showToast("Failed to load artist tracks: \(error.localizedDescription)", isError: true)
        }
    }

    func selectAlbum(_ album: Album?) async {
        selectedAlbum = album
        guard let album else {
            albumTracks = []
            return
        }
        isLoadingContent = true
        defer { isLoadingContent = false }
        do {
            albumTracks = try await client.fetchAlbumTracks(albumId: album.id)
        } catch {
            showToast("Failed to load album tracks: \(error.localizedDescription)", isError: true)
        }
    }

    // MARK: - Search

    private func setupSearchDebounce() {
        $searchText
            .removeDuplicates()
            .debounce(for: .milliseconds(300), scheduler: RunLoop.main)
            .sink { [weak self] text in
                guard let self else { return }
                self.searchTask?.cancel()
                let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.isEmpty {
                    self.isSearching = false
                    self.searchResults = []
                    self.searchAlbums = []
                    self.searchArtists = []
                    return
                }
                self.searchTask = Task {
                    await self.performSearch(query: trimmed)
                }
            }
            .store(in: &cancellables)
    }

    private func performSearch(query: String) async {
        guard isConnected else { return }
        isSearching = true
        do {
            let resp = try await client.search(query: query, limit: 200)
            guard !Task.isCancelled else { return }
            searchResults = resp.tracks?.items ?? []
            searchAlbums = resp.albums?.items ?? []
            searchArtists = resp.artists?.items ?? []
        } catch {
            if !Task.isCancelled {
                showToast("Search error: \(error.localizedDescription)", isError: true)
            }
        }
        isSearching = false
    }

    // MARK: - Unified Playback Entry Points

    func playTrack(_ track: Track, in context: [Track]) {
        switch playbackTarget {
        case .localMac:
            playLocally(track, in: context)
        case .remoteServer:
            Task { await playOnServer([track], context: context, clicked: track) }
        }
    }

    func playTracks(_ tracks: [Track], shuffle: Bool = false) {
        guard !tracks.isEmpty else { return }
        let ordered = shuffle ? tracks.shuffled() : tracks
        switch playbackTarget {
        case .localMac:
            localShuffle = shuffle
            playLocally(ordered[0], in: ordered)
        case .remoteServer:
            Task {
                do {
                    try await client.remoteAddToQueue(
                        uris: ordered.map(\.uri),
                        clear: true,
                        startPlayback: true,
                        shuffle: shuffle
                    )
                    await refreshRemoteState()
                    showToast("Playing \(ordered.count) track(s) on \(serverDisplayName)")
                } catch {
                    showToast("Remote play failed: \(error.localizedDescription)", isError: true)
                }
            }
        }
    }

    func playNextOnActiveTarget(_ track: Track) {
        if playbackTarget == .localMac {
            if let idx = localQueueIndex {
                localQueue.insert(track, at: min(idx + 1, localQueue.count))
            } else {
                playLocally(track, in: [track])
            }
            showToast("Playing next: \(track.displayTitle)")
        } else {
            Task { await addToServerQueue([track], start: false) }
        }
    }

    func togglePlayPause() {
        switch playbackTarget {
        case .localMac:
            if localIsPlaying {
                player.pause()
                localIsPlaying = false
            } else if currentLocalTrack != nil {
                player.play()
                localIsPlaying = true
            } else if let first = displayedTracks.first {
                playLocally(first, in: displayedTracks)
            }
            updateNowPlayingInfo()
        case .remoteServer:
            Task {
                do {
                    try await client.remoteToggle()
                    await refreshRemoteState()
                } catch {
                    showToast("Remote toggle failed: \(error.localizedDescription)", isError: true)
                }
            }
        }
    }

    func nextTrack() {
        switch playbackTarget {
        case .localMac:
            advanceLocalTrack(manual: true)
        case .remoteServer:
            Task {
                try? await client.remoteNext()
                await refreshRemoteState()
            }
        }
    }

    func previousTrack() {
        switch playbackTarget {
        case .localMac:
            if playbackProgress.seconds > 3 {
                seek(toSeconds: 0)
                return
            }
            guard !localQueue.isEmpty, let idx = localQueueIndex else { return }
            let prev = idx > 0 ? idx - 1 : (localRepeatMode == .all ? localQueue.count - 1 : 0)
            loadAndPlayLocalIndex(prev)
        case .remoteServer:
            Task {
                try? await client.remotePrevious()
                await refreshRemoteState()
            }
        }
    }

    func seek(toSeconds seconds: Double) {
        switch playbackTarget {
        case .localMac:
            let clamped = max(0, min(seconds, max(playbackProgress.duration, 0.1)))
            player.seek(to: CMTime(seconds: clamped, preferredTimescale: 600))
            playbackProgress.seconds = clamped
            updateNowPlayingInfo()
        case .remoteServer:
            Task {
                try? await client.remoteSeek(positionMs: Int(seconds * 1000))
                await refreshRemoteState()
            }
        }
    }

    func toggleShuffle() {
        switch playbackTarget {
        case .localMac:
            localShuffle.toggle()
        case .remoteServer:
            let next = !(remotePlayerState?.shuffle ?? false)
            Task {
                try? await client.remoteSetShuffle(next)
                await refreshRemoteState()
            }
        }
    }

    func cycleRepeatMode() {
        switch playbackTarget {
        case .localMac:
            localRepeatMode = localRepeatMode.next
        case .remoteServer:
            let current = RepeatMode(rawValue: remotePlayerState?.repeatMode ?? "off") ?? .off
            let next = current.next
            Task {
                try? await client.remoteSetRepeat(next)
                await refreshRemoteState()
            }
        }
    }

    func setVolume(_ value: Double) {
        let clamped = max(0, min(1, value))
        switch playbackTarget {
        case .localMac:
            localVolume = clamped
        case .remoteServer:
            Task {
                try? await client.remoteSetVolume(Int((clamped * 100).rounded()))
                await refreshRemoteState()
            }
        }
    }

    // MARK: - Local AVPlayer Internals

    func playLocally(_ track: Track, in context: [Track]) {
        playbackTarget = .localMac
        let queue = context.isEmpty ? [track] : context
        localQueue = queue
        if let idx = queue.firstIndex(where: { $0.id == track.id }) {
            loadAndPlayLocalIndex(idx)
        } else {
            localQueue.insert(track, at: 0)
            loadAndPlayLocalIndex(0)
        }
    }

    private func loadAndPlayLocalIndex(_ index: Int) {
        guard localQueue.indices.contains(index) else { return }
        localQueueIndex = index
        let track = localQueue[index]
        localPlaybackError = nil
        playbackProgress.seconds = 0
        playbackProgress.duration = Double(track.lengthMs) / 1000.0

        guard let url = proxy.playableURL(for: track) else {
            localPlaybackError = "Unable to construct stream URL for \(track.displayTitle)"
            showToast(localPlaybackError!, isError: true)
            return
        }

        if let endObs = endObserver {
            NotificationCenter.default.removeObserver(endObs)
            endObserver = nil
        }
        statusObserver?.invalidate()

        let item = AVPlayerItem(url: url)
        player.replaceCurrentItem(with: item)

        statusObserver = item.observe(\.status, options: [.new]) { [weak self] item, _ in
            Task { @MainActor in
                guard let self else { return }
                if item.status == .failed {
                    let msg = item.error?.localizedDescription ?? "Unknown playback error"
                    self.localPlaybackError = msg
                    self.localIsPlaying = false
                    self.showToast("Playback failed: \(msg)", isError: true)
                } else if item.status == .readyToPlay {
                    let dur = item.duration.seconds
                    if dur.isFinite && dur > 0 {
                        self.playbackProgress.duration = dur
                    }
                    self.updateNowPlayingInfo()
                }
            }
        }

        endObserver = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime,
            object: item,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.advanceLocalTrack(manual: false)
            }
        }

        player.play()
        localIsPlaying = true
        updateNowPlayingInfo()
    }

    private func advanceLocalTrack(manual: Bool) {
        guard !localQueue.isEmpty, let idx = localQueueIndex else {
            localIsPlaying = false
            return
        }
        if !manual && localRepeatMode == .single {
            seek(toSeconds: 0)
            player.play()
            localIsPlaying = true
            return
        }
        if localShuffle && localQueue.count > 1 {
            var next = idx
            while next == idx {
                next = Int.random(in: 0..<localQueue.count)
            }
            loadAndPlayLocalIndex(next)
            return
        }
        let next = idx + 1
        if next < localQueue.count {
            loadAndPlayLocalIndex(next)
        } else if localRepeatMode == .all {
            loadAndPlayLocalIndex(0)
        } else {
            player.pause()
            localIsPlaying = false
            updateNowPlayingInfo()
        }
    }

    private func setupPlayerObservers() {
        let interval = CMTime(seconds: 0.5, preferredTimescale: 600)
        timeObserver = player.addPeriodicTimeObserver(forInterval: interval, queue: .main) { [weak self] time in
            Task { @MainActor in
                guard let self, self.localIsPlaying else { return }
                let sec = time.seconds
                if sec.isFinite && sec >= 0 && abs(sec - self.playbackProgress.seconds) >= 0.25 {
                    self.playbackProgress.seconds = sec
                }
                if let dur = self.player.currentItem?.duration.seconds,
                   dur.isFinite && dur > 0 && abs(dur - self.playbackProgress.duration) >= 0.25 {
                    self.playbackProgress.duration = dur
                }
            }
        }
    }

    private func setupRemoteMediaKeys() {
        let center = MPRemoteCommandCenter.shared()
        center.playCommand.addTarget { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                if self.playbackTarget == .localMac {
                    self.player.play()
                    self.localIsPlaying = true
                } else {
                    try? await self.client.remotePlay()
                }
                self.updateNowPlayingInfo()
            }
            return .success
        }
        center.pauseCommand.addTarget { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                if self.playbackTarget == .localMac {
                    self.player.pause()
                    self.localIsPlaying = false
                } else {
                    try? await self.client.remotePause()
                }
                self.updateNowPlayingInfo()
            }
            return .success
        }
        center.togglePlayPauseCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.togglePlayPause() }
            return .success
        }
        center.nextTrackCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.nextTrack() }
            return .success
        }
        center.previousTrackCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.previousTrack() }
            return .success
        }
    }

    private func updateNowPlayingInfo() {
        var info: [String: Any] = [:]
        if let track = currentLocalTrack {
            info[MPMediaItemPropertyTitle] = track.displayTitle
            info[MPMediaItemPropertyArtist] = track.artist
            info[MPMediaItemPropertyAlbumTitle] = track.album
            info[MPMediaItemPropertyPlaybackDuration] = playbackProgress.duration
            info[MPNowPlayingInfoPropertyElapsedPlaybackTime] = playbackProgress.seconds
            info[MPNowPlayingInfoPropertyPlaybackRate] = localIsPlaying ? 1.0 : 0.0
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info.isEmpty ? nil : info
    }

    // MARK: - Remote Server Actions

    func startRemotePolling() {
        remotePollTask?.cancel()
        remotePollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { break }
                await self.refreshRemoteState()
                try? await Task.sleep(nanoseconds: 1_500_000_000)
            }
        }
    }

    func stopRemotePolling() {
        remotePollTask?.cancel()
        remotePollTask = nil
    }

    func refreshRemoteState() async {
        guard isConnected else { return }
        do {
            async let p = client.fetchPlayerState()
            async let q = client.fetchQueue()
            async let o = client.fetchOutputs()
            let (playerState, queueResp, outputs) = try await (p, q, o)
            if remotePlayerState != playerState {
                remotePlayerState = playerState
            }
            if remoteQueue != queueResp.items {
                remoteQueue = queueResp.items
            }
            if remoteOutputs != outputs {
                remoteOutputs = outputs
            }
        } catch {
            // Keep UI quiet during background polling
        }
    }

    func playOnServer(_ tracks: [Track], context: [Track]? = nil, clicked: Track? = nil) async {
        let queueSource: [Track]
        if let ctx = context, let clicked, let startIdx = ctx.firstIndex(where: { $0.id == clicked.id }) {
            queueSource = Array(ctx[startIdx...])
        } else {
            queueSource = tracks
        }
        let limited = Array(queueSource.prefix(200))
        do {
            try await client.remoteAddToQueue(uris: limited.map(\.uri), clear: true, startPlayback: true)
            playbackTarget = .remoteServer
            await refreshRemoteState()
            showToast("Playing on \(serverDisplayName)")
        } catch {
            showToast("Remote play failed: \(error.localizedDescription)", isError: true)
        }
    }

    func addToServerQueue(_ tracks: [Track], start: Bool = false) async {
        guard !tracks.isEmpty else { return }
        do {
            try await client.remoteAddToQueue(uris: tracks.map(\.uri), clear: false, startPlayback: start)
            await refreshRemoteState()
            showToast("Added \(tracks.count) track(s) to server queue")
        } catch {
            showToast("Queue failed: \(error.localizedDescription)", isError: true)
        }
    }

    func playRemoteQueueItem(_ item: QueueItem) async {
        do {
            try await client.remotePlayQueueItem(id: item.id)
            playbackTarget = .remoteServer
            await refreshRemoteState()
        } catch {
            showToast("Failed to play queue item: \(error.localizedDescription)", isError: true)
        }
    }

    func removeRemoteQueueItem(_ item: QueueItem) async {
        do {
            try await client.remoteRemoveQueueItem(id: item.id)
            await refreshRemoteState()
        } catch {
            showToast("Remove failed: \(error.localizedDescription)", isError: true)
        }
    }

    func clearRemoteQueue() async {
        do {
            try await client.remoteClearQueue()
            await refreshRemoteState()
            showToast("Server queue cleared")
        } catch {
            showToast("Clear queue failed: \(error.localizedDescription)", isError: true)
        }
    }

    func toggleRemoteOutput(_ output: AudioOutput) async {
        var ids = remoteOutputs.filter(\.selected).map(\.id)
        if output.selected {
            ids.removeAll { $0 == output.id }
        } else {
            ids.append(output.id)
        }
        do {
            try await client.remoteSetOutputs(selectedIds: ids)
            await refreshRemoteState()
        } catch {
            showToast("Output switch failed: \(error.localizedDescription)", isError: true)
        }
    }

    func saveRemoteQueueAsLocalPlaylist(name: String) {
        let converted = remoteQueue.compactMap { $0.toTrackFallback() }
        guard !converted.isEmpty else {
            showToast("Server queue is empty", isError: true)
            return
        }
        createLocalPlaylist(name: name, tracks: converted)
    }

    func saveRemoteQueueAsServerPlaylist(name: String) async {
        do {
            try await client.remoteSaveQueueAsPlaylist(name: name)
            remotePlaylists = try await client.fetchPlaylists()
            showToast("Saved server playlist '\(name)'")
        } catch {
            showToast(error.localizedDescription, isError: true)
        }
    }

    // MARK: - Local Playlist CRUD & Export

    @discardableResult
    func createLocalPlaylist(name: String, tracks: [Track] = []) -> LocalPlaylist {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let pl = LocalPlaylist(name: trimmed.isEmpty ? "New Playlist" : trimmed, tracks: tracks)
        localPlaylists.append(pl)
        playlistStore.save(localPlaylists)
        showToast("Created local playlist '\(pl.name)'")
        return pl
    }

    func createRemotePlaylist(name: String, tracks: [Track]) async {
        do {
            try await client.remoteCreatePlaylistFromTracks(name: name, tracks: tracks)
            remotePlaylists = try await client.fetchPlaylists()
            showToast("Created remote playlist '\(name)' on \(serverDisplayName)")
        } catch {
            showToast(error.localizedDescription, isError: true)
        }
    }

    func renameLocalPlaylist(id: UUID, to newName: String) {
        guard let idx = localPlaylists.firstIndex(where: { $0.id == id }) else { return }
        let trimmed = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        localPlaylists[idx].name = trimmed
        localPlaylists[idx].updatedAt = Date()
        playlistStore.save(localPlaylists)
    }

    func deleteLocalPlaylist(id: UUID) {
        localPlaylists.removeAll { $0.id == id }
        playlistStore.save(localPlaylists)
        if case .localPlaylist(let activeId) = selection, activeId == id {
            selection = .allTracks
        }
    }

    func addTracks(_ tracks: [Track], toLocalPlaylist playlistId: UUID) {
        guard let idx = localPlaylists.firstIndex(where: { $0.id == playlistId }) else { return }
        let existingIds = Set(localPlaylists[idx].tracks.map(\.id))
        let toAdd = tracks.filter { !existingIds.contains($0.id) }
        guard !toAdd.isEmpty else {
            showToast("Already in '\(localPlaylists[idx].name)'")
            return
        }
        localPlaylists[idx].tracks.append(contentsOf: toAdd)
        localPlaylists[idx].updatedAt = Date()
        playlistStore.save(localPlaylists)
        showToast("Added \(toAdd.count) track(s) to '\(localPlaylists[idx].name)'")
    }

    func removeTrack(trackId: Int, fromLocalPlaylist playlistId: UUID) {
        guard let idx = localPlaylists.firstIndex(where: { $0.id == playlistId }) else { return }
        localPlaylists[idx].tracks.removeAll { $0.id == trackId }
        localPlaylists[idx].updatedAt = Date()
        playlistStore.save(localPlaylists)
    }

    func moveTracksInLocalPlaylist(playlistId: UUID, from offsets: IndexSet, to destination: Int) {
        guard let idx = localPlaylists.firstIndex(where: { $0.id == playlistId }) else { return }
        localPlaylists[idx].tracks.move(fromOffsets: offsets, toOffset: destination)
        localPlaylists[idx].updatedAt = Date()
        playlistStore.save(localPlaylists)
    }

    func promptNewPlaylist(with tracks: [Track] = []) {
        pendingTracksForNewPlaylist = tracks
        showingCreatePlaylist = true
    }

    func exportM3U(for playlist: LocalPlaylist, serverPaths: Bool) {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "m3u") ?? .plainText]
        panel.nameFieldStringValue = "\(playlist.name).m3u"
        panel.title = serverPaths ? "Export M3U (OwnTone Server Paths)" : "Export M3U (Stream URLs)"
        guard panel.runModal() == .OK, let url = panel.url else { return }

        let content = playlistStore.generateM3U(
            for: playlist,
            mode: serverPaths ? .serverPaths : .streamURLs(serverConfig)
        )
        do {
            try content.write(to: url, atomically: true, encoding: .utf8)
            showToast("Exported \(url.lastPathComponent)")
        } catch {
            showToast("Export failed: \(error.localizedDescription)", isError: true)
        }
    }

    func saveRemotePlaylistLocally(_ playlist: RemotePlaylist) async {
        do {
            let tracks = try await client.fetchPlaylistTracks(id: playlist.id)
            createLocalPlaylist(name: playlist.name, tracks: tracks)
        } catch {
            showToast("Failed to copy playlist: \(error.localizedDescription)", isError: true)
        }
    }

    func copyStreamURL(for track: Track) {
        let urlString: String?
        if track.isRemoteURLStream {
            urlString = track.path
        } else {
            urlString = serverConfig.daapStreamURL(for: track)?.absoluteString
        }
        guard let urlString else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(urlString, forType: .string)
        showToast("Copied stream URL")
    }

    // MARK: - Helpers

    var displayedTracks: [Track] {
        if !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return searchResults
        }
        switch selection {
        case .allTracks: return allTracks
        case .artists: return artistTracks
        case .albums: return albumTracks
        case .remotePlaylist: return selectedRemotePlaylistTracks
        case .localPlaylist(let id):
            return localPlaylists.first(where: { $0.id == id })?.tracks ?? []
        case .serverQueue: return []
        }
    }

    func showToast(_ text: String, isError: Bool = false) {
        toastTask?.cancel()
        toast = ToastMessage(text: text, isError: isError)
        toastTask = Task {
            try? await Task.sleep(nanoseconds: isError ? 4_500_000_000 : 2_600_000_000)
            if !Task.isCancelled {
                toast = nil
            }
        }
    }
}
