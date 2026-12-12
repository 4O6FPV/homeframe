import SwiftUI

/// The board. As a room's screen: edge to edge, the waiting face when the
/// server will not answer, and black when the server turns the screen off. As
/// someone's own app: inside the safe area, under the status bar, like any app.
struct RoomScreen: View {
    @ObservedObject var room: RoomModel
    /// The personal board's menu asked for the app's settings.
    var openSettings: () -> Void = {}

    private var kiosk: Bool { room.use == .room }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            board
                // The board, not the keyboard, decides what moves when someone types.
                .ignoresSafeArea(.keyboard)
                // A room's screen runs to the bottom edge; the notch and the
                // rounded corners of a newer phone are still kept clear.
                .ignoresSafeArea(.container, edges: kiosk ? .bottom : [])
        }
    }

    private var board: some View {
        ZStack {
            BoardWebView(
                url: room.pageURL, reloads: room.reloads, use: room.use, servers: room.servers,
                onLoaded: { room.pageLoaded() }, onFailed: { room.pageFailed() },
                onTouch: { point in room.touch(x: point.x, y: point.y) },
                onSettings: openSettings, page: room.features?.page)
            if let voice = room.features?.voice {
                // The voice satellite's microphone button, while the server has it on.
                VoiceButton(voice: voice)
            }
            if !kiosk, !room.offline {
                // Someone's own app: quick add, without leaving the board.
                QuickAddButton()
            }
            if room.offline {
                WaitingFace(retry: { room.retryNow() }, settings: kiosk ? nil : openSettings)
                    .cover(room: room)
                    .transition(.opacity)
            }
            if room.blackout {
                // "Off": the backlight is not ours to cut, so black at the lowest
                // brightness. The tap that wakes it presses nothing under it.
                Color.black
                    .cover(room: room)
                    .accessibilityHidden(true)
            }
            if let alarms = room.features?.alarms {
                // The app's own ring, when the board cannot ring the alarm itself.
                AlarmRingingView(alarms: alarms)
            }
            if let remote = room.features?.remote {
                // An admin is looking at this screen: said on the glass, over everything.
                RemoteViewNotice(remote: remote)
            }
        }
        .animation(.easeInOut(duration: 0.3), value: room.offline)
    }
}

private extension View {
    /// Over the board: takes the taps itself, and still counts the corner's.
    func cover(room: RoomModel) -> some View {
        frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .overlay(TapCatcher { point in room.touch(x: point.x, y: point.y) })
    }
}

/// Where a finger went down on a cover, in the cover's own points (the same
/// corner the web view under it measures from). UIKit's, so iOS 15 has it.
private struct TapCatcher: UIViewRepresentable {
    let onTap: (CGPoint) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onTap) }

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.backgroundColor = .clear
        let taps = TouchObserver(target: context.coordinator, action: #selector(Coordinator.touched(_:)))
        view.addGestureRecognizer(taps)
        return view
    }

    func updateUIView(_ view: UIView, context: Context) { context.coordinator.onTap = onTap }

    final class Coordinator: NSObject {
        var onTap: (CGPoint) -> Void
        init(_ onTap: @escaping (CGPoint) -> Void) { self.onTap = onTap }

        @objc func touched(_ recognizer: TouchObserver) {
            guard recognizer.state == .began, let point = recognizer.began else { return }
            onTap(point)
        }
    }
}

/// The waiting face, in the board's dark look: the device's own clock, a calm
/// line, and a way to try now. Dim, for a dark room.
struct WaitingFace: View {
    let retry: () -> Void
    /// Someone's own app: the way to its settings while its board cannot say "App settings".
    var settings: (() -> Void)?

    var body: some View {
        ZStack {
            Theme.rest.ignoresSafeArea()
            VStack(spacing: 20) {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    Text(context.date, format: .dateTime.hour().minute())
                        .font(.system(size: 120, weight: .light, design: .rounded))
                        .monospacedDigit()
                        .foregroundStyle(Theme.ink.opacity(0.85))
                        .minimumScaleFactor(0.4)
                        .lineLimit(1)
                }
                Text(L10n.offlineMessage)
                    .font(.title3)
                    .foregroundStyle(Theme.dim)
                    .multilineTextAlignment(.center)
                Button(L10n.offlineRetry, action: retry)
                    .buttonStyle(QuietButtonStyle())
                    .padding(.top, 12)
                if let settings {
                    Button(L10n.settingsOpen, action: settings)
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.dim)
                        .frame(minHeight: 44)
                }
            }
            .padding(Theme.margin)
        }
    }
}

/// The server refused this device's key.
struct RemovedScreen: View {
    let pairAgain: () -> Void
    let tryAgain: () -> Void

    var body: some View {
        ZStack {
            Theme.paper.ignoresSafeArea()
            VStack(spacing: 16) {
                Text(L10n.removedTitle)
                    .font(.largeTitle.weight(.semibold))
                    .foregroundStyle(Theme.ink)
                    .multilineTextAlignment(.center)
                    .minimumScaleFactor(0.6)
                Text(L10n.removedMessage)
                    .font(.title3)
                    .foregroundStyle(Theme.dim)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 520)
                HStack(spacing: 12) {
                    Button(L10n.removedRetry, action: tryAgain).buttonStyle(QuietButtonStyle())
                    Button(L10n.removedPair, action: pairAgain).buttonStyle(PrimaryButtonStyle())
                }
                .padding(.top, 12)
            }
            .padding(Theme.margin)
        }
    }
}
