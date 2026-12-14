import AppIntents
import SwiftUI
import WidgetKit

/// The Android app's Quick add tile (#241), as an iOS 18 control: one press in
/// Control Center, on the Lock Screen or on the Action button opens Quick add
/// (`homeframe://quick`) over the board, as the board's plus does. On a device
/// that is not someone's own app the link opens the app and nothing else.
@available(iOS 18.0, *)
struct QuickAddControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "app.homeframe.ios.quick") {
            ControlWidgetButton(action: OpenQuickAddIntent()) {
                Label(SharedL10n.quickControlName, systemImage: "plus")
            }
        }
        .displayName("control.quick.display")
        .description("control.quick.description")
    }
}
