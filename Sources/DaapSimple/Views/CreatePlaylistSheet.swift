import SwiftUI

struct CreatePlaylistSheet: View {
    @EnvironmentObject var appState: AppState
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var saveRemotely = false
    @State private var isWorking = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("New Playlist")
                .font(.title3.weight(.semibold))

            TextField("Playlist name", text: $name)
                .textFieldStyle(.roundedBorder)

            if !appState.pendingTracksForNewPlaylist.isEmpty {
                Text("Will include \(appState.pendingTracksForNewPlaylist.count) track(s).")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Picker("Location", selection: $saveRemotely) {
                Text("Local (saved on this Mac, editable + M3U export)").tag(false)
                Text("Remote (on \(appState.serverDisplayName) OwnTone server)").tag(true)
            }
            .pickerStyle(.radioGroup)

            if saveRemotely && !appState.canModifyRemotePlaylists {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .foregroundStyle(.orange)
                    Text("Your OwnTone server currently has `allow_modifying_stored_playlists = false`. Remote creation will fail until enabled in `owntone.conf`. Use Local + Export M3U meanwhile.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button(isWorking ? "Creating…" : "Create") {
                    create()
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.defaultAction)
                .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isWorking)
            }
        }
        .padding(20)
        .frame(width: 420)
    }

    private func create() {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let tracks = appState.pendingTracksForNewPlaylist
        if saveRemotely {
            isWorking = true
            Task {
                await appState.createRemotePlaylist(name: trimmed, tracks: tracks)
                isWorking = false
                appState.pendingTracksForNewPlaylist = []
                dismiss()
            }
        } else {
            let pl = appState.createLocalPlaylist(name: trimmed, tracks: tracks)
            appState.selection = .localPlaylist(pl.id)
            appState.pendingTracksForNewPlaylist = []
            dismiss()
        }
    }
}

struct RenamePlaylistSheet: View {
    @EnvironmentObject var appState: AppState
    @Environment(\.dismiss) private var dismiss

    let playlist: LocalPlaylist
    @State private var name = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Rename Playlist")
                .font(.title3.weight(.semibold))

            TextField("Playlist name", text: $name)
                .textFieldStyle(.roundedBorder)

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button("Save") {
                    appState.renameLocalPlaylist(id: playlist.id, to: name)
                    dismiss()
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.defaultAction)
                .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 340)
        .onAppear {
            name = playlist.name
        }
    }
}
