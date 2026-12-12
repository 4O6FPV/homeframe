import Foundation

/// Every word a person reads, by id, with its US English. The String Catalog
/// (Localizable.xcstrings) holds the same ids for translators; the English here
/// is what shows when a language has no translation yet.
enum L10n {
    /// First run: the screen's heading.
    static var setupTitle: String {
        String(localized: "setup.title", defaultValue: "Set up Homeframe")
    }
    /// First run: while the network is searched.
    static var setupLooking: String {
        String(localized: "setup.looking", defaultValue: "Looking for your Homeframe server on this network…")
    }
    /// First run: nothing announced itself, so known addresses are tried.
    static var setupTryingKnown: String {
        String(localized: "setup.tryingKnown", defaultValue: "Trying the server this device used before, and homeframe.local…")
    }
    /// First run: the search found nothing.
    static var setupNothingAnswered: String {
        String(localized: "setup.nothingAnswered", defaultValue: "No Homeframe server answered on this network.")
    }
    /// First run: above the list of servers found.
    static var setupWhichServer: String {
        String(localized: "setup.whichServer", defaultValue: "More than one Homeframe server answered. Which one is yours?")
    }
    /// First run: the address field's label.
    static var setupAddressPrompt: String {
        String(localized: "setup.address.prompt", defaultValue: "Type the address you open the Homeframe admin at.")
    }
    /// First run: an example address. Do not translate.
    static var setupAddressPlaceholder: String {
        String(localized: "setup.address.placeholder", defaultValue: "192.168.0.20:8080")
    }
    /// First run: the button that asks the typed server for a code.
    static var setupConnect: String {
        String(localized: "setup.connect", defaultValue: "Connect")
    }
    /// First run: the button that searches the network again.
    static var setupSearchAgain: String {
        String(localized: "setup.searchAgain", defaultValue: "Search again")
    }
    /// First run: the typed address could not be read.
    static var setupBadAddress: String {
        String(localized: "setup.badAddress", defaultValue: "That isn’t an address. Try one like 192.168.0.20:8080.")
    }
    /// First run: before the code arrives.
    static var setupConnecting: String {
        String(localized: "setup.connecting", defaultValue: "Asking your server for a code…")
    }
    /// First run: the code for VoiceOver; %@ is the code, a character at a time.
    static func setupCodeSpoken(_ value: String) -> String {
        String(format: String(localized: "setup.code.spoken", defaultValue: "Code %@"), value)
    }
    /// First run: under the code; %@ is the server's address.
    static func setupServer(_ value: String) -> String {
        String(format: String(localized: "setup.server", defaultValue: "Server: %@"), value)
    }
    /// First run: the button that goes back to choosing a server.
    static var setupOtherServer: String {
        String(localized: "setup.otherServer", defaultValue: "Use another server")
    }
    /// First run: the server did not answer; %@ is its address.
    static func setupCantReach(_ value: String) -> String {
        String(format: String(localized: "setup.cantReach", defaultValue: "Can’t reach %@. Check the address, and that this device is on your home network."), value)
    }
    /// First run: the server stopped answering while the code was shown.
    static var setupLostServer: String {
        String(localized: "setup.lostServer", defaultValue: "Lost the server for a moment. Asking for a new code…")
    }
    /// First run: the server answered 403.
    static var setupRefusedNetwork: String {
        String(localized: "setup.refused.network", defaultValue: "The server only gives codes to screens on your home network.")
    }
    /// First run: the server answered 429.
    static var setupRefusedTooMany: String {
        String(localized: "setup.refused.tooMany", defaultValue: "Too many codes asked for. Wait a few minutes, then try again.")
    }
    /// First run: the server answered 404.
    static var setupRefusedTooOld: String {
        String(localized: "setup.refused.tooOld", defaultValue: "That server is too old to pair by code. Update it, then try again.")
    }
    /// First run: another refusal; %@ is the HTTP status.
    static func setupRefusedOther(_ value: String) -> String {
        String(format: String(localized: "setup.refused.other", defaultValue: "The server answered %@."), value)
    }
    /// First run: the keychain refused the key.
    static var setupCouldNotSave: String {
        String(localized: "setup.couldNotSave", defaultValue: "This device couldn’t save its key. Try pairing again.")
    }
    /// First run: a hint under an empty search.
    static var setupLocalNetwork: String {
        String(localized: "setup.localNetwork", defaultValue: "If your server isn’t found, allow Homeframe to find devices on your local network: Settings → Privacy & Security → Local Network.")
    }
    /// The waiting face, while the board will not load.
    static var offlineMessage: String {
        String(localized: "offline.message", defaultValue: "Can’t reach your Homeframe server. Trying again…")
    }
    /// The waiting face: try now.
    static var offlineRetry: String {
        String(localized: "offline.retry", defaultValue: "Try again")
    }
    /// The server refused this device's key: heading.
    static var removedTitle: String {
        String(localized: "removed.title", defaultValue: "This screen was removed")
    }
    /// The server refused this device's key: what to do.
    static var removedMessage: String {
        String(localized: "removed.message", defaultValue: "Your Homeframe server no longer knows this device. Pair it again to bring it back.")
    }
    /// The server refused this device's key: forget it and ask for a new code.
    static var removedPair: String {
        String(localized: "removed.pair", defaultValue: "Pair again")
    }
    /// The server refused this device's key: try the saved key once more.
    static var removedRetry: String {
        String(localized: "removed.retry", defaultValue: "Try again")
    }
    /// The hidden settings: the server's address.
    static var settingsServer: String {
        String(localized: "settings.server", defaultValue: "Server")
    }
    /// The hidden settings: this screen's id in the admin.
    static var settingsScreen: String {
        String(localized: "settings.screen", defaultValue: "Screen")
    }
    /// The hidden settings: the app's version.
    static var settingsVersion: String {
        String(localized: "settings.version", defaultValue: "App version")
    }
    /// The hidden settings: load the page again.
    static var settingsReload: String {
        String(localized: "settings.reload", defaultValue: "Reload the board")
    }
    /// The confirmation's body.
    static var settingsUnpairMessage: String {
        String(localized: "settings.unpair.message", defaultValue: "The app forgets your Homeframe server and asks for a new code. Remove the screen in the admin too, under Screens.")
    }
    /// The confirmation's button.
    static var settingsUnpairConfirm: String {
        String(localized: "settings.unpair.confirm", defaultValue: "Unpair")
    }
    /// Cancel a dialog.
    static var settingsCancel: String {
        String(localized: "settings.cancel", defaultValue: "Cancel")
    }
    /// Close the settings.
    static var settingsDone: String {
        String(localized: "settings.done", defaultValue: "Done")
    }
    /// The hidden settings: the Guided Access note's heading.
    static var settingsGuidedAccessTitle: String {
        String(localized: "settings.guidedAccess.title", defaultValue: "Lock this device to Homeframe")
    }
    /// The exit PIN prompt: heading.
    static var pinTitle: String {
        String(localized: "pin.title", defaultValue: "Admin PIN")
    }
    /// The exit PIN prompt: what to type.
    static var pinPrompt: String {
        String(localized: "pin.prompt", defaultValue: "Enter the exit PIN set for this screen in the Homeframe admin.")
    }
    /// The exit PIN field's label.
    static var pinField: String {
        String(localized: "pin.field", defaultValue: "PIN")
    }
    /// The exit PIN prompt: the PIN did not match.
    static var pinWrong: String {
        String(localized: "pin.wrong", defaultValue: "Wrong PIN")
    }
    /// The exit PIN prompt: the button that opens the settings.
    static var pinOpen: String {
        String(localized: "pin.open", defaultValue: "Open")
    }
    /// First run, a room's screen: above the pairing code. Screens and Add a screen are the admin's own names.
    static var setupCodeRoom: String {
        String(localized: "setup.code.room", defaultValue: "In the Homeframe admin, open Screens → Add a screen. Choose this device under Found on your network, or enter this code:")
    }
    /// First run, someone's own app: above the pairing code.
    static var setupCodePersonal: String {
        String(localized: "setup.code.personal", defaultValue: "In the Homeframe admin, open Screens → Add a screen. Choose this device under Found on your network, or enter this code, and choose whose app it is:")
    }
    /// First run, after scanning the admin's QR code: above the pairing code.
    static var setupCodeInvited: String {
        String(localized: "setup.code.invited", defaultValue: "This device is now listed in the Homeframe admin, on the Add a screen page you scanned. Choose Set it up there, and check it shows this code:")
    }
    /// First run: the button that opens the camera to scan the admin's QR code.
    static var setupScan: String {
        String(localized: "setup.scan", defaultValue: "Scan a code")
    }
    /// The scanner: what to do.
    static var setupScanPoint: String {
        String(localized: "setup.scan.point", defaultValue: "Point the camera at the code on the admin’s Add a screen page.")
    }
    /// First run: the scanned code was not the admin's.
    static var setupScanNotOurs: String {
        String(localized: "setup.scan.notOurs", defaultValue: "That code isn’t from Homeframe. Scan the code on the admin’s Add a screen page.")
    }
    /// First run: the camera was refused or is missing.
    static var setupScanNoCamera: String {
        String(localized: "setup.scan.noCamera", defaultValue: "Homeframe can’t scan without the camera. Type the address instead.")
    }
    /// First run: back to the choice between a room's screen and a personal app.
    static var setupChangeUse: String {
        String(localized: "setup.changeUse", defaultValue: "Change how this device is used")
    }
    /// The first screen: heading.
    static var useTitle: String {
        String(localized: "use.title", defaultValue: "How will you use this device?")
    }
    /// The first screen: under the choices.
    static var useChangeLater: String {
        String(localized: "use.changeLater", defaultValue: "You can change this later in the app’s settings or the Homeframe admin.")
    }
    /// The first screen: someone's own app.
    static var usePersonal: String {
        String(localized: "use.personal", defaultValue: "As my personal app")
    }
    /// The first screen: what a personal app is.
    static var usePersonalWhy: String {
        String(localized: "use.personal.why", defaultValue: "Your own board: your calendar, chores, messages and the rooms you use. Opens when you want it and closes like any app.")
    }
    /// The first screen: a room's screen (kiosk mode).
    static var useRoom: String {
        String(localized: "use.room", defaultValue: "As a screen for a room")
    }
    /// The first screen: what a room's screen is. Guided Access is iOS's own name.
    static var useRoomWhy: String {
        String(localized: "use.room.why", defaultValue: "Always on and full screen: the room’s board, night dimming, and a hidden exit behind a PIN. For a wall tablet, or an old phone on a wall or a nightstand. To stop people from leaving the board, turn on Guided Access afterward.")
    }
    /// The settings: heading.
    static var settingsTitle: String {
        String(localized: "settings.title", defaultValue: "Homeframe settings")
    }
    /// The settings of someone's own app: the person's name.
    static var settingsPerson: String {
        String(localized: "settings.person", defaultValue: "Whose app")
    }
    /// The settings: the section about what the app is for.
    static var settingsUse: String {
        String(localized: "settings.use", defaultValue: "Use")
    }
    /// The settings: the current use, a room's screen.
    static var settingsUseRoom: String {
        String(localized: "settings.use.room", defaultValue: "A screen for a room")
    }
    /// The settings: the current use, someone's own app.
    static var settingsUsePersonal: String {
        String(localized: "settings.use.personal", defaultValue: "A personal app")
    }
    /// The settings of someone's own app: switch to a room's screen.
    static var settingsUseToRoom: String {
        String(localized: "settings.use.toRoom", defaultValue: "Use as a screen for a room instead")
    }
    /// The settings of a room's screen: switch to someone's own app.
    static var settingsUseToPersonal: String {
        String(localized: "settings.use.toPersonal", defaultValue: "Use as my personal app")
    }
    /// The settings: what the two uses are.
    static var settingsUseDetail: String {
        String(localized: "settings.use.detail", defaultValue: "As a personal app: your own board, opened when you want it. As a screen for a room: always on and full screen, the room’s board, night dimming and a hidden exit behind a PIN.")
    }
    /// The settings: switching the use failed.
    static var settingsUseFailed: String {
        String(localized: "settings.use.failed", defaultValue: "Couldn’t change it: your Homeframe server didn’t answer. Try again.")
    }
    /// The settings: the server refused to make it a personal app.
    static var settingsUseNobody: String {
        String(localized: "settings.use.nobody", defaultValue: "Nobody is chosen for this app yet. In the Homeframe admin, open Screens, this screen, and choose whose app it is.")
    }
    /// The settings of a room's screen: Guided Access is running.
    static var settingsGuidedAccessOn: String {
        String(localized: "settings.guidedAccess.on", defaultValue: "Guided Access is on. This device stays on Homeframe until someone ends it with the passcode.")
    }
    /// The settings of a room's screen: Guided Access is not running.
    static var settingsGuidedAccessOff: String {
        String(localized: "settings.guidedAccess.off", defaultValue: "Guided Access is off. Anyone can leave Homeframe with the Home button or a swipe.")
    }
    /// The settings of a room's screen: how to lock the device to the app.
    static var settingsGuidedAccessBody: String {
        String(localized: "settings.guidedAccess.body", defaultValue: "Homeframe can’t lock this device by itself. To lock it: open Settings → Accessibility → Guided Access, turn it on and set a passcode. Then open Homeframe and triple-click the side or top button (the Home button on older devices), and tap Start. To leave, triple-click again and enter the passcode.")
    }
    /// The settings: forget the server.
    static var settingsUnpair: String {
        String(localized: "settings.unpair", defaultValue: "Unpair this device")
    }
    /// The confirmation's title.
    static var settingsUnpairTitle: String {
        String(localized: "settings.unpair.title", defaultValue: "Unpair this device?")
    }
    /// The waiting face of someone's own app: open the app's settings.
    static var settingsOpen: String {
        String(localized: "settings.open", defaultValue: "Settings")
    }
    /// Five taps in the corner of a room's screen with no exit PIN set.
    static var exitDisabled: String {
        String(localized: "exit.disabled", defaultValue: "No exit PIN is set for this screen. Set one in the Homeframe admin, under Screens, to open the settings here.")
    }
    /// Close a message.
    static var exitOk: String {
        String(localized: "exit.ok", defaultValue: "OK")
    }
}
