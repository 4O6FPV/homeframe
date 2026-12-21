import SwiftUI

/// The home screen: the day, who is home, this room's lights and scenes, and
/// what is playing, laid out like the Android TV app's (HomeUi.kt) without its
/// app launcher: tvOS has its own, and one app cannot start another.
struct TVHomeView: View {
    @ObservedObject var house: TVHouse

    private enum Spot: Hashable {
        case control(String)
        case nav(String)
    }

    @FocusState private var focus: Spot?
    @Namespace private var scope

    var body: some View {
        ZStack {
            wallpaper
            if house.ready {
                content
            } else {
                VStack(spacing: 24) {
                    ProgressView()
                    Text(TVL10n.connecting).font(TVStyle.body).foregroundStyle(.white)
                }
                .accessibilityIdentifier("connecting")
            }
        }
        .onPlayPauseCommand { house.playPause() }
        .toolbar(.hidden, for: .navigationBar)
    }

    private var wallpaper: some View {
        ZStack {
            TVGround()
            TVRemoteImage(url: house.wallpaperURL, server: house.server) { Color.clear }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .clipped()
                .ignoresSafeArea()
            // Dark where the words are: the clock's corner and the tiles' edge.
            LinearGradient(colors: [.black.opacity(0.55), .black.opacity(0.15), .black.opacity(0.7)],
                           startPoint: .top, endPoint: .bottom)
                .ignoresSafeArea()
        }
        .accessibilityHidden(true)
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 40) {
                TVClock { now in
                    VStack(alignment: .leading, spacing: 0) {
                        Text(TVFormat.clock(now))
                            .font(.system(size: 150, weight: .thin).monospacedDigit())
                            .foregroundStyle(.white)
                            .accessibilityIdentifier("home-clock")
                        Text(TVFormat.dayDate(now))
                            .font(TVStyle.font(38))
                            .foregroundStyle(TVStyle.sub)
                    }
                    .accessibilityElement(children: .combine)
                }
                Spacer(minLength: 0)
                VStack(alignment: .trailing, spacing: 14) {
                    if let weather = house.weather { WeatherBlock(weather: weather, night: house.night) }
                    ForEach(house.bundle.notes.prefix(2), id: \.self) { note in
                        Label(note, systemImage: "pencil.line")
                            .font(TVStyle.font(28))
                            .foregroundStyle(.white)
                            .lineLimit(1)
                            .padding(.horizontal, 24).padding(.vertical, 12)
                            .background(TVStyle.glass, in: Capsule())
                    }
                }
                .frame(maxWidth: 760, alignment: .trailing)
            }
            Spacer(minLength: 24)
            HStack(alignment: .top, spacing: 28) {
                TVClock { now in UpNextCard(house: house, now: now) }
                    .frame(width: 520)
                TVClock { now in AtHomeCard(house: house, now: now) }
                    .frame(width: 520)
                Spacer(minLength: 0)
                TVClock { now in
                    if let card = house.nowPlaying(now: now) {
                        NowPlayingBlock(card: card, house: house)
                            .frame(width: 600)
                    }
                }
            }
            .focusSection()
            Spacer(minLength: 24)
            tiles
        }
        .padding(.horizontal, TVStyle.marginX)
        .padding(.top, TVStyle.marginY - 20)
        .padding(.bottom, TVStyle.marginY)
        .focusScope(scope)
    }

    /// This room's controls, then the app's screens: two rows the remote walks
    /// left and right, each remembering where it was left.
    private var tiles: some View {
        VStack(alignment: .leading, spacing: 22) {
            let lights = house.lights
            let controls = house.config.quickControls
            let actions = HomeLogic.quickActions(house.config, lights: house.lights)
            if !lights.isEmpty || !controls.isEmpty || !actions.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 24) {
                        if !lights.isEmpty {
                            TVTile(symbol: lights.contains { house.states[$0]?.state == "on" } ? "lightbulb.fill" : "lightbulb",
                                   title: TVL10n.lights,
                                   detail: HomeLogic.lightsSummary(lights, states: house.states),
                                   active: lights.contains { house.states[$0]?.state == "on" }) {
                                house.show(.lights)
                            }
                            .focused($focus, equals: .control("lights"))
                            .accessibilityIdentifier("tile-lights")
                        }
                        ForEach(controls, id: \.self) { id in
                            let state = house.states[id]
                            let on = ["on", "open", "unlocked", "playing"].contains(state?.state ?? "")
                            TVTile(symbol: HomeLogic.controlSymbol(id, on: on),
                                   title: house.config.entities.label(id, house.states),
                                   detail: HomeLogic.controlState(state), active: on) {
                                house.press(id)
                            }
                            .disabled(!house.bundle.access.maySwitch(id))
                            .focused($focus, equals: .control(id))
                        }
                        ForEach(actions) { action in
                            TVTile(symbol: "bolt.fill", title: action.label) { house.run(action) }
                                .focused($focus, equals: .control(action.id))
                        }
                    }
                    .padding(.horizontal, 20).padding(.vertical, 18)
                }
                .padding(.horizontal, -20).padding(.vertical, -18)
                .scrollClipDisabled()
                .focusSection()
            }
            HStack(spacing: 24) {
                if !house.config.cameras.isEmpty || !house.config.cameraMessage.isEmpty {
                    TVTile(symbol: "video.fill", title: TVL10n.cameras,
                           detail: house.config.cameras.isEmpty ? "" : TVL10n.cameraCount(house.config.cameras.count)) {
                        house.show(.cameras)
                    }
                    .focused($focus, equals: .nav("cameras"))
                    .accessibilityIdentifier("tile-cameras")
                }
                if house.bundle.access.musicVisible {
                    TVTile(symbol: "music.note", title: TVL10n.music,
                           detail: house.session?.active == true ? TVL10n.musicModeOn : "") {
                        house.show(.music)
                    }
                    .focused($focus, equals: .nav("music"))
                    .accessibilityIdentifier("tile-music")
                }
                TVTile(symbol: "sun.horizon.fill", title: TVL10n.brief) { house.show(.brief) }
                    .focused($focus, equals: .nav("brief"))
                    .accessibilityIdentifier("tile-brief")
                TVTile(symbol: "checklist", title: TVL10n.lists) { house.openLists() }
                    .focused($focus, equals: .nav("lists"))
                    .accessibilityIdentifier("tile-lists")
                TVTile(symbol: "gearshape.fill", title: TVL10n.settings) { house.show(.settings) }
                    .focused($focus, equals: .nav("settings"))
                    .accessibilityIdentifier("tile-settings")
            }
            .focusSection()
        }
        .defaultFocus($focus, house.lights.isEmpty ? .nav("brief") : .control("lights"))
    }
}

private struct WeatherBlock: View {
    let weather: Weather
    let night: Bool

    var body: some View {
        HStack(spacing: 22) {
            Image(systemName: HomeLogic.conditionSymbol(weather.condition, night: night))
                .symbolRenderingMode(.multicolor)
                .font(.system(size: 70))
            VStack(alignment: .leading, spacing: 2) {
                Text(HomeLogic.degrees(weather.temp))
                    .font(.system(size: 70, weight: .light))
                    .foregroundStyle(.white)
                HStack(spacing: 10) {
                    Text(HomeLogic.conditionLabel(weather.condition))
                    if let today = weather.today {
                        Text("·")
                        Text("\(HomeLogic.degrees(today.high)) / \(HomeLogic.degrees(today.low))")
                    }
                }
                .font(TVStyle.font(27))
                .foregroundStyle(TVStyle.sub)
            }
        }
        .padding(.horizontal, 30).padding(.vertical, 18)
        .background(TVStyle.glass, in: RoundedRectangle(cornerRadius: TVStyle.radius, style: .continuous))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("home-weather")
    }
}

private struct UpNextCard: View {
    @ObservedObject var house: TVHouse
    let now: Date

    var body: some View {
        let trip = house.bundle.trip
        let events = HomeLogic.upNext(house.events, hide: house.config.calendarHide, now: now,
                                      limit: trip.isEmpty ? 3 : 2)
        if !events.isEmpty || !trip.isEmpty {
            TVCard(title: TVL10n.upNext) {
                if !trip.isEmpty {
                    row(title: trip, when: "", symbol: "airplane")
                }
                ForEach(events) { event in
                    let whose = house.config.calendarNames["calendar." + event.calendar] ?? ""
                    row(title: HomeLogic.title(event) + (whose.isEmpty ? "" : "  ·  \(whose)"),
                        when: TVFormat.when(event, now: now), symbol: nil)
                }
            }
            .accessibilityIdentifier("home-upnext")
        }
    }

    private func row(title: String, when: String, symbol: String?) -> some View {
        HStack(spacing: 18) {
            RoundedRectangle(cornerRadius: 3).fill(Theme.accent).frame(width: 6, height: when.isEmpty ? 36 : 62)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 10) {
                    if let symbol { Image(systemName: symbol) }
                    Text(title).lineLimit(1)
                }
                .font(TVStyle.font(31)).foregroundStyle(.white)
                if !when.isEmpty {
                    Text(when).font(TVStyle.font(25)).foregroundStyle(TVStyle.sub)
                }
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct AtHomeCard: View {
    @ObservedObject var house: TVHouse
    let now: Date

    var body: some View {
        let lines = HomeLogic.infoLines(house.config, states: house.states,
                                        hour: Calendar.current.component(.hour, from: now), playing: false)
        if !lines.isEmpty {
            TVCard(title: TVL10n.atHome) {
                ForEach(lines) { line in
                    HStack(spacing: 16) {
                        Image(systemName: line.symbol)
                            .font(.system(size: 24))
                            .frame(width: 34)
                            .foregroundStyle(line.alert ? Theme.accent : TVStyle.sub)
                        Text(line.text)
                            .font(TVStyle.font(29))
                            .foregroundStyle(line.alert ? Theme.accent : .white)
                            .lineLimit(1)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .accessibilityIdentifier("home-athome")
        }
    }
}

/// What is playing, with the remote's three buttons; the song itself opens music.
private struct NowPlayingBlock: View {
    let card: NowPlayingCard
    @ObservedObject var house: TVHouse

    var body: some View {
        TVCard(title: TVL10n.nowPlayingIn(card.rooms.joined(separator: " + "))) {
            Button { house.show(.music) } label: {
                HStack(spacing: 20) {
                    TVRemoteImage(url: house.server.url(path: card.image), server: house.server) {
                        ZStack {
                            Color.white.opacity(0.12)
                            Image(systemName: "music.note").font(.system(size: 36))
                        }
                    }
                    .frame(width: 96, height: 96)
                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                    VStack(alignment: .leading, spacing: 2) {
                        Text(card.title).font(TVStyle.font(32, .semibold)).lineLimit(1)
                        if !card.artist.isEmpty {
                            Text(card.artist).font(TVStyle.font(26)).opacity(0.75).lineLimit(1)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .buttonStyle(TVButtonStyle(radius: 18))
            .accessibilityLabel(TVL10n.openMusic(card.title))
            .accessibilityIdentifier("home-nowplaying")
            HStack(spacing: 20) {
                TVRoundButton(symbol: "backward.fill", label: TVL10n.previous, size: 72) { house.skip(next: false) }
                TVRoundButton(symbol: card.playing ? "pause.fill" : "play.fill",
                              label: card.playing ? TVL10n.pause : TVL10n.play, size: 72, prominent: true) {
                    house.playPause()
                }
                TVRoundButton(symbol: "forward.fill", label: TVL10n.next, size: 72) { house.skip(next: true) }
            }
            .padding(.top, 6)
            .disabled(!house.bundle.access.musicFull)
        }
        .focusSection()
    }
}
