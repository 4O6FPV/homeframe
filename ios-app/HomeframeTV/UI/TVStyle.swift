import SwiftUI

/// The Apple TV app's look: Homeframe's dark board colors (Common/Theme.swift,
/// DESIGN-LANGUAGE.md) at sizes read from a sofa. tvOS draws on a 1920 × 1080
/// canvas; nothing a person must read is under 25 points (docs/UI-STANDARDS.md
/// asks 24 px at 1080p for a TV).
enum TVStyle {
    /// The screen's own margin: tvOS's safe area for a TV that overscans.
    static let marginX: CGFloat = 80
    static let marginY: CGFloat = 60
    static let radius: CGFloat = 26

    static func font(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight)
    }

    static let caption = font(25, .medium)
    static let body = font(30)
    static let bodyStrong = font(30, .semibold)
    static let title = font(40, .semibold)

    /// Glass over the wallpaper: dark enough for white text over any photo.
    static let glass = Color.black.opacity(0.46)
    static let glassStroke = Color.white.opacity(0.10)
    static let sub = Color.white.opacity(0.68)
    static let faint = Color.white.opacity(0.5)
}

/// A read-only card of glass: a heading in small capitals and its lines.
struct TVCard<Content: View>: View {
    var title: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let title {
                Text(title.uppercased())
                    .font(TVStyle.font(23, .semibold))
                    .kerning(1.2)
                    .foregroundStyle(TVStyle.sub)
                    .accessibilityAddTraits(.isHeader)
            }
            content
        }
        .padding(.horizontal, 30)
        .padding(.vertical, 24)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(TVStyle.glass, in: RoundedRectangle(cornerRadius: TVStyle.radius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: TVStyle.radius, style: .continuous)
            .stroke(TVStyle.glassStroke))
    }
}

/// Every button in the app: glass at rest; in focus it lifts, brightens and
/// takes a white edge, so the highlight is never told by color alone. The
/// focus engine moves it; nothing here decides where focus goes.
struct TVButtonStyle: ButtonStyle {
    var radius: CGFloat = TVStyle.radius
    /// The one filled button of a group (play/pause).
    var prominent = false
    /// Marks something that is on (a light, a room in the session).
    var active = false
    /// How much it grows under the focus: less for a row as wide as the screen.
    var grow: CGFloat = 1.07

    func makeBody(configuration: Configuration) -> some View {
        Face(configuration: configuration, radius: radius, prominent: prominent, active: active, grow: grow)
    }

    private struct Face: View {
        let configuration: Configuration
        let radius: CGFloat
        let prominent: Bool
        let active: Bool
        let grow: CGFloat
        @Environment(\.isFocused) private var focused
        @Environment(\.isEnabled) private var enabled
        @Environment(\.accessibilityReduceMotion) private var reduceMotion

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
            configuration.label
                .foregroundStyle(focused || prominent ? Theme.onAccent : Color.white)
                .background(fill, in: shape)
                .overlay(shape.stroke(focused ? Color.white : (active ? Theme.accent.opacity(0.9) : TVStyle.glassStroke),
                                      lineWidth: focused ? 4 : (active ? 3 : 1)))
                .scaleEffect(reduceMotion ? 1 : (configuration.isPressed ? 0.97 : (focused ? grow : 1)))
                .shadow(color: .black.opacity(focused ? 0.5 : 0), radius: 24, y: 14)
                .opacity(enabled ? 1 : 0.45)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: focused)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.1), value: configuration.isPressed)
        }

        private var fill: Color {
            if focused { return Color.white.opacity(0.94) }
            if prominent { return Theme.accent }
            return active ? Color.white.opacity(0.20) : Color.white.opacity(0.12)
        }
    }
}

/// A home screen tile: a symbol, a name, and what it is doing.
struct TVTile: View {
    var symbol: String
    var title: String
    var detail: String = ""
    var active = false
    var width: CGFloat = 270
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 6) {
                Image(systemName: symbol)
                    .font(.system(size: 38, weight: .regular))
                    .frame(height: 44)
                Spacer(minLength: 0)
                Text(title)
                    .font(TVStyle.font(29, .semibold))
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                if !detail.isEmpty {
                    Text(detail)
                        .font(TVStyle.font(24))
                        .opacity(0.75)
                        .lineLimit(1)
                }
            }
            .padding(22)
            .frame(width: width, height: 150, alignment: .leading)
        }
        .buttonStyle(TVButtonStyle(active: active))
        .accessibilityLabel(detail.isEmpty ? title : "\(title), \(detail)")
    }
}

/// A round transport button (previous, play, next).
struct TVRoundButton: View {
    var symbol: String
    var label: String
    var size: CGFloat = 84
    var prominent = false
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: size * 0.4, weight: .semibold))
                .frame(width: size, height: size)
        }
        .buttonStyle(TVButtonStyle(radius: size / 2, prominent: prominent))
        .accessibilityLabel(label)
    }
}

/// A pill with words ("Shuffle · Off").
struct TVPillButton: View {
    var title: String
    var symbol: String?
    var active = false
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                if let symbol { Image(systemName: symbol).font(.system(size: 28, weight: .semibold)) }
                Text(title).font(TVStyle.font(29, .semibold)).lineLimit(1)
            }
            .padding(.horizontal, 30)
            .frame(height: 84)
        }
        .buttonStyle(TVButtonStyle(radius: 20, active: active))
    }
}

/// A picture from the server (or from Frigate), asked for with the TV's key
/// where it is the server's, and again every `refresh` seconds when set: a
/// camera's latest frame. The last picture stays up while the next one loads.
struct TVRemoteImage<Placeholder: View>: View {
    let url: URL?
    let server: TVServer
    var refresh: TimeInterval?
    var contentMode: ContentMode = .fill
    /// Said over the last picture when a refresh fails: an old frame must not pass for now.
    var staleWords: String?
    @ViewBuilder var placeholder: Placeholder

    @State private var image: UIImage?
    @State private var failed = false

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image).resizable().aspectRatio(contentMode: contentMode)
            } else {
                placeholder
            }
            if failed, image != nil, let staleWords {
                Text(staleWords)
                    .font(TVStyle.font(27, .semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 20).padding(.vertical, 10)
                    .background(Color.black.opacity(0.7), in: Capsule())
            }
        }
        .task(id: url) {
            image = nil
            guard let url else { return }
            while !Task.isCancelled {
                if let data = await server.image(url), let next = UIImage(data: data) {
                    image = next
                    failed = false
                } else {
                    failed = true
                }
                guard let refresh else { return }
                // A camera that did not answer is asked again more slowly.
                let wait = failed ? max(refresh, 5) : refresh
                try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            }
        }
    }
}

/// The time now, published each `seconds` on the wall clock's own boundary.
struct TVClock<Content: View>: View {
    var seconds: TimeInterval = 60
    @ViewBuilder var content: (Date) -> Content

    var body: some View {
        TimelineView(.periodic(from: Date(timeIntervalSince1970: 0), by: seconds)) { context in
            content(context.date)
        }
    }
}
