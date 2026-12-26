import AppKit
import SwiftUI

@main
struct DaapSimpleApp: App {
    @StateObject private var appState = AppState()

    init() {
        URLCache.shared = URLCache(
            memoryCapacity: 8 * 1024 * 1024,
            diskCapacity: 32 * 1024 * 1024
        )
        NSApplication.shared.setActivationPolicy(.regular)
        NSApplication.shared.activate(ignoringOtherApps: true)
    }

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(appState)
                .frame(minWidth: 960, minHeight: 620)
        }
        .windowStyle(.titleBar)
        .windowToolbarStyle(.unified)
        .commands {
            CommandMenu("Playback") {
                Button("Play / Pause") {
                    appState.togglePlayPause()
                }
                .keyboardShortcut(.space, modifiers: [.command])

                Button("Next Track") {
                    appState.nextTrack()
                }
                .keyboardShortcut(.rightArrow, modifiers: [.command])

                Button("Previous Track") {
                    appState.previousTrack()
                }
                .keyboardShortcut(.leftArrow, modifiers: [.command])

                Divider()

                Button("New Playlist...") {
                    appState.promptNewPlaylist()
                }
                .keyboardShortcut("n", modifiers: [.command])

                Button("Server Settings...") {
                    appState.showingSettings = true
                }
                .keyboardShortcut(",", modifiers: [.command])
            }
        }
    }
}
