import SwiftUI

/// The app's settings. On a room's screen they are hidden (five taps in the
/// top left corner, then the exit PIN); in someone's own app they open from
/// the board's menu. Where the app points, what it is for, and the way to
/// pair it again.
struct SettingsView: View {
    @ObservedObject var app: AppModel
    @ObservedObject var screen: RoomModel
    @State private var confirmingUnpair = false
    @State private var guidedAccess: Bool?

    private var kiosk: Bool { screen.use == .room }

    var body: some View {
        NavigationView {
            Form {
                Section {
                    row(L10n.settingsServer, screen.server)
                    row(L10n.settingsScreen, screen.pairing.panelId)
                    if !kiosk, let person = screen.person { row(L10n.settingsPerson, person) }
                    row(L10n.settingsVersion, AppInfo.version)
                }
                Section {
                    Button(L10n.settingsReload) {
                        screen.goHome()
                        app.settingsShown = false
                    }
                }
                Section {
                    row(L10n.settingsUse, kiosk ? L10n.settingsUseRoom : L10n.settingsUsePersonal)
                    Button(kiosk ? L10n.settingsUseToPersonal : L10n.settingsUseToRoom) {
                        Task { await app.switchUse(to: kiosk ? .personal : .room) }
                    }
                    .disabled(app.switchingUse)
                } footer: {
                    VStack(alignment: .leading, spacing: 8) {
                        if let problem = app.useProblem {
                            Text(problem == .nobodyChosen ? L10n.settingsUseNobody : L10n.settingsUseFailed)
                                .foregroundColor(.red)
                        }
                        Text(L10n.settingsUseDetail)
                    }
                }
                if !kiosk { PersonalSettingsSections() }
                if kiosk {
                    Section {
                        if let guidedAccess {
                            Text(guidedAccess ? L10n.settingsGuidedAccessOn : L10n.settingsGuidedAccessOff)
                        }
                        Text(L10n.settingsGuidedAccessBody).foregroundColor(.secondary)
                    } header: {
                        Text(L10n.settingsGuidedAccessTitle)
                    }
                }
                Section {
                    Button(L10n.settingsUnpair, role: .destructive) { confirmingUnpair = true }
                }
            }
            .navigationTitle(L10n.settingsTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(L10n.settingsDone) { app.settingsShown = false }
                }
            }
            .alert(L10n.settingsUnpairTitle, isPresented: $confirmingUnpair) {
                Button(L10n.settingsUnpairConfirm, role: .destructive) { app.unpair() }
                Button(L10n.settingsCancel, role: .cancel) {}
            } message: {
                Text(L10n.settingsUnpairMessage)
            }
            .onAppear { guidedAccess = screen.guidedAccess }
            .onReceive(NotificationCenter.default.publisher(
                for: UIAccessibility.guidedAccessStatusDidChangeNotification)) { _ in
                guidedAccess = screen.guidedAccess
            }
        }
        .navigationViewStyle(.stack)
    }

    /// A name and its value on one line (iOS 16's LabeledContent, for iOS 15 too).
    private func row(_ name: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(name)
            Spacer(minLength: 12)
            Text(value)
                .foregroundColor(.secondary)
                .multilineTextAlignment(.trailing)
        }
        .accessibilityElement(children: .combine)
    }
}

/// The exit PIN, asked before a room screen's settings open.
struct PinPrompt: View {
    let app: AppModel
    @State private var pin = ""
    @State private var wrong = false
    @FocusState private var focused: Bool

    var body: some View {
        NavigationView {
            Form {
                Section {
                    SecureField(L10n.pinField, text: $pin)
                        .keyboardType(.numberPad)
                        .textContentType(.oneTimeCode)
                        .focused($focused)
                        .onSubmit(submit)
                } header: {
                    Text(L10n.pinPrompt)
                } footer: {
                    if wrong { Text(L10n.pinWrong).foregroundColor(.red) }
                }
            }
            .navigationTitle(L10n.pinTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(L10n.settingsCancel) { app.pinAsked = false }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(L10n.pinOpen, action: submit).disabled(pin.isEmpty)
                }
            }
            .onAppear { focused = true }
        }
        .navigationViewStyle(.stack)
    }

    private func submit() {
        wrong = !app.submit(pin: pin)
        if wrong { pin = "" }
    }
}
