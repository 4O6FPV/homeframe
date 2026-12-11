import SwiftUI

struct RootView: View {
    @Bindable var app: AppModel
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        content
            .preferredColorScheme(.dark)
            .statusBarHidden(true)
            .persistentSystemOverlays(.hidden)
            .sheet(isPresented: $app.pinAsked) { PinPrompt(app: app) }
            .sheet(isPresented: $app.settingsShown) {
                if let room = app.room { SettingsView(app: app, room: room) }
            }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active {
                    app.room?.foregrounded()
                } else if phase == .background {
                    app.room?.backgrounded()
                }
            }
    }

    @ViewBuilder private var content: some View {
        switch app.phase {
        case .setup(let model):
            SetupView(model: model)
        case .room(let room):
            RoomScreen(room: room)
        case .removed:
            RemovedScreen(pairAgain: { app.unpair() }, tryAgain: { app.tryAgain() })
        }
    }
}
