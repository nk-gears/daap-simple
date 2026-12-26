import SwiftUI

struct ContentView: View {
    @EnvironmentObject var appState: AppState

    var body: some View {
        VStack(spacing: 0) {
            if #available(macOS 13.0, *) {
                NavigationSplitView {
                    SidebarView()
                        .navigationSplitViewColumnWidth(min: 210, ideal: 245, max: 320)
                } detail: {
                    MainContentView()
                }
            } else {
                NavigationView {
                    SidebarView()
                        .frame(minWidth: 210, idealWidth: 245, maxWidth: 320)
                    MainContentView()
                }
                .navigationViewStyle(.columns)
            }

            Divider()

            NowPlayingBar()
        }
        .searchable(text: $appState.searchText, placement: .toolbar, prompt: "Search tracks, artists, albums...")
        .toolbar {
            ToolbarItem(placement: .principal) {
                Picker("Playback Target", selection: $appState.playbackTarget) {
                    ForEach(PlaybackTarget.allCases) { target in
                        Label(target == .remoteServer ? appState.serverDisplayName : target.label, systemImage: target.systemImage)
                            .tag(target)
                    }
                }
                .pickerStyle(.segmented)
                .help("Play on this Mac or control the OwnTone server outputs")
            }

            ToolbarItemGroup(placement: .primaryAction) {
                Button {
                    Task { await appState.refreshLibrary() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                }
                .help("Refresh library from server")

                Button {
                    appState.showingSettings = true
                } label: {
                    Image(systemName: "server.rack")
                }
                .help("Server settings (\(appState.serverConfig.host):\(appState.serverConfig.port))")
            }
        }
        .overlay(alignment: .top) {
            if let toast = appState.toast {
                ToastBanner(message: toast)
                    .padding(.top, 12)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.spring(response: 0.25, dampingFraction: 0.85), value: appState.toast)
        .sheet(isPresented: $appState.showingSettings) {
            SettingsSheet()
                .environmentObject(appState)
        }
        .sheet(isPresented: $appState.showingCreatePlaylist) {
            CreatePlaylistSheet()
                .environmentObject(appState)
        }
        .sheet(item: $appState.renamingLocalPlaylist) { playlist in
            RenamePlaylistSheet(playlist: playlist)
                .environmentObject(appState)
        }
    }
}

private struct ToastBanner: View {
    let message: ToastMessage

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: message.isError ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                .foregroundStyle(message.isError ? .red : .green)
            Text(message.text)
                .font(.callout.weight(.medium))
                .lineLimit(2)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(.ultraThickMaterial, in: Capsule())
        .overlay(
            Capsule().strokeBorder(Color.primary.opacity(0.1), lineWidth: 0.5)
        )
        .shadow(color: .black.opacity(0.15), radius: 8, y: 3)
    }
}
