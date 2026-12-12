import SwiftUI

struct RootView: View {
    @ObservedObject var app: AppModel
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        content
            .preferredColorScheme(.dark)
            .personalApp()
            // Only a room's screen is a kiosk: someone's own app keeps the clock and the battery.
            .statusBarHidden(isKiosk)
            .hidingSystemOverlays(isKiosk)
            .sheet(isPresented: $app.pinAsked) { PinPrompt(app: app) }
            .sheet(isPresented: $app.settingsShown) {
                if let screen = app.screen { SettingsView(app: app, screen: screen) }
            }
            .alert(L10n.pinTitle, isPresented: $app.exitDisabledShown) {
                Button(L10n.exitOk, role: .cancel) {}
            } message: {
                Text(L10n.exitDisabled)
            }
            .onChange(of: scenePhase) { phase in
                if phase == .active {
                    app.screen?.foregrounded()
                } else if phase == .background {
                    app.screen?.backgrounded()
                }
            }
    }

    private var isKiosk: Bool { app.screen?.use == .room }

    @ViewBuilder private var content: some View {
        switch app.phase {
        case .chooseUse(let suggested):
            UseChoiceView(suggested: suggested, choose: { app.choose($0) })
        case .setup(let model):
            SetupView(model: model, changeUse: { app.chooseAgain() })
        case .screen(let screen):
            RoomScreen(room: screen, openSettings: { app.askSettings() })
                // A switch of use is a new screen, not the old one's web view repurposed.
                .id(ObjectIdentifier(screen))
        case .removed:
            RemovedScreen(pairAgain: { app.unpair() }, tryAgain: { app.tryAgain() })
        }
    }
}

extension View {
    /// The home indicator, dimmed away on a room's screen where iOS can (16 and later).
    @ViewBuilder func hidingSystemOverlays(_ hidden: Bool) -> some View {
        if #available(iOS 16.0, *) {
            persistentSystemOverlays(hidden ? .hidden : .automatic)
        } else {
            self
        }
    }
}

/// "How will you use this device?": the Android app's first screen (#90). The
/// one offered first follows the device: a phone is somebody's own, a tablet a
/// room's.
struct UseChoiceView: View {
    let suggested: Use
    let choose: (Use) -> Void

    private var order: [Use] { suggested == .personal ? [.personal, .room] : [.room, .personal] }

    var body: some View {
        ZStack {
            Theme.paper.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text(L10n.useTitle)
                        .font(.largeTitle.weight(.semibold))
                        .foregroundStyle(Theme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(order, id: \.self) { use in
                        Button {
                            choose(use)
                        } label: {
                            VStack(alignment: .leading, spacing: 6) {
                                Text(use == .personal ? L10n.usePersonal : L10n.useRoom)
                                    .font(.title3.weight(.semibold))
                                    .foregroundStyle(use == suggested ? Theme.accent : Theme.ink)
                                Text(use == .personal ? L10n.usePersonalWhy : L10n.useRoomWhy)
                                    .font(.body)
                                    .foregroundStyle(Theme.dim)
                                    .multilineTextAlignment(.leading)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(20)
                            .background(Theme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous)
                                .stroke(use == suggested ? Theme.accent : Theme.rule))
                        }
                        .buttonStyle(.plain)
                    }
                    Text(L10n.useChangeLater)
                        .font(.footnote)
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: 620, alignment: .leading)
                .padding(Theme.margin)
                .frame(maxWidth: .infinity)
            }
        }
    }
}
