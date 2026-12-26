import SwiftUI

struct SettingsSheet: View {
    @EnvironmentObject var appState: AppState
    @Environment(\.dismiss) private var dismiss

    @State private var host = ""
    @State private var portText = "3689"
    @State private var password = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Label("OwnTone / DAAP Server", systemImage: "server.rack")
                    .font(.title3.weight(.semibold))
                Spacer()
                Button("Done") { dismiss() }
                    .keyboardShortcut(.cancelAction)
            }

            Form {
                TextField("Host / IP Address", text: $host)
                    .textFieldStyle(.roundedBorder)
                TextField("Port (default 3689)", text: $portText)
                    .textFieldStyle(.roundedBorder)
                SecureField("Password (optional)", text: $password)
                    .textFieldStyle(.roundedBorder)
            }
            .groupedFormStyleIfAvailable()

            if let cfg = appState.ownToneConfig, let stats = appState.libraryStats {
                GroupBox("Connected Server Info") {
                    VStack(alignment: .leading, spacing: 6) {
                        infoRow("Library Name", cfg.libraryName)
                        infoRow("Server Version", "OwnTone \(cfg.version)")
                        infoRow("Songs / Artists / Albums", "\(stats.songs) / \(stats.artists) / \(stats.albums)")
                        if let size = stats.fileSize {
                            infoRow("Library Size", formatBytes(size))
                        }
                        infoRow(
                            "Remote Playlist Editing",
                            cfg.allowModifyingStoredPlaylists ? "Enabled" : "Disabled (read-only)"
                        )
                    }
                    .padding(.vertical, 4)
                }

                if !cfg.allowModifyingStoredPlaylists {
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: "info.circle.fill")
                            .foregroundStyle(.blue)
                        Text("To create/edit playlists directly on the server, set `allow_modifying_stored_playlists = true` and `default_playlist_directory` in OwnTone's `owntone.conf`. Local playlists and M3U export always work.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }

            if let err = appState.connectionError {
                Text(err)
                    .font(.caption)
                    .foregroundStyle(.red)
            }

            HStack {
                Button("Trigger Server Rescan") {
                    Task { await appState.triggerServerRescan() }
                }
                .disabled(!appState.isConnected)

                Spacer()

                Button("Connect") {
                    let port = Int(portText.trimmingCharacters(in: .whitespaces)) ?? 3689
                    appState.serverConfig = ServerConfig(
                        host: host.trimmingCharacters(in: .whitespacesAndNewlines),
                        port: port,
                        password: password
                    )
                    Task {
                        await appState.connectAndLoad()
                        if appState.isConnected {
                            dismiss()
                        }
                    }
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 460)
        .onAppear {
            host = appState.serverConfig.host
            portText = "\(appState.serverConfig.port)"
            password = appState.serverConfig.password
        }
    }

    private func infoRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
                .foregroundStyle(.secondary)
            Spacer()
            Text(value)
                .fontWeight(.medium)
        }
        .font(.callout)
    }
}
