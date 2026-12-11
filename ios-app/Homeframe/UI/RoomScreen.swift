import SwiftUI

/// A room's screen: the board edge to edge, the waiting face when the server
/// will not answer, and black when the server turns the screen off.
struct RoomScreen: View {
    let room: RoomModel

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                Color.black
                BoardWebView(
                    url: room.pageURL, reloads: room.reloads,
                    onLoaded: { room.pageLoaded() }, onFailed: { room.pageFailed() },
                    onTouch: { point in room.touch(x: point.x, y: point.y) })
                if room.offline {
                    WaitingFace(retry: { room.retryNow() })
                        .cover(room: room)
                        .transition(.opacity)
                }
                if room.blackout {
                    // "Off": an iPad's backlight is not ours to cut, so black at the
                    // lowest brightness. The tap that wakes it presses nothing under it.
                    Color.black
                        .cover(room: room)
                        .accessibilityHidden(true)
                }
            }
            .frame(width: proxy.size.width, height: proxy.size.height)
            .animation(.easeInOut(duration: 0.3), value: room.offline)
        }
        .ignoresSafeArea()
    }
}

private extension View {
    /// Over the board: takes the taps itself, and still counts the corner's.
    func cover(room: RoomModel) -> some View {
        frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(SpatialTapGesture(coordinateSpace: .global).onEnded { tap in
                room.touch(x: tap.location.x, y: tap.location.y)
            })
    }
}

/// The waiting face, in the board's dark look: the iPad's own clock, a calm
/// line, and a way to try now. Dim, for a dark room.
struct WaitingFace: View {
    let retry: () -> Void

    var body: some View {
        ZStack {
            Theme.rest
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
            }
            .padding(40)
        }
    }
}

/// The server refused this iPad's key.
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
            .padding(40)
        }
    }
}
