import BackgroundTasks
import Combine
import Network
import SwiftUI
import UIKit
import UserNotifications
import WidgetKit

/// A sheet of someone's own app over its board.
enum PersonalSheet: Identifiable, Equatable {
    /// Quick add, starting on this kind (nil: the last one used).
    case quick(QuickKind?)
    /// The household inbox, this item first.
    case inbox(String?)

    var id: String {
        switch self {
        case .quick(let kind): return "quick-" + (kind?.rawValue ?? "")
        case .inbox(let item): return "inbox-" + (item ?? "")
        }
    }
}

/// What makes someone's own app more than its board: its notifications, the
/// check with the server while it is closed, its widgets and its control.
/// One for the process, made at launch (`PersonalAppDelegate`), also when iOS
/// starts the app in the background with no window at all.
@MainActor
final class PersonalRuntime: NSObject, ObservableObject {
    static let shared = PersonalRuntime()

    /// The app's own question about notifications is due (right after pairing).
    @Published var askingNotify = false
    /// What the settings show: whether the app may notify.
    @Published private(set) var permission: NotifyPermission = .notAsked
    /// The control's scene, for the settings.
    @Published private(set) var tileName = ""
    /// Quick add or the household inbox, over the board.
    @Published var sheet: PersonalSheet?

    private(set) var sync: PersonalSync?
    private let notifier = SystemNotifier()
    private var watching: AnyCancellable?
    private var ticking: Task<Void, Never>?
    private var active = false
    private var network: NWPathMonitor?
    private var online = true

    /// iOS's name for the background check (Info.plist `BGTaskSchedulerPermittedIdentifiers`).
    static var refreshTask: String { AppGroup.appBundleId + ".refresh" }
    /// How soon iOS is asked to run it again; iOS decides when it really does.
    static let refreshEvery: TimeInterval = 15 * 60
    /// While the app is open: how often it asks, as the Android app does soon after use.
    static let openEvery: TimeInterval = 60

    /// "development" for a build from Xcode, "production" for the store's.
    static var pushEnvironment: String {
        #if DEBUG
        return "development"
        #else
        return "production"
        #endif
    }

    // MARK: launch

    /// At launch, before the first window (and when there will be none).
    func launch() {
        guard sync == nil else { return }
        let isPhone = UIDevice.current.userInterfaceIdiom == .phone
        let transport = SessionTransport()
        let sync = PersonalSync(
            store: PairingStore(secrets: KeychainSecrets.forThisBuild(service: AppInfo.bundleId)),
            prefs: PersonalPrefs(), files: .group, notifier: notifier,
            send: { try await transport.send($0) }, form: PairLogic.form(isPhone: isPhone))
        sync.reloadWidgets = { PersonalRuntime.reloadWidgets() }
        self.sync = sync
        AppLinks.opener = { [weak self] in self?.open($0) }
        tileName = sync.prefs.tileName
        UNUserNotificationCenter.current().delegate = self
        notifier.registerCategories()
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Self.refreshTask, using: nil) { task in
            Task { @MainActor in PersonalRuntime.shared.backgroundRefresh(task) }
        }
        sync.publishLink()
        Task { await self.refreshPermission(register: true) }
        watchNetwork()
    }

    /// The network came back while the app runs: check now, which also sends
    /// what was added or ticked with no connection.
    private func watchNetwork() {
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { path in
            let reachable = path.status == .satisfied
            Task { @MainActor in PersonalRuntime.shared.network(reachable: reachable) }
        }
        monitor.start(queue: DispatchQueue(label: "app.homeframe.personal.network"))
        network = monitor
    }

    private func network(reachable: Bool) {
        let cameBack = reachable && !online
        online = reachable
        guard cameBack, active, sync?.personal == true else { return }
        Task { await self.sync?.poll(recheckLan: true) }
    }

    /// Open quick add or the household inbox over the board (someone's own app only).
    func show(_ sheet: PersonalSheet) {
        guard sync?.personal == true else { return }
        self.sheet = sheet
    }

    private static func reloadWidgets() {
        WidgetCenter.shared.reloadAllTimelines()
        if #available(iOS 18.0, *) { ControlCenter.shared.reloadAllControls() }
    }

    /// Follow the app as it is paired, switched between its two uses, and unpaired.
    func attach(_ app: AppModel) {
        watching = app.$phase.receive(on: DispatchQueue.main).sink { [weak self] _ in
            self?.appChanged()
        }
        #if DEBUG
        // `-hf.debug.settings YES`: the settings open at launch, for a scripted
        // run (the personal board's own menu is a web page's).
        if UserDefaults.standard.bool(forKey: "hf.debug.settings") {
            Task { [weak app] in
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                app?.askSettings()
            }
        }
        #endif
    }

    private func appChanged() {
        guard let sync else { return }
        sync.publishLink()
        if sync.personal {
            Task {
                await self.refreshPermission(register: true)
                if self.permission == .notAsked, !sync.prefs.askedNotify { self.askingNotify = true }
                if self.active { self.startTicking() }
            }
        } else {
            ticking?.cancel()
            sync.forgetIfUnpaired()
            UIApplication.shared.unregisterForRemoteNotifications()
        }
    }

    // MARK: permission

    func refreshPermission(register: Bool = false) async {
        permission = await notifier.permission()
        if register, permission == .allowed, sync?.personal == true {
            // Asks Apple for this device's push token; without the push
            // entitlement (the default build) it fails and nothing else changes.
            UIApplication.shared.registerForRemoteNotifications()
        }
    }

    /// The app's own question was answered. "Allow" brings the system's.
    func answerNotify(allow: Bool) async {
        sync?.prefs.askedNotify = true
        askingNotify = false
        guard allow else { return }
        _ = await notifier.request()
        await refreshPermission(register: true)
        await sync?.poll()
    }

    // MARK: open and closed

    /// The app came to the front.
    func becameActive() {
        active = true
        guard let sync, sync.personal else { return }
        // What the phone was told while closed is on the board now.
        notifier.clear(messageIds: nil)
        Task { await self.refreshPermission() }
        // Quick add opens with what is current.
        Task { await sync.refreshQuickChoices() }
        startTicking()
    }

    private func startTicking() {
        ticking?.cancel()
        ticking = Task { [weak self] in
            var first = true
            while !Task.isCancelled {
                await self?.sync?.poll(recheckLan: first)
                first = false
                try? await Task.sleep(nanoseconds: UInt64(Self.openEvery * 1_000_000_000))
            }
        }
    }

    /// The app left the front: iOS is asked to wake it now and then.
    func wentToBackground() {
        active = false
        ticking?.cancel()
        scheduleRefresh()
    }

    private func scheduleRefresh() {
        guard sync?.personal == true else {
            BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: Self.refreshTask)
            return
        }
        let request = BGAppRefreshTaskRequest(identifier: Self.refreshTask)
        request.earliestBeginDate = Date().addingTimeInterval(Self.refreshEvery)
        // Refused in the simulator and when Background App Refresh is off: the
        // check then happens at the next open.
        try? BGTaskScheduler.shared.submit(request)
    }

    private func backgroundRefresh(_ task: BGTask) {
        scheduleRefresh()
        let work = Task {
            await self.sync?.poll()
            task.setTaskCompleted(success: !Task.isCancelled)
        }
        task.expirationHandler = { work.cancel() }
    }

    // MARK: links, the control

    /// `homeframe://message/<id>`: a notification of Home Assistant's app or
    /// ntfy was tapped. The board is open; the message is seen.
    /// `homeframe://quick` and `homeframe://inbox` open the app's own sheets.
    func open(_ url: URL) {
        switch PersonalLink.of(url) {
        case .quick(let kind): return show(.quick(kind))
        case .inbox(let item): return show(.inbox(item))
        case nil: break
        }
        guard let id = MessageLink.id(url) else { return }
        Task { await self.sync?.seen(id) }
    }

    func chooseTile(_ choice: TileChoice) {
        sync?.chooseTile(choice)
        tileName = choice.name
    }

    // MARK: Apple's push

    func pushToken(_ token: Data) {
        guard let sync else { return }
        sync.prefs.pushToken = token.map { String(format: "%02x", $0) }.joined()
        Task { await sync.registerPush(environment: Self.pushEnvironment, bundleId: AppInfo.bundleId) }
    }

    /// A push arrived while the app runs (or woke it): check now.
    func pushArrived(_ userInfo: [AnyHashable: Any]) async -> UIBackgroundFetchResult {
        if let id = NotificationNames.messageId(userInfo: userInfo, identifier: "") {
            sync?.noteShown(id)
        }
        switch await sync?.poll() {
        case .answered(let posted): return posted > 0 ? .newData : .noData
        case .unreachable, .rejected: return .failed
        default: return .noData
        }
    }
}

extension PersonalSync {
    /// The pairing is gone (not merely switched to a room's screen): forget its notifications.
    func forgetIfUnpaired() {
        if !pairedAtAll { forget() }
    }
}

/// The app's one notification delegate: a message's notifications are this
/// runtime's, a room's alarm's go to its alarms (`NotificationRoute`).
extension PersonalRuntime: UNUserNotificationCenterDelegate {
    /// With the app open a message still shows as a banner; an alarm is
    /// rung by the app itself there, so its notification stays quiet.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        let request = notification.request
        guard NotificationRoute.showsInFront(identifier: request.identifier) else { return [] }
        if let id = NotificationNames.messageId(
            userInfo: request.content.userInfo, identifier: request.identifier) {
            await MainActor.run { PersonalRuntime.shared.sync?.noteShown(id) }
        }
        return [.banner, .list, .sound]
    }

    /// A tap opens the board and marks the message seen, as a link from
    /// elsewhere does; **Got it** marks it seen without opening anything.
    /// Snooze or Dismiss on an alarm's notification answers the alarm.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
    ) async {
        let request = response.notification.request
        let identifier = request.identifier
        let action = response.actionIdentifier
        // Read here, as text: a notification's own dictionary does not cross to the main actor.
        let ring = request.content.userInfo["ring"] as? String
        let message = NotificationNames.messageId(userInfo: request.content.userInfo, identifier: identifier)
        let inbox = InboxNames.itemId(userInfo: request.content.userInfo, identifier: identifier)
        await PersonalRuntime.respond(identifier: identifier, action: action, ring: ring, message: message,
                                      inbox: inbox)
    }

    /// Hands a response to whose it is, and returns once it is dealt with.
    @MainActor
    static func respond(identifier: String, action: String, ring: String?, message: String?,
                        inbox: String? = nil) async {
        var userInfo: [AnyHashable: Any] = [:]
        if let ring { userInfo["ring"] = ring }
        if let message { userInfo[NotificationNames.messageKey] = message }
        if let inbox { userInfo[InboxNames.itemKey] = inbox }
        switch NotificationRoute.of(identifier: identifier, action: action, userInfo: userInfo) {
        case .alarm:
            await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
                if !AlarmNotificationActions.handle(identifier: identifier, action: action, userInfo: userInfo,
                                                    done: { done.resume() }) {
                    done.resume()
                }
            }
        case .message(let id):
            await PersonalRuntime.shared.sync?.seen(id)
        case .inbox(let item):
            PersonalRuntime.shared.show(.inbox(item))
        case .alarmOpened, .other:
            break
        }
    }
}

/// The parts of the app's life SwiftUI does not pass on: launch (also in the
/// background), and Apple's push token.
final class PersonalAppDelegate: NSObject, UIApplicationDelegate {
    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        // Nothing of the app starts while its unit tests run inside it.
        if NSClassFromString("XCTestCase") == nil { PersonalRuntime.shared.launch() }
        return true
    }

    func application(_ application: UIApplication,
                     didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        PersonalRuntime.shared.pushToken(deviceToken)
    }

    func application(_ application: UIApplication,
                     didFailToRegisterForRemoteNotificationsWithError error: Error) {
        // No push entitlement (the default build), or the simulator: the app's own check is the way.
    }

    func application(_ application: UIApplication,
                     didReceiveRemoteNotification userInfo: [AnyHashable: Any]) async -> UIBackgroundFetchResult {
        await PersonalRuntime.shared.pushArrived(userInfo)
    }
}

/// What the root view adds for someone's own app: the question about
/// notifications, the open and close of the app, and links to a message.
struct PersonalAppModifier: ViewModifier {
    @ObservedObject var runtime = PersonalRuntime.shared
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .sheet(isPresented: $runtime.askingNotify) { NotifyAsk(runtime: runtime) }
            .background(
                // A second sheet needs a view of its own to hang from.
                Color.clear.sheet(item: $runtime.sheet) { sheet in
                    if let sync = runtime.sync {
                        switch sheet {
                        case .quick(let kind):
                            QuickAddView(sync: sync, start: kind) { runtime.sheet = nil }
                        case .inbox(let item):
                            NavigationView {
                                InboxView(sync: sync, focus: item, close: { runtime.sheet = nil })
                            }
                            .navigationViewStyle(.stack)
                        }
                    }
                })
            .onChange(of: scenePhase) { phase in
                if phase == .active {
                    runtime.becameActive()
                } else if phase == .background {
                    runtime.wentToBackground()
                }
            }
            .onAppear { if scenePhase == .active { runtime.becameActive() } }
            .onOpenURL { runtime.open($0) }
    }
}

extension View {
    func personalApp() -> some View { modifier(PersonalAppModifier()) }
}
