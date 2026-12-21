import Combine
import Foundation

/// The app's screens beyond the home screen.
enum TVScreen: Hashable {
    case lights
    case cameras
    case camera(String)
    case music
    case brief
    case lists
    case settings

    /// A screen by its name: a Top Shelf link, a server command, a debug launch argument.
    static func named(_ name: String, item: String? = nil) -> TVScreen? {
        switch name {
        case "lights": return .lights
        case "cameras": return .cameras
        case "camera": return item.map(TVScreen.camera) ?? .cameras
        case "music": return .music
        case "brief", "morning": return .brief
        case "lists": return .lists
        case "settings": return .settings
        default: return nil
        }
    }
}

/// Something said over whatever screen is up, for a few seconds: the server's
/// `show_alert` and `show_message` commands (a doorbell, a note), and a
/// refusal. Only while the app is open: tvOS lets no app draw over another.
struct TVBanner: Equatable, Identifiable {
    var id = UUID()
    var title: String
    var message: String
    /// A camera to show with it (a doorbell): its latest frame.
    var camera: String?
    var seconds: Double = 8
}

/// Everything the screens draw from, fed by the server's socket: the TV's
/// config, Home Assistant's states through the server, the weather, the
/// calendar and music mode's session. The Android TV app's `Repo`, `HaClient`
/// and `MusicMode`, for an app that is only alive while it is in front.
@MainActor
final class TVHouse: ObservableObject {
    @Published private(set) var bundle = TVBundle()
    @Published private(set) var states: [String: EntityState] = [:]
    @Published private(set) var weather: Weather?
    @Published private(set) var events: [CalEvent] = []
    @Published private(set) var session: MusicSession?
    @Published private(set) var hubConnected = false
    @Published private(set) var haConnected = false
    /// The server's config has arrived at least once.
    @Published private(set) var ready = false
    @Published var banner: TVBanner?
    /// The screens open over the home screen.
    @Published var path: [TVScreen] = []
    /// The lists page's lists (#241); nil: not read (no answer, or the server said no).
    @Published private(set) var lists: [HouseList]?
    @Published private(set) var listsLoaded = false
    /// The list the page opens on: the one asked for ("show the shopping list").
    @Published var chosenList = 0
    private var wantedList: String?

    let pairing: TVPairing
    private(set) var server: TVServer
    private let hub: HubClient
    private let transport: Transport
    private let identity: TVIdentity
    private let onMoved: (String) -> Void
    private let shelf: TopShelfWriter?
    private var subscribed: [String] = []
    private var refresh: Task<Void, Never>?
    /// The server's clock minus this box's, in seconds (music mode's progress line).
    private(set) var clockOffset: Double = 0
    private var lastForecast = Date.distantPast
    private var lastCalendar = Date.distantPast
    /// The brief is up (said in the heartbeat as `morning`).
    var briefShowing: Bool { path.contains(.brief) }

    init(pairing: TVPairing, connector: HubConnector, transport: Transport, identity: TVIdentity,
         shelf: TopShelfWriter? = nil, onMoved: @escaping (String) -> Void = { _ in }) {
        self.pairing = pairing
        self.transport = transport
        self.identity = identity
        self.shelf = shelf
        self.onMoved = onMoved
        server = TVServer(hub: pairing.hubURL, token: pairing.token, transport: transport)
        hub = HubClient(connector: connector)
        hub.handlers = HubClient.Handlers(
            connected: { [weak self] up in self?.connection(up) },
            config: { [weak self] message in self?.apply(config: message) },
            haStates: { [weak self] message in self?.apply(haStates: message) },
            music: { [weak self] directive in self?.apply(music: directive) },
            command: { [weak self] action, data in self?.command(action, data) },
            actionResult: { [weak self] _, ok, error in
                if !ok { self?.say(TVL10n.didNotWork, error) }
            },
            notesChanged: { [weak self] in self?.hub.refreshConfig() },
            report: { [weak self] hello in
                guard let self else { return [:] }
                return self.identity.report(hello: hello, homeVisible: self.path.isEmpty,
                                            morning: self.briefShowing, haConnected: self.haConnected)
            })
    }

    /// Connect and stay connected; asked again while running, nothing changes.
    func start() {
        if refresh != nil { return }
        hub.start(hub: server.hub, token: pairing.token)
        refresh = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 60 * 1_000_000_000)
                await self?.refreshIfDue()
            }
        }
    }

    func stop() {
        refresh?.cancel()
        refresh = nil
        hub.stop()
    }

    // MARK: what the server says

    private func connection(_ up: Bool) {
        hubConnected = up
        if up {
            Task { await refreshMusic() }
        } else {
            haConnected = false
            subscribed = []
        }
    }

    func apply(config message: J) {
        let next = TVBundle(message)
        bundle = next
        ready = true
        // The server says where it is now: follow it, as the Android TV app does.
        if next.hubURL.hasPrefix("http"), next.hubURL != server.hub {
            onMoved(next.hubURL)
            server = TVServer(hub: next.hubURL, token: pairing.token, transport: transport)
            hub.start(hub: next.hubURL, token: pairing.token)
            return
        }
        resubscribe()
        writeShelf()
    }

    func apply(haStates message: J) {
        states = HAStates.apply(message, to: states)
        if !haConnected {
            haConnected = true
            Task { await refreshNow() }
        }
        // The room's lights come from a sensor's attributes: once it arrives, watch them too.
        resubscribe()
        writeShelf()
    }

    func apply(music directive: MusicDirective) {
        switch directive {
        case .state(let next):
            take(next)
        case .open:
            Task { await refreshMusic() }
            show(.music)
        case .close:
            path.removeAll { $0 == .music }
        }
    }

    private func take(_ next: MusicSession) {
        clockOffset = MusicLogic.clockOffset(serverNow: next.now, received: Date())
        session = next
        writeShelf()
    }

    private func command(_ action: String, _ data: J) {
        switch action {
        case "show_morning": show(.brief)
        case "show_cameras": show(.cameras)
        case "show_camera": show(data["camera"].string.map(TVScreen.camera) ?? .cameras)
        case "go_home": path = []
        case "show_lists": openLists(data["list"].string)
        case "show_alert", "show_message":
            let title = data["title"].str, message = data["message"].str
            if title.isEmpty && message.isEmpty { return }
            banner = TVBanner(title: title, message: message, camera: data["camera"].string,
                              seconds: data["seconds"].number ?? 10)
        default:
            break
        }
    }

    // MARK: the lists page (#241) and a task's details (#239)

    /// Open the lists page on `wanted` ("shopping"), or the first; read again if already open.
    func openLists(_ wanted: String? = nil) {
        wantedList = wanted
        show(.lists)
        Task { await readLists() }
    }

    func readLists() async {
        // Not connected yet (the page opened at launch): it stays "Loading" and
        // the page asks again once the socket is up.
        guard hubConnected else { return }
        let read = await hub.lists()
        lists = read
        if let wanted = wantedList ?? (listsLoaded ? nil : ""), let read {
            chosenList = ListsLogic.pick(read, wanted: wanted)
        }
        wantedList = nil
        listsLoaded = true
    }

    /// Tick an item off (or back on): shown at once, put back when refused.
    func tick(_ list: HouseList, _ item: ListItem) {
        let done = !item.done
        lists = lists.map { ListsLogic.ticked($0, list: list.id, uid: item.uid, done: done) }
        Task {
            if await hub.listCheck(list: list.id, uid: item.uid, done: done) { return }
            lists = lists.map { ListsLogic.ticked($0, list: list.id, uid: item.uid, done: !done) }
        }
    }

    /// Save a task's details: nil when saved (and the lists are read again for
    /// the server's copy, "Waiting to sync" with it), else the words to say.
    func save(_ draft: TaskDraft, from first: TaskDraft, item: ListItem, list: HouseList) async -> String? {
        guard let patch = ListsLogic.patch(draft, from: first, fields: list.fields) else { return nil }
        if let refused = await hub.listUpdate(list: list.id, uid: item.uid, patch: patch) {
            return refused.isEmpty ? TVL10n.listsDetailsFailed : refused
        }
        lists = lists.map { ListsLogic.applied($0, list: list.id, uid: item.uid, draft: draft, fields: list.fields) }
        Task { if let read = await hub.lists() { lists = read } }
        return nil
    }

    /// Bring a screen up (once: asked for again, it stays where it is).
    func show(_ screen: TVScreen) {
        if path.last == screen { return }
        path.removeAll { $0 == screen }
        path.append(screen)
    }

    func say(_ title: String, _ message: String) {
        banner = TVBanner(title: title, message: message, camera: nil, seconds: 6)
    }

    // MARK: what the screens read

    var config: TVConfig { bundle.config }
    var room: String { bundle.room.isEmpty ? pairing.room : bundle.room }
    var tvId: String { bundle.tvId.isEmpty ? pairing.tvId : bundle.tvId }

    var lights: [String] {
        HAStates.roomLights(config, room: room, states: states, access: bundle.access)
    }

    var night: Bool { states["sun.sun"]?.state == "below_horizon" }

    func nowPlaying(now: Date = Date()) -> NowPlayingCard? {
        guard bundle.access.musicVisible else { return nil }
        return NowPlayingCard.from(session: session, config: config, states: states, now: now)
    }

    func snapshotURL(_ camera: String, height: Int) -> URL? {
        CameraLogic.snapshot(base: config.cameraSnapshotBase, hub: server.hub, camera: camera, height: height)
    }

    /// The camera's live video and the headers its player sends; nil when the
    /// server offers none, and the camera is shown as stills.
    func liveVideo(_ camera: String) -> (url: URL, headers: [String: String])? {
        guard let url = CameraLogic.live(base: config.cameraLiveBase, hub: server.hub, camera: camera)
        else { return nil }
        return (url, CameraLogic.liveHeaders(url, hub: server.hub, token: pairing.token))
    }

    func cameraName(_ camera: String) -> String { CameraLogic.name(camera, names: config.cameraNames) }

    var wallpaperURL: URL? {
        HomeLogic.wallpaper(bundle.wallpapers, now: Date()).flatMap {
            HomeLogic.imageURL(hub: server.hub, ref: $0)
        }
    }

    // MARK: keeping it fresh

    private func resubscribe() {
        guard hubConnected else { return }
        let wanted = HAStates.subscribed(config, lights: lights)
        if wanted != subscribed {
            subscribed = wanted
            hub.subscribe(wanted)
        }
    }

    /// Both at once: a forecast that is slow to come does not hold the calendar back.
    private func refreshNow() async {
        async let forecast: Void = refreshForecast()
        await refreshCalendar()
        await forecast
    }

    /// By the wall clock, checked each minute: the forecast every 30 minutes,
    /// the calendar every 10 (HaClient.kt). A failed fetch is tried again next minute.
    private func refreshIfDue() async {
        guard haConnected else { return }
        let now = Date()
        async let forecast: Void = now.timeIntervalSince(lastForecast) >= 30 * 60 ? refreshForecast() : ()
        if now.timeIntervalSince(lastCalendar) >= 10 * 60 { await refreshCalendar() }
        await forecast
    }

    private func refreshForecast() async {
        let entity = config.weatherEntity
        guard !entity.isEmpty else { return }
        let daily = await hub.forecast(entity: entity, kind: "daily")
        guard !daily.isEmpty else {
            // No forecast (yet): the weather now is still worth showing.
            if weather == nil { weather = HomeLogic.weather(entity: states[entity], daily: [], hourly: []) }
            return
        }
        let hourly = await hub.forecast(entity: entity, kind: "hourly")
        weather = HomeLogic.weather(entity: states[entity], daily: daily, hourly: hourly)
        lastForecast = Date()
    }

    private func refreshCalendar() async {
        let start = Date()
        let midnight = Calendar.current.startOfDay(for: start)
        let end = Calendar.current.date(byAdding: .day, value: 2, to: midnight) ?? start.addingTimeInterval(2 * 86400)
        guard let found = await hub.calendar(config.calendars, start: start, end: end) else { return }
        events = found
        lastCalendar = Date()
        writeShelf()
    }

    func refreshMusic() async {
        if case .ok(let next?) = await server.music() { take(next) }
    }

    // MARK: what the remote does

    /// A quick control's press, or a light's.
    func press(_ entityId: String) {
        guard let call = ServiceCall.press(entityId, state: states[entityId]?.state, access: bundle.access)
        else { return }
        run(call)
    }

    func toggleLights() {
        guard let call = ServiceCall.lightsToggle(lights, states: states) else { return }
        run(call)
    }

    func setBrightness(_ light: String, percent: Int) {
        run(ServiceCall(domain: "light", service: "turn_on", entityIds: [light],
                        data: ["brightness_pct": Double(min(100, max(1, percent))), "transition": 0.5]))
    }

    private func run(_ call: ServiceCall) {
        Task {
            guard let answer = await hub.call(call) else {
                say(TVL10n.didNotWork, TVL10n.serverNotAnswering)
                return
            }
            if answer["ok"].bool != true {
                say(TVL10n.didNotWork, answer["error"].str)
            }
        }
    }

    /// One of the home screen's one-press buttons: the server runs it.
    func run(_ action: QuickAction) {
        if !hub.action("button", data: ["action": action.action]) {
            say(TVL10n.didNotWork, TVL10n.serverNotAnswering)
        }
    }

    /// Play or pause whatever is playing: music mode's session, else the speaker.
    func playPause() {
        guard let card = nowPlaying() else { return }
        switch card.source {
        case .session: music("/transport", MusicLogic.transportBody("toggle"))
        case .speaker(let id):
            run(ServiceCall(domain: "media_player", service: "media_play_pause", entityIds: [id]))
        }
    }

    func skip(next: Bool) {
        guard let card = nowPlaying() else { return }
        switch card.source {
        case .session: music("/transport", MusicLogic.transportBody(next ? "next" : "previous"))
        case .speaker(let id):
            run(ServiceCall(domain: "media_player",
                            service: next ? "media_next_track" : "media_previous_track", entityIds: [id]))
        }
    }

    /// A music mode call; the reply's session is shown at once, a refusal is said.
    func music(_ path: String, _ body: [String: Any]) {
        guard bundle.access.musicFull else {
            say(TVL10n.musicMode, TVL10n.musicNotYours)
            return
        }
        Task {
            switch await server.music(path, body: body) {
            case .ok(let next):
                if let next { take(next) }
            case .refused(let words):
                say(TVL10n.musicMode, words ?? TVL10n.musicRefused)
            case .unreachable:
                say(TVL10n.musicMode, TVL10n.serverNotAnswering)
            }
        }
    }

    // MARK: the library and the queue

    /// Whether this TV can search the library: the house has Music Assistant
    /// and the TV may at least add songs.
    var canSearchMusic: Bool {
        !config.maEntry.isEmpty && (bundle.access.musicFull || bundle.access.musicCanAdd)
    }

    /// Search the library; nil when the search got no answer.
    func searchMusic(_ query: String) async -> [MusicGroup]? {
        guard let message = MusicLibrary.searchMessage(entry: config.maEntry, query: query) else { return [] }
        return MusicLibrary.groups(await hub.request(message, timeout: 30))
    }

    /// What Select offers on a search result, here and now.
    func picks(_ item: MusicItem) -> [MusicPick] {
        MusicLibrary.picks(item, session: session, access: bundle.access,
                           speaker: MusicLibrary.defaultSpeaker(config, states: states))
    }

    /// Play a search result the way that was picked.
    func play(_ item: MusicItem, _ pick: MusicPick) {
        switch pick {
        case .session(let enqueue):
            Task {
                let reply = await server.musicReply("/play", body: MusicLibrary.playBody(uri: item.uri, enqueue: enqueue))
                switch reply.answer {
                case .ok(let next):
                    if let next { take(next) }
                    if enqueue != "play" {
                        say(item.name, MusicLibrary.addedPosition(reply.body).map(TVL10n.musicAddedPlace) ?? TVL10n.musicAdded)
                    }
                case .refused(let words):
                    say(TVL10n.musicMode, words ?? TVL10n.musicRefused)
                case .unreachable:
                    say(TVL10n.musicMode, TVL10n.serverNotAnswering)
                }
            }
        case .speaker(let speaker, let enqueue):
            Task {
                let answer = await hub.request(MusicLibrary.playMessage(item, speaker: speaker, enqueue: enqueue))
                if answer?["ok"].bool == true {
                    say(item.name, enqueue == "replace" ? TVL10n.musicSent : TVL10n.musicAdded)
                } else {
                    say(TVL10n.didNotWork, answer?["error"].string ?? TVL10n.serverNotAnswering)
                }
            }
        }
    }

    /// A queued song's option (play now, next, up, down, remove).
    func queue(_ action: QueueAction, index: Int) {
        guard let session, let body = MusicLibrary.queueBody(session, index: index, action: action) else { return }
        music("/queue", body)
    }

    func clearQueue() {
        music("/queue", MusicLibrary.clearBody)
    }

    func stepVolume(up: Bool, room: MusicRoom? = nil) {
        guard var current = session, current.active else { return }
        if let room, let index = current.rooms.firstIndex(where: { $0.id == room.id }) {
            let level = MusicLogic.stepVolume(current.rooms[index].volume ?? 0, up: up)
            current.rooms[index].volume = level
            session = current
            music("/volume", MusicLogic.volumeBody(level, room: room.id))
        } else {
            let level = MusicLogic.stepVolume(current.volume, up: up)
            current.volume = level
            session = current
            music("/volume", MusicLogic.volumeBody(level))
        }
    }

    // MARK: the Top Shelf

    private func writeShelf() {
        shelf?.update(from: self)
    }
}
