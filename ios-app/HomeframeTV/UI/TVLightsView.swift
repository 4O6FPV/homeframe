import SwiftUI

/// A screen's heading, the same on every screen over the home screen.
struct TVScreenTitle: View {
    var title: String
    var detail: String = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(TVStyle.font(56, .light)).foregroundStyle(.white)
                .accessibilityAddTraits(.isHeader)
            if !detail.isEmpty {
                Text(detail).font(TVStyle.font(28)).foregroundStyle(TVStyle.sub)
            }
        }
    }
}

/// What the remote does on this screen, said once along the bottom.
struct TVHint: View {
    var words: String

    var body: some View {
        Text(words).font(TVStyle.font(25)).foregroundStyle(TVStyle.faint)
    }
}

/// This room's lights: Select turns one on or off; a light that is on and can
/// dim has a dimmer and a brighter button beside it (RoomUi.kt `LightsMenu`).
/// The arrows only ever move the focus (UI-STANDARDS DPAD-9).
struct TVLightsView: View {
    @ObservedObject var house: TVHouse
    @FocusState private var focus: String?

    var body: some View {
        let lights = house.lights
        let anyOn = lights.contains { house.states[$0]?.state == "on" }
        ZStack {
            TVGround()
            VStack(alignment: .leading, spacing: 30) {
                TVScreenTitle(title: TVL10n.lights, detail: HomeLogic.lightsSummary(lights, states: house.states))
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        row(id: "all", name: anyOn ? TVL10n.lightsAllOff : TVL10n.lightsMainOn,
                            value: "", symbol: "power", on: false) { house.toggleLights() }
                            .padding(.trailing, TVLevelButtons.width)
                        ForEach(lights, id: \.self) { id in
                            let state = house.states[id]
                            let on = state?.state == "on"
                            let name = house.config.entities.label(id, house.states)
                            HStack(spacing: 18) {
                                row(id: id, name: name, value: HomeLogic.controlState(state),
                                    symbol: on ? "lightbulb.fill" : "lightbulb", on: on) { house.press(id) }
                                TVLevelButtons(
                                    shown: on && state?.number("brightness") != nil,
                                    down: TVL10n.lightDimmer(name), up: TVL10n.lightBrighter(name),
                                    downSymbol: "sun.min.fill", upSymbol: "sun.max.fill"
                                ) { up in dim(id, up: up) }
                            }
                            .focusSection()
                        }
                    }
                    .padding(.horizontal, 30).padding(.vertical, 20)
                }
                .padding(.horizontal, -30)
                .scrollClipDisabled()
                TVHint(words: TVL10n.lightsHint)
            }
            .frame(width: 1150, alignment: .leading)
            .padding(.vertical, TVStyle.marginY)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, TVStyle.marginX + 40)
        }
        .defaultFocus($focus, "all")
        .toolbar(.hidden, for: .navigationBar)
    }

    private func row(id: String, name: String, value: String, symbol: String, on: Bool,
                     action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 22) {
                Image(systemName: symbol).font(.system(size: 34)).frame(width: 48)
                Text(name).font(TVStyle.font(34, .medium)).lineLimit(1)
                Spacer()
                Text(value).font(TVStyle.font(30)).opacity(0.8)
            }
            .padding(.horizontal, 30)
            .frame(height: 96)
        }
        .buttonStyle(TVButtonStyle(radius: 22, active: on, grow: 1.025))
        .focused($focus, equals: id)
        .accessibilityLabel(value.isEmpty ? name : "\(name), \(value)")
        .accessibilityIdentifier("light-\(id)")
    }

    /// Ten percent dimmer or brighter.
    private func dim(_ id: String, up: Bool) {
        guard let state = house.states[id], state.state == "on",
              let brightness = state.number("brightness") else { return }
        let percent = Int((brightness / 255 * 100).rounded())
        house.setBrightness(id, percent: percent + (up ? 10 : -10))
    }
}

/// A down and an up button at the end of a row (dimmer and brighter, quieter
/// and louder). They keep their place when there is nothing to set, so the
/// rows stay one width.
struct TVLevelButtons: View {
    static let width: CGFloat = 84 * 2 + 18 * 2

    var shown: Bool
    var down: String
    var up: String
    var downSymbol: String
    var upSymbol: String
    var step: (_ up: Bool) -> Void

    var body: some View {
        HStack(spacing: 18) {
            if shown {
                TVRoundButton(symbol: downSymbol, label: down) { step(false) }
                TVRoundButton(symbol: upSymbol, label: up) { step(true) }
            }
        }
        .frame(width: TVLevelButtons.width - 18, alignment: .leading)
    }
}
