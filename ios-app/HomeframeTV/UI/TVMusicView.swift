import SwiftUI

/// Music: what is playing, the remote's transport, and music mode's rooms
/// (MusicModeUi.kt, over the same `/api/music/mode` calls). The TV makes no
/// sound of its own: the rooms' speakers play. The queue and the library's
/// search open over it (TVMusicLibraryView.swift); the playlists' own pane is
/// not in this version.
struct TVMusicView: View {
    /// What opens over the music screen.
    enum Panel: String, Identifiable {
        case rooms, queue, search
        var id: String { rawValue }
    }

    @ObservedObject var house: TVHouse
    @State private var panel: Panel?
    @FocusState private var focus: String?

    var body: some View {
        ZStack {
            backdrop
            if let session = house.session, session.active, let np = session.nowPlaying {
                sessionView(session, np)
            } else if let card = house.nowPlaying() {
                speakerView(card)
            } else {
                idleView
            }
        }
        .onPlayPauseCommand { house.playPause() }
        .fullScreenCover(item: $panel) { panel in
            Group {
                switch panel {
                case .rooms: TVMusicRoomsView(house: house)
                case .queue: TVMusicQueueView(house: house)
                case .search: TVMusicSearchView(house: house)
                }
            }
            .tvBanner(house)
        }
        .task { await house.refreshMusic() }
        .toolbar(.hidden, for: .navigationBar)
    }

    private var backdrop: some View {
        ZStack {
            Color(red: 0.03, green: 0.05, blue: 0.08)
            RadialGradient(colors: [Color(red: 0.36, green: 0.29, blue: 0.12).opacity(0.75), .clear],
                           center: UnitPoint(x: 0.62, y: 0.45), startRadius: 0, endRadius: 900)
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }

    private func cover(_ image: String?) -> some View {
        TVRemoteImage(url: house.server.url(path: image), server: house.server) {
            ZStack {
                LinearGradient(colors: [Color(red: 0.10, green: 0.18, blue: 0.22), Color(red: 0.07, green: 0.11, blue: 0.14)],
                               startPoint: .top, endPoint: .bottom)
                Image(systemName: "music.note").font(.system(size: 150, weight: .light))
                    .foregroundStyle(.white.opacity(0.35))
            }
        }
        .frame(width: 520, height: 520)
        .clipShape(RoundedRectangle(cornerRadius: 28, style: .continuous))
        .shadow(color: .black.opacity(0.4), radius: 40, y: 20)
        .accessibilityHidden(true)
    }

    private func sessionView(_ session: MusicSession, _ np: MusicNowPlaying) -> some View {
        let full = house.bundle.access.musicFull
        return VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 64) {
                cover(np.image)
                VStack(alignment: .leading, spacing: 0) {
                    Text("\(TVL10n.musicMode.uppercased())  ·  \(MusicLogic.roomNames(session).joined(separator: " + "))")
                        .font(TVStyle.font(25, .semibold)).kerning(1)
                        .foregroundStyle(TVStyle.sub).lineLimit(1)
                    Text(np.title.isEmpty ? TVL10n.musicNothing : np.title)
                        .font(TVStyle.font(68, .light)).foregroundStyle(.white)
                        .lineLimit(1).minimumScaleFactor(0.6)
                        .padding(.top, 8)
                        .accessibilityIdentifier("music-title")
                    Text(np.artist).font(TVStyle.font(40)).foregroundStyle(.white.opacity(0.9)).lineLimit(1)
                    Text(np.album).font(TVStyle.font(30)).foregroundStyle(TVStyle.sub).lineLimit(1)
                    ProgressLine(np: np, offset: house.clockOffset).padding(.top, 26)
                    HStack(spacing: 22) {
                        TVRoundButton(symbol: "backward.fill", label: TVL10n.previous) { house.skip(next: false) }
                            .focused($focus, equals: "previous")
                        TVRoundButton(symbol: np.playing ? "pause.fill" : "play.fill",
                                      label: np.playing ? TVL10n.pause : TVL10n.play, size: 110, prominent: true) {
                            house.playPause()
                        }
                        .focused($focus, equals: "play")
                        .accessibilityIdentifier("music-play")
                        TVRoundButton(symbol: "forward.fill", label: TVL10n.next) { house.skip(next: true) }
                        TVPillButton(title: TVL10n.shuffle(session.shuffle ? TVL10n.stateOn : TVL10n.stateOff),
                                     symbol: nil, active: session.shuffle) {
                            house.music("/mode", ["shuffle": !session.shuffle])
                        }
                        .padding(.leading, 18)
                        TVPillButton(title: TVL10n.repeatMode(repeatWord(session.repeat)), symbol: nil,
                                     active: session.repeat != "off") {
                            house.music("/mode", ["repeat": MusicLogic.nextRepeat(session.repeat)])
                        }
                    }
                    .padding(.top, 26)
                    .disabled(!full)
                    .focusSection()
                    upNext(session).padding(.top, 30)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            Spacer(minLength: 20)
            HStack(spacing: 22) {
                TVPillButton(title: TVL10n.volumeDown, symbol: "speaker.minus.fill") { house.stepVolume(up: false) }
                Text(TVL10n.volumeLevel(session.volume))
                    .font(TVStyle.font(30, .semibold)).foregroundStyle(.white)
                    .frame(minWidth: 190)
                    .accessibilityIdentifier("music-volume")
                TVPillButton(title: TVL10n.volumeUp, symbol: "speaker.plus.fill") { house.stepVolume(up: true) }
            }
            .disabled(!full)
            .focusSection()
            HStack(spacing: 22) {
                TVPillButton(title: TVL10n.roomsAndVolume, symbol: "hifispeaker.2.fill") { panel = .rooms }
                    .disabled(!full)
                    .accessibilityIdentifier("music-rooms")
                // A guest's TV keeps these two: it sees the queue, and may add songs to it.
                TVPillButton(title: TVL10n.queue, symbol: "list.bullet") { panel = .queue }
                    .focused($focus, equals: "queue")
                    .accessibilityIdentifier("music-queue")
                if house.canSearchMusic {
                    TVPillButton(title: full ? TVL10n.search : TVL10n.addSongs, symbol: "magnifyingglass") {
                        panel = .search
                    }
                    .accessibilityIdentifier("music-search")
                }
                TVPillButton(title: TVL10n.endMusicMode, symbol: nil) { house.music("/end", [:]) }
                    .disabled(!full)
                    .padding(.leading, 18)
            }
            .focusSection()
            .padding(.top, 18)
            TVHint(words: full ? TVL10n.musicHint : TVL10n.musicNotYours).padding(.top, 18)
        }
        .padding(.horizontal, TVStyle.marginX)
        .padding(.vertical, TVStyle.marginY)
        .defaultFocus($focus, full ? "play" : "queue")
    }

    private func upNext(_ session: MusicSession) -> some View {
        let next = MusicLogic.upNext(session, count: 3)
        return VStack(alignment: .leading, spacing: 10) {
            if !next.isEmpty {
                Text(TVL10n.upNext.uppercased())
                    .font(TVStyle.font(23, .semibold)).kerning(1.2).foregroundStyle(TVStyle.sub)
                ForEach(next) { track in
                    HStack(spacing: 14) {
                        Text(track.title).font(TVStyle.font(29)).foregroundStyle(.white).lineLimit(1)
                        Text(track.artist).font(TVStyle.font(26)).foregroundStyle(TVStyle.sub).lineLimit(1)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }

    private func repeatWord(_ mode: String) -> String {
        switch mode {
        case "one": return TVL10n.repeatOne
        case "all": return TVL10n.repeatAll
        default: return TVL10n.stateOff
        }
    }

    /// A speaker is playing and music mode is not on: the song, the remote's
    /// three buttons, and the way into music mode.
    private func speakerView(_ card: NowPlayingCard) -> some View {
        HStack(alignment: .center, spacing: 64) {
            cover(nil)
            VStack(alignment: .leading, spacing: 10) {
                Text(TVL10n.nowPlayingIn(card.rooms.joined(separator: " + ")).uppercased())
                    .font(TVStyle.font(25, .semibold)).kerning(1).foregroundStyle(TVStyle.sub)
                Text(card.title).font(TVStyle.font(68, .light)).foregroundStyle(.white)
                    .lineLimit(1).minimumScaleFactor(0.6)
                    .accessibilityIdentifier("music-title")
                Text(card.artist).font(TVStyle.font(40)).foregroundStyle(.white.opacity(0.9))
                HStack(spacing: 22) {
                    TVRoundButton(symbol: "backward.fill", label: TVL10n.previous) { house.skip(next: false) }
                    TVRoundButton(symbol: card.playing ? "pause.fill" : "play.fill",
                                  label: card.playing ? TVL10n.pause : TVL10n.play, size: 110, prominent: true) {
                        house.playPause()
                    }
                    .focused($focus, equals: "play")
                    TVRoundButton(symbol: "forward.fill", label: TVL10n.next) { house.skip(next: true) }
                }
                .padding(.top, 26)
                startButtons.padding(.top, 26)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, TVStyle.marginX)
        .defaultFocus($focus, "play")
    }

    private var idleView: some View {
        VStack(spacing: 22) {
            Image(systemName: "music.note").font(.system(size: 90, weight: .light)).foregroundStyle(TVStyle.sub)
            Text(TVL10n.musicNothing).font(TVStyle.font(48, .light)).foregroundStyle(.white)
            Text(TVL10n.musicNothingHint).font(TVStyle.body).foregroundStyle(TVStyle.sub)
                .multilineTextAlignment(.center).frame(maxWidth: 1000)
            startButtons.padding(.top, 10)
        }
        .accessibilityIdentifier("music-idle")
    }

    /// Start music mode in this room or everywhere (only with rooms the server
    /// knows of), and search the library for something to play.
    @ViewBuilder private var startButtons: some View {
        let rooms = house.session?.rooms ?? []
        if house.bundle.access.musicFull, !rooms.isEmpty || house.canSearchMusic {
            HStack(spacing: 22) {
                if house.canSearchMusic {
                    TVPillButton(title: TVL10n.search, symbol: "magnifyingglass") { panel = .search }
                        .accessibilityIdentifier("music-search")
                }
                if !rooms.isEmpty { startRooms }
            }
        }
    }

    @ViewBuilder private var startRooms: some View {
        if let mine = MusicLogic.myRoom(house.session, tvId: house.tvId), mine.available {
            TVPillButton(title: TVL10n.musicStartHere(mine.name), symbol: "music.note.house.fill") {
                house.music("/start", MusicLogic.startBody(room: mine.id))
            }
        }
        TVPillButton(title: TVL10n.musicStartEverywhere, symbol: "house.fill") {
            house.music("/start", MusicLogic.startBody(room: nil))
        }
        .accessibilityIdentifier("music-start-all")
    }
}

/// Where the track is, drawn each second from the server's last report.
private struct ProgressLine: View {
    let np: MusicNowPlaying
    let offset: Double

    var body: some View {
        TVClock(seconds: 1) { now in
            let position = MusicLogic.livePosition(np, now: now, offset: offset)
            let fraction = np.duration > 0 ? position / np.duration : 0
            VStack(spacing: 8) {
                GeometryReader { geometry in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Color.white.opacity(0.22))
                        Capsule().fill(Color.white).frame(width: max(8, geometry.size.width * fraction))
                    }
                }
                .frame(height: 8)
                HStack {
                    Text(MusicLogic.clock(position))
                    Spacer()
                    if np.duration > 0 { Text("-" + MusicLogic.clock(np.duration - position)) }
                }
                .font(TVStyle.font(25).monospacedDigit())
                .foregroundStyle(TVStyle.sub)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(TVL10n.musicPosition(MusicLogic.clock(position), MusicLogic.clock(np.duration)))
        }
    }
}

/// Music mode's rooms: Select puts a room in or takes it out; a room that is
/// playing has a quieter and a louder button beside it.
struct TVMusicRoomsView: View {
    @ObservedObject var house: TVHouse
    @FocusState private var focus: String?

    var body: some View {
        let rooms = house.session?.rooms ?? []
        ZStack {
            Color(red: 0.04, green: 0.06, blue: 0.09).ignoresSafeArea()
            VStack(alignment: .leading, spacing: 30) {
                TVScreenTitle(title: TVL10n.roomsAndVolume)
                ScrollView {
                    VStack(spacing: 20) {
                        ForEach(rooms) { room in
                            HStack(spacing: 18) {
                                Button { house.music("/rooms", MusicLogic.roomsBody(room)) } label: {
                                    HStack(spacing: 22) {
                                        Image(systemName: room.inSession ? "checkmark.circle.fill" : "circle")
                                            .font(.system(size: 34)).frame(width: 48)
                                        Text(room.name).font(TVStyle.font(34, .medium)).lineLimit(1)
                                        Spacer()
                                        Text(detail(room)).font(TVStyle.font(30)).opacity(0.8)
                                    }
                                    .padding(.horizontal, 30)
                                    .frame(height: 96)
                                }
                                .buttonStyle(TVButtonStyle(radius: 22, active: room.inSession, grow: 1.025))
                                .disabled(!room.available)
                                .focused($focus, equals: room.id)
                                .accessibilityLabel("\(room.name), \(detail(room))")
                                .accessibilityIdentifier("room-\(room.id)")
                                TVLevelButtons(
                                    shown: room.inSession && room.available,
                                    down: TVL10n.roomQuieter(room.name), up: TVL10n.roomLouder(room.name),
                                    downSymbol: "speaker.minus.fill", upSymbol: "speaker.plus.fill"
                                ) { up in house.stepVolume(up: up, room: room) }
                            }
                            .focusSection()
                        }
                    }
                    .padding(.horizontal, 30).padding(.vertical, 20)
                }
                .padding(.horizontal, -30)
                .scrollClipDisabled()
                TVHint(words: TVL10n.roomsHint)
            }
            .frame(width: 1150, alignment: .leading)
            .padding(.vertical, TVStyle.marginY)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, TVStyle.marginX + 40)
        }
    }

    private func detail(_ room: MusicRoom) -> String {
        if !room.available { return TVL10n.roomUnavailable }
        guard room.inSession else { return TVL10n.roomNotPlaying }
        if room.muted { return TVL10n.roomMuted }
        return room.volume.map { TVL10n.volumeLevel($0) } ?? TVL10n.roomPlaying
    }
}
