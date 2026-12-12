import SwiftUI

/// Homeframe's dark board look (DESIGN-LANGUAGE.md): paper, card, ink, dim and
/// the amber accent, as the Android app's own screens wear them.
enum Theme {
    static let paper = Color(red: 0x0B / 255, green: 0x0E / 255, blue: 0x13 / 255)
    static let card = Color(red: 0x13 / 255, green: 0x19 / 255, blue: 0x20 / 255)
    static let rule = Color(red: 0x2A / 255, green: 0x34 / 255, blue: 0x40 / 255)
    static let ink = Color(red: 0xEA / 255, green: 0xEE / 255, blue: 0xF4 / 255)
    static let dim = Color(red: 0x8E / 255, green: 0x9A / 255, blue: 0xA8 / 255)
    static let accent = Color(red: 0xED / 255, green: 0xA6 / 255, blue: 0x3F / 255)
    static let onAccent = Color(red: 0x16 / 255, green: 0x11 / 255, blue: 0x0A / 255)
    static let alert = Color(red: 0xE5 / 255, green: 0x82 / 255, blue: 0x72 / 255)
    /// The waiting face's ground: the darkest, for a dark room.
    static let rest = Color(red: 0x05 / 255, green: 0x07 / 255, blue: 0x0C / 255)

    /// The space around a screen's words: less on a phone, where there is little to give.
    static var margin: CGFloat { UIDevice.current.userInterfaceIdiom == .phone ? 20 : 40 }
}

/// The one filled button of a screen.
struct PrimaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.headline)
            .foregroundStyle(Theme.onAccent)
            .padding(.horizontal, 22)
            .frame(minHeight: 52)
            .background(Theme.accent.opacity(configuration.isPressed ? 0.8 : 1),
                        in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

/// Every other button: an outline, the same size under a finger.
struct QuietButtonStyle: ButtonStyle {
    var tint: Color = Theme.ink

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.headline)
            .foregroundStyle(tint.opacity(configuration.isPressed ? 0.7 : 1))
            .padding(.horizontal, 20)
            .frame(minHeight: 52)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Theme.rule))
    }
}
