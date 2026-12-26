import SwiftUI

struct SidebarView: View {
    @EnvironmentObject var appState: AppState

    var body: some View {
        List(selection: Binding<SidebarSection?>(
            get: { appState.selection },
            set: { newVal in
                if let newVal { appState.selection = newVal }
            }
        )) {
            Section {
                serverStatusRow
            }

            Section("Library") {
                Label("All Tracks", systemImage: "music.note.list")
                    .badge(appState.libraryStats?.songs ?? 0)
                    .tag(SidebarSection.allTracks)

                Label("Artists", systemImage: "music.mic")
                    .badge(appState.libraryStats?.artists ?? 0)
                    .tag(SidebarSection.artists)

                Label("Albums", systemImage: "square.stack")
                    .badge(appState.libraryStats?.albums ?? 0)
                    .tag(SidebarSection.albums)

                Label("Server Queue", systemImage: "list.bullet.rectangle")
                    .badge(appState.remoteQueue.count)
                    .tag(SidebarSection.serverQueue)
            }

            Section("Server Playlists") {
                if appState.remotePlaylists.isEmpty {
                    Text(appState.isConnected ? "No playlists" : "Disconnected")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(appState.remotePlaylists) { pl in
                        HStack {
                            Label(
                                pl.name,
                                systemImage: pl.smartPlaylist ? "gearshape.fill" : "music.note.list"
                            )
                            Spacer()
                            if pl.itemCount > 0 {
                                Text("\(pl.itemCount)")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .tag(SidebarSection.remotePlaylist(pl.id))
                        .contextMenu {
                            Button("Copy to Local Playlist") {
                                Task { await appState.saveRemotePlaylistLocally(pl) }
                            }
                            Button("Queue on Server") {
                                Task {
                                    do {
                                        let tracks = try await fetchAndQueue(pl)
                                        appState.showToast("Queued \(tracks) track(s) from '\(pl.name)'")
                                    } catch {
                                        appState.showToast(error.localizedDescription, isError: true)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Section {
                if appState.localPlaylists.isEmpty {
                    Button {
                        appState.promptNewPlaylist()
                    } label: {
                        Label("Create Local Playlist…", systemImage: "plus.circle")
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                } else {
                    ForEach(appState.localPlaylists) { pl in
                        HStack {
                            Label(pl.name, systemImage: "list.star")
                            Spacer()
                            Text("\(pl.tracks.count)")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                        .tag(SidebarSection.localPlaylist(pl.id))
                        .contextMenu {
                            Button("Play All") {
                                appState.playTracks(pl.tracks)
                            }
                            Button("Shuffle Play") {
                                appState.playTracks(pl.tracks, shuffle: true)
                            }
                            Divider()
                            Button("Rename…") {
                                appState.renamingLocalPlaylist = pl
                            }
                            Menu("Export M3U") {
                                Button("Server Paths (for OwnTone /music)") {
                                    appState.exportM3U(for: pl, serverPaths: true)
                                }
                                Button("HTTP Stream URLs") {
                                    appState.exportM3U(for: pl, serverPaths: false)
                                }
                            }
                            if appState.canModifyRemotePlaylists {
                                Button("Save to OwnTone Server") {
                                    Task { await appState.createRemotePlaylist(name: pl.name, tracks: pl.tracks) }
                                }
                            }
                            Divider()
                            Button("Delete", role: .destructive) {
                                appState.deleteLocalPlaylist(id: pl.id)
                            }
                        }
                    }
                }
            } header: {
                HStack {
                    Text("Local Playlists")
                    Spacer()
                    Button {
                        appState.promptNewPlaylist()
                    } label: {
                        Image(systemName: "plus")
                            .font(.caption.weight(.semibold))
                    }
                    .buttonStyle(.plain)
                    .help("New playlist")
                }
            }
        }
        .listStyle(.sidebar)
    }

    private var serverStatusRow: some View {
        Button {
            appState.showingSettings = true
        } label: {
            HStack(spacing: 8) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 8, height: 8)
                VStack(alignment: .leading, spacing: 1) {
                    Text(appState.serverDisplayName)
                        .font(.headline)
                        .lineLimit(1)
                    Text(statusSubtitle)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                Spacer()
            }
            .padding(.vertical, 2)
        }
        .buttonStyle(.plain)
    }

    private var statusColor: Color {
        if appState.isConnecting { return .orange }
        return appState.isConnected ? .green : .red
    }

    private var statusSubtitle: String {
        if appState.isConnecting { return "Connecting…" }
        if appState.isConnected {
            let v = appState.ownToneConfig?.version ?? ""
            return "\(appState.serverConfig.host) · OwnTone \(v)"
        }
        return "Disconnected — click to configure"
    }

    private func fetchAndQueue(_ pl: RemotePlaylist) async throws -> Int {
        let client = OwnToneClient(config: appState.serverConfig)
        let tracks = try await client.fetchPlaylistTracks(id: pl.id)
        await appState.addToServerQueue(tracks)
        return tracks.count
    }
}
