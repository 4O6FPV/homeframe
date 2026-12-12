import AppIntents
import SwiftUI
import WidgetKit

/// The Android app's quick-settings tile, as an iOS 18 control: one press in
/// Control Center, on the Lock Screen or on the Action button runs the scene
/// or script chosen in the app's settings ("Goodnight"). The server runs it,
/// and refuses anything that locks, opens the garage or sets the alarm
/// (backend panels/personal.py `tile_refusal`).
@available(iOS 18.0, *)
struct SceneControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "app.homeframe.ios.scene") {
            ControlWidgetButton(action: RunSceneIntent()) {
                let name = SharedFiles.group.link.tileName
                Label(name.isEmpty ? SharedL10n.controlName : name, systemImage: "moon.stars.fill")
            }
        }
        .displayName("control.display")
        .description("control.description")
    }
}

@available(iOS 18.0, *)
struct RunSceneIntent: AppIntent {
    static let title: LocalizedStringResource = "intent.runScene"
    static let isDiscoverable = false

    func perform() async throws -> some IntentResult {
        if let problem = await WidgetLoader().runTile().message {
            throw SceneProblem(message: problem)
        }
        return .result()
    }
}

/// Why the scene did not run, in the words iOS shows under the control.
@available(iOS 18.0, *)
struct SceneProblem: Error, CustomLocalizedStringResourceConvertible {
    let message: String

    var localizedStringResource: LocalizedStringResource { "\(message)" }
}
