import SwiftUI

/// Music mode's queue (MusicModeUi.kt `QueuePanel`): Select on a song asks
/// what to do with it (play now, play next, move, remove). A guest's TV only
/// looks. The arrows only ever move the focus.
struct TVMusicQueueView: View {
    @ObservedObject var house: TVHouse
    /// The song whose options are asked, by its id: the queue may change under the question.
    @State private var asked: String?
    @State private var confirmClear = false
    @FocusState private var focus: String?

    var body: some View {
        let session = house.session ?? MusicSession()
        let full = house.bundle.access.musicFull
        ZStack {
            Color(red: 0.04, green: 0.06, blue: 0.09).ignoresSafeArea()
            VStack(alignment: .leading, spacing: 30) {
                TVScreenTitle(title: TVL10n.queue, detail: detail(session))
                if session.queue.isEmpty {
                    Text(house.bundle.access.musicCanAdd ? TVL10n.queueEmptyGuest : TVL10n.queueEmpty)
                        .font(TVStyle.body).foregroundStyle(TVStyle.sub)
                        .accessibilityIdentifier("queue-empty")
                    Spacer()
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 14) {
                            ForEach(Array(session.queue.enumerated()), id: \.element.id) { index, track in
                                row(track, index: index, session: session)
                            }
                            if full {
                                TVPillButton(title: TVL10n.queueClear, symbol: "trash") { confirmClear = true }
                                    .padding(.top, 16)
                                    .focused($focus, equals: "_clear")
                                    .accessibilityIdentifier("queue-clear")
                            }
                        }
                        .padding(.horizontal, 30).padding(.vertical, 20)
                    }
                    .padding(.horizontal, -30)
                    .scrollClipDisabled()
                }
                TVHint(words: full ? TVL10n.queueHint : TVL10n.queueHintGuest)
            }
            .frame(width: 1250, alignment: .leading)
            .padding(.vertical, TVStyle.marginY)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, TVStyle.marginX + 40)
        }
        .defaultFocus($focus, MusicLibrary.queueStart(session))
        .onPlayPauseCommand { house.playPause() }
        .confirmationDialog(askedTitle(session), isPresented: askedShown, titleVisibility: .visible) {
            if let index = session.queue.firstIndex(where: { $0.id == asked }) {
                let actions = MusicLibrary.queueActions(session, index: index, access: house.bundle.access)
                ForEach(actions, id: \.rawValue) { action in
                    Button(label(action)) { house.queue(action, index: index) }
                }
                if actions.isEmpty { Button(TVL10n.queueKeepPlaying) {} }
            }
            Button(TVL10n.cancel, role: .cancel) {}
        }
        .confirmationDialog(TVL10n.queueClearAsk, isPresented: $confirmClear, titleVisibility: .visible) {
            Button(TVL10n.queueKeep, role: .cancel) {}
            Button(TVL10n.queueClear, role: .destructive) { house.clearQueue() }
        }
    }

    private var askedShown: Binding<Bool> {
        Binding(get: { asked != nil }, set: { if !$0 { asked = nil } })
    }

    private func askedTitle(_ session: MusicSession) -> String {
        guard let track = session.queue.first(where: { $0.id == asked }) else { return TVL10n.queue }
        return track.artist.isEmpty ? track.title : "\(track.title)  ·  \(track.artist)"
    }

    private func detail(_ session: MusicSession) -> String {
        if session.queueTotal > session.queue.count {
            return TVL10n.queueShowing(session.queue.count, session.queueTotal)
        }
        return MusicLibrary.queuePosition(session).map { TVL10n.queuePlace($0.place, $0.total) } ?? ""
    }

    private func note(_ index: Int, _ session: MusicSession) -> String? {
        if index == session.queueIndex { return TVL10n.queueNow }
        return index < session.queueIndex ? TVL10n.queuePlayed : nil
    }

    private func row(_ track: MusicTrack, index: Int, session: MusicSession) -> some View {
        let note = note(index, session)
        let now = index == session.queueIndex
        return Button {
            // A guest's TV only looks: the queue's options are the hosts'.
            if house.bundle.access.musicFull { asked = track.id }
        } label: {
            HStack(spacing: 22) {
                Image(systemName: now ? "speaker.wave.2.fill" : "music.note")
                    .font(.system(size: 28)).frame(width: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text(track.title).font(TVStyle.font(32, .medium)).lineLimit(1)
                    if !track.artist.isEmpty {
                        Text(track.artist).font(TVStyle.font(26)).opacity(0.75).lineLimit(1)
                    }
                }
                Spacer()
                if let note { Text(note).font(TVStyle.font(26)).opacity(0.8) }
                if track.duration > 0 {
                    Text(MusicLogic.clock(track.duration)).font(TVStyle.font(26).monospacedDigit()).opacity(0.75)
                }
            }
            .padding(.horizontal, 30)
            .frame(height: 96)
            .opacity(index < session.queueIndex ? 0.6 : 1)
        }
        .buttonStyle(TVButtonStyle(radius: 22, active: now, grow: 1.025))
        .focused($focus, equals: track.id)
        .accessibilityLabel([track.title, track.artist, note ?? ""].filter { !$0.isEmpty }.joined(separator: ", "))
        .accessibilityIdentifier("queue-\(index)")
    }

    private func label(_ action: QueueAction) -> String {
        switch action {
        case .play: return TVL10n.pickPlayNow
        case .next: return TVL10n.pickPlayNext
        case .up: return TVL10n.queueMoveUp
        case .down: return TVL10n.queueMoveDown
        case .remove: return TVL10n.queueRemove
        }
    }
}

/// The library's search (MusicLibrary.kt `SearchPane`). Select on the box
/// opens tvOS's keyboard, with its dictation; the keyboard's Done searches.
/// Select on a result asks how to play it: into music mode's queue while it is
/// on, else on this room's speaker. A guest's TV adds songs, one at a time.
struct TVMusicSearchView: View {
    @ObservedObject var house: TVHouse
    @State private var query = ""
    /// What was last searched for, and what came back (nil: no answer).
    @State private var searched = ""
    @State private var results: [MusicGroup]?
    @State private var busy = false
    @State private var failed = false
    @State private var picked: MusicItem?
    @FocusState private var focus: String?

    var body: some View {
        let full = house.bundle.access.musicFull
        ZStack {
            Color(red: 0.04, green: 0.06, blue: 0.09).ignoresSafeArea()
            VStack(alignment: .leading, spacing: 26) {
                TVScreenTitle(title: full ? TVL10n.search : TVL10n.addSongs)
                TextField(TVL10n.searchPrompt, text: $query)
                    .font(TVStyle.font(34))
                    .focused($focus, equals: "_box")
                    .onSubmit { search() }
                    .frame(maxWidth: 1100)
                    .accessibilityIdentifier("search-box")
                    .focusSection()
                found
                TVHint(words: full ? TVL10n.searchHint : TVL10n.searchHintGuest)
            }
            .padding(.horizontal, TVStyle.marginX + 40)
            .padding(.vertical, TVStyle.marginY)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .defaultFocus($focus, "_box")
        .onPlayPauseCommand { house.playPause() }
        .confirmationDialog(picked?.name ?? "", isPresented: pickedShown, titleVisibility: .visible) {
            if let item = picked {
                ForEach(Array(house.picks(item).enumerated()), id: \.offset) { _, pick in
                    Button(label(pick)) { house.play(item, pick) }
                }
            }
            Button(TVL10n.cancel, role: .cancel) {}
        }
    }

    private var pickedShown: Binding<Bool> {
        Binding(get: { picked != nil }, set: { if !$0 { picked = nil } })
    }

    @ViewBuilder private var found: some View {
        if busy {
            HStack(spacing: 18) {
                ProgressView()
                Text(TVL10n.searchSearching).font(TVStyle.body).foregroundStyle(TVStyle.sub)
            }
            .frame(maxHeight: .infinity, alignment: .top)
        } else if failed {
            Text(TVL10n.searchFailed).font(TVStyle.body).foregroundStyle(TVStyle.sub)
                .frame(maxHeight: .infinity, alignment: .top)
                .accessibilityIdentifier("search-failed")
        } else if let results, results.isEmpty {
            Text(TVL10n.searchNothing(searched)).font(TVStyle.body).foregroundStyle(TVStyle.sub)
                .frame(maxHeight: .infinity, alignment: .top)
                .accessibilityIdentifier("search-nothing")
        } else if let results {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    ForEach(results) { group in
                        VStack(alignment: .leading, spacing: 10) {
                            Text(heading(group.id).uppercased())
                                .font(TVStyle.font(23, .semibold)).kerning(1.2).foregroundStyle(TVStyle.sub)
                                .accessibilityAddTraits(.isHeader)
                            ScrollView(.horizontal) {
                                HStack(alignment: .top, spacing: 28) {
                                    ForEach(group.items) { item in card(item, group: group.id) }
                                }
                                .padding(.horizontal, 30).padding(.vertical, 18)
                            }
                            .padding(.horizontal, -30)
                            .scrollClipDisabled()
                            .focusSection()
                        }
                    }
                }
                .padding(.vertical, 10)
                .padding(.horizontal, 30)
            }
            // Clipped top and bottom (the box above, the hint below); the rows keep
            // their own margin, so a card that grows under the focus is not cut.
            .padding(.horizontal, -30)
        } else {
            Spacer()
        }
    }

    private func key(_ item: MusicItem, group: String) -> String { "\(group)|\(item.uri)" }

    private func card(_ item: MusicItem, group: String) -> some View {
        Button { choose(item) } label: {
            VStack(alignment: .leading, spacing: 8) {
                TVRemoteImage(url: MusicLibrary.coverURL(hub: house.server.hub, image: item.image),
                              server: house.server) {
                    ZStack {
                        Color.white.opacity(0.08)
                        Image(systemName: item.type == "artist" ? "person.fill" : "music.note")
                            .font(.system(size: 60, weight: .light)).opacity(0.5)
                    }
                }
                .frame(width: 170, height: 170)
                .clipShape(RoundedRectangle(cornerRadius: item.type == "artist" ? 85 : 14, style: .continuous))
                Text(item.name).font(TVStyle.font(26, .semibold)).lineLimit(1)
                Text(item.subtitle.isEmpty ? " " : item.subtitle).font(TVStyle.font(25)).opacity(0.75).lineLimit(1)
            }
            .padding(14)
            .frame(width: 198, alignment: .leading)
        }
        .buttonStyle(TVButtonStyle(radius: 22, grow: 1.05))
        .focused($focus, equals: key(item, group: group))
        .accessibilityLabel(item.subtitle.isEmpty ? item.name : "\(item.name), \(item.subtitle)")
        .accessibilityIdentifier("result-\(group)-\(item.uri)")
    }

    private func search() {
        let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty, !busy else { return }
        busy = true
        failed = false
        Task {
            let answer = await house.searchMusic(words)
            busy = false
            searched = words
            failed = answer == nil
            results = answer
            // The results take the focus once they are there (and the keyboard has gone).
            if let group = answer?.first, let item = group.items.first {
                try? await Task.sleep(nanoseconds: 800_000_000)
                if focus == "_box" || focus == nil { focus = key(item, group: group.id) }
            }
        }
    }

    private func choose(_ item: MusicItem) {
        if house.picks(item).isEmpty {
            house.say(item.name, words(MusicLibrary.whyNot(item, session: house.session, access: house.bundle.access)))
        } else {
            picked = item
        }
    }

    private func words(_ refusal: MusicLibrary.Refusal) -> String {
        switch refusal {
        case .notPlaying: return TVL10n.pickNotPlaying
        case .songsOnly: return TVL10n.pickSongsOnly
        case .notAllowed: return TVL10n.pickNotAllowed
        case .noSpeaker: return TVL10n.pickNoSpeaker
        }
    }

    private func heading(_ group: String) -> String {
        switch group {
        case "playlists": return TVL10n.searchPlaylists
        case "artists": return TVL10n.searchArtists
        case "albums": return TVL10n.searchAlbums
        case "radio": return TVL10n.searchRadio
        default: return TVL10n.searchSongs
        }
    }

    private func label(_ pick: MusicPick) -> String {
        switch pick {
        case .session("play"): return TVL10n.pickPlayNow
        case .session("next"), .speaker(_, enqueue: "next"): return TVL10n.pickPlayNext
        case .session, .speaker(_, enqueue: "add"): return TVL10n.pickAdd
        case .speaker(let speaker, _):
            return house.states[speaker].map { TVL10n.pickPlayIn(MusicLogic.speakerName($0)) } ?? TVL10n.pickPlayHere
        }
    }
}
