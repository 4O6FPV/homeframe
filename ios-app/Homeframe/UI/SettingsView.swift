import SwiftUI

/// The hidden settings (five taps in the top left corner): where this screen
/// points, a reload, and the way to pair it again.
struct SettingsView: View {
    let app: AppModel
    let room: RoomModel
    @State private var confirmingUnpair = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    LabeledContent(L10n.settingsServer, value: room.pairing.serverURL)
                    LabeledContent(L10n.settingsScreen, value: room.pairing.panelId)
                    LabeledContent(L10n.settingsVersion, value: AppInfo.version)
                }
                Section {
                    Button(L10n.settingsReload) {
                        room.goHome()
                        app.settingsShown = false
                    }
                }
                Section(L10n.settingsGuidedAccessTitle) {
                    Text(L10n.settingsGuidedAccessBody).foregroundStyle(.secondary)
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
        }
    }
}

/// The exit PIN, asked before the settings open when the admin set one.
struct PinPrompt: View {
    let app: AppModel
    @State private var pin = ""
    @State private var wrong = false
    @FocusState private var focused: Bool

    var body: some View {
        NavigationStack {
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
                    if wrong { Text(L10n.pinWrong).foregroundStyle(.red) }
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
    }

    private func submit() {
        wrong = !app.submit(pin: pin)
        if wrong { pin = "" }
    }
}
