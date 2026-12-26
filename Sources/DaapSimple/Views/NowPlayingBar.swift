import SwiftUI

struct NowPlayingBar: View {
    @EnvironmentObject var appState: AppState
    @State private var showingOutputsPopover = false

    private var isLocal: Bool { appState.playbackTarget == .localMac }

    private var currentTitle: String {
        if isLocal {
            return appState.currentLocalTrack?.displayTitle ?? "Nothing Playing"
        }
        return appState.currentRemoteQueueItem?.displayTitle ?? "Server Idle"
    }

    private var currentSubtitle: String {
        if isLocal {
            guard let t = appState.currentLocalTrack else { return "Choose a track to play on this Mac" }
            return "\(t.artist) — \(t.album)"
        }
        guard let item = appState.currentRemoteQueueItem else {
            return "Controlling \(appState.serverDisplayName)"
        }
        return "\(item.artist) — \(item.album)"
    }

    private var currentArtworkURL: URL? {
        if isLocal {
            return appState.serverConfig.resolvedArtworkURL(appState.currentLocalTrack?.artworkURL)
        }
        return appState.serverConfig.resolvedArtworkURL(appState.currentRemoteQueueItem?.artworkURL)
    }

    private var isPlaying: Bool {
        if isLocal { return appState.localIsPlaying }
        return appState.remotePlayerState?.isPlaying ?? false
    }

    private var hasTrack: Bool {
        if isLocal { return appState.currentLocalTrack != nil }
        return appState.currentRemoteQueueItem != nil
    }

    private var shuffleOn: Bool {
        if isLocal { return appState.localShuffle }
        return appState.remotePlayerState?.shuffle ?? false
    }

    private var repeatMode: RepeatMode {
        if isLocal { return appState.localRepeatMode }
        return RepeatMode(rawValue: appState.remotePlayerState?.repeatMode ?? "off") ?? .off
    }

    private var volumeBinding: Binding<Double> {
        Binding(
            get: {
                if isLocal { return appState.localVolume }
                return Double(appState.remotePlayerState?.volume ?? 100) / 100.0
            },
            set: { newVal in
                appState.setVolume(newVal)
            }
        )
    }

    var body: some View {
        HStack(spacing: 16) {
            // Track info
            HStack(spacing: 10) {
                ArtworkView(url: currentArtworkURL, size: 46)
                VStack(alignment: .leading, spacing: 2) {
                    Text(currentTitle)
                        .font(.callout.weight(.semibold))
                        .lineLimit(1)
                    Text(currentSubtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .frame(width: 260, alignment: .leading)

            // Transport & Seek
            VStack(spacing: 4) {
                HStack(spacing: 18) {
                    Button {
                        appState.toggleShuffle()
                    } label: {
                        Image(systemName: "shuffle")
                            .foregroundStyle(shuffleOn ? Color.accentColor : .secondary)
                    }
                    .buttonStyle(.plain)
                    .help("Shuffle")

                    Button {
                        appState.previousTrack()
                    } label: {
                        Image(systemName: "backward.fill")
                            .font(.system(size: 14))
                    }
                    .buttonStyle(.plain)

                    Button {
                        appState.togglePlayPause()
                    } label: {
                        Image(systemName: isPlaying ? "pause.circle.fill" : "play.circle.fill")
                            .font(.system(size: 30))
                            .foregroundStyle(Color.accentColor)
                    }
                    .buttonStyle(.plain)

                    Button {
                        appState.nextTrack()
                    } label: {
                        Image(systemName: "forward.fill")
                            .font(.system(size: 14))
                    }
                    .buttonStyle(.plain)

                    Button {
                        appState.cycleRepeatMode()
                    } label: {
                        Image(systemName: repeatMode.systemImage)
                            .foregroundStyle(repeatMode == .off ? Color.secondary : Color.accentColor)
                    }
                    .buttonStyle(.plain)
                    .help("Repeat: \(repeatMode.rawValue)")
                }

                SeekBarView(
                    progress: appState.playbackProgress,
                    isLocal: isLocal,
                    remoteProgressSec: Double(appState.remotePlayerState?.itemProgressMs ?? 0) / 1000.0,
                    remoteDurationSec: max(Double(appState.remotePlayerState?.itemLengthMs ?? 0) / 1000.0, 0.1),
                    hasTrack: hasTrack
                ) { targetSec in
                    appState.seek(toSeconds: targetSec)
                }
            }
            .frame(maxWidth: .infinity)

            // Right: Target, Outputs & Volume
            HStack(spacing: 10) {
                Button {
                    showingOutputsPopover.toggle()
                } label: {
                    Image(systemName: isLocal ? "laptopcomputer" : "hifispeaker.2.fill")
                        .foregroundStyle(isLocal ? Color.secondary : Color.accentColor)
                }
                .buttonStyle(.plain)
                .help("Outputs & Playback Target")
                .popover(isPresented: $showingOutputsPopover, arrowEdge: .top) {
                    outputsPopover
                }

                Image(systemName: volumeIcon)
                    .foregroundStyle(.secondary)
                    .frame(width: 16)

                Slider(value: volumeBinding, in: 0...1)
                    .frame(width: 88)
                    .controlSize(.small)
            }
            .frame(width: 170, alignment: .trailing)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(.bar)
    }

    private var volumeIcon: String {
        let v = volumeBinding.wrappedValue
        if v <= 0.01 { return "speaker.slash.fill" }
        if v < 0.5 { return "speaker.wave.1.fill" }
        return "speaker.wave.2.fill"
    }

    private var outputsPopover: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Playback Target")
                .font(.headline)
            Picker("", selection: $appState.playbackTarget) {
                ForEach(PlaybackTarget.allCases) { target in
                    Label(target == .remoteServer ? appState.serverDisplayName : target.label, systemImage: target.systemImage)
                        .tag(target)
                }
            }
            .pickerStyle(.radioGroup)

            Divider()

            Text("\(appState.serverDisplayName) Outputs")
                .font(.subheadline.weight(.semibold))
            if appState.remoteOutputs.isEmpty {
                Text("No remote outputs found")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(appState.remoteOutputs) { output in
                    Toggle(isOn: Binding(
                        get: { output.selected },
                        set: { _ in
                            Task { await appState.toggleRemoteOutput(output) }
                        }
                    )) {
                        VStack(alignment: .leading, spacing: 0) {
                            Text(output.name)
                            Text("\(output.type) · \(output.volume)%")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .padding()
        .frame(width: 240)
    }
}

/// Isolated observer for high-frequency local playback progress ticks so only the
/// scrubber redraws instead of the entire AppState view hierarchy.
private struct SeekBarView: View {
    @ObservedObject var progress: PlaybackProgress
    let isLocal: Bool
    let remoteProgressSec: Double
    let remoteDurationSec: Double
    let hasTrack: Bool
    let onSeek: (Double) -> Void

    @State private var isDragging = false
    @State private var dragSeconds: Double = 0

    private var currentSec: Double {
        if isDragging { return dragSeconds }
        return isLocal ? progress.seconds : remoteProgressSec
    }

    private var durationSec: Double {
        return isLocal ? max(progress.duration, 0.1) : remoteDurationSec
    }

    var body: some View {
        HStack(spacing: 8) {
            Text(formatMilliseconds(Int(currentSec * 1000)))
                .font(.caption2.monospacedDigit())
                .foregroundStyle(.secondary)
                .frame(width: 42, alignment: .trailing)

            Slider(
                value: Binding(
                    get: { min(currentSec, durationSec) },
                    set: { dragSeconds = $0 }
                ),
                in: 0...durationSec,
                onEditingChanged: { editing in
                    if editing {
                        isDragging = true
                        dragSeconds = currentSec
                    } else {
                        isDragging = false
                        onSeek(dragSeconds)
                    }
                }
            )
            .disabled(!hasTrack)
            .controlSize(.small)

            Text(formatMilliseconds(Int((hasTrack ? durationSec : 0) * 1000)))
                .font(.caption2.monospacedDigit())
                .foregroundStyle(.secondary)
                .frame(width: 42, alignment: .leading)
        }
    }
}
