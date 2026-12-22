import SwiftUI

/// The household inbox: what a shared photo, PDF or note proposes to add, to
/// approve, edit or reject one by one (the Android app's InboxActivity). The
/// server says per proposal whether this person may approve it.
struct InboxView: View {
    let sync: PersonalSync
    /// The item a notification was about: shown first.
    var focus: String?
    /// Shown as a sheet of its own: how to close it. Nil when pushed in the settings.
    var close: (() -> Void)?

    /// Nil while asking.
    @State private var entries: [InboxEntry]?
    @State private var away = false
    @State private var busy = false
    @State private var said: String?
    @State private var failed = false
    @State private var editing: Editing?
    @State private var choices = QuickChoices()
    @State private var chat: (link: ChatLink, signal: Bool)?

    struct Editing: Identifiable {
        let item: String
        let proposal: InboxProposal
        var id: String { item + "/" + proposal.id }
    }

    private var shown: [InboxEntry] {
        let waiting = (entries ?? []).filter { $0.proposals.contains(where: \.waiting) }
        return waiting.filter { $0.id == focus } + waiting.filter { $0.id != focus }
    }

    var body: some View {
        List {
            if let said {
                Section {
                    Text(said).foregroundColor(failed ? .red : .secondary).accessibilityIdentifier("inbox-said")
                }
            }
            if away {
                Section {
                    Text(InboxL10n.inboxOffline).foregroundColor(.secondary)
                    Button(InboxL10n.inboxRetry) { Task { await load() } }
                }
            } else if entries == nil {
                HStack(spacing: 12) {
                    ProgressView()
                    Text(InboxL10n.inboxLoading).foregroundColor(.secondary)
                }
            } else if shown.isEmpty {
                Text(InboxL10n.inboxNothing).foregroundColor(.secondary)
            } else {
                ForEach(shown) { entry in
                    Section {
                        if !entry.note.isEmpty { Text(entry.note).font(.footnote).foregroundColor(.secondary) }
                        ForEach(entry.proposals.filter(\.waiting)) { proposal in
                            row(entry, proposal)
                        }
                    } header: {
                        Text(heading(entry))
                    }
                }
            }
            Section {
                Button(InboxL10n.inboxSignalLink) { linkChat(signal: true) }
                    .disabled(busy)
                    .accessibilityIdentifier("inbox-link-signal")
                Button(InboxL10n.inboxTelegramLink) { linkChat(signal: false) }
                    .disabled(busy)
                    .accessibilityIdentifier("inbox-link-telegram")
            }
        }
        .alert(chat?.signal == false ? InboxL10n.inboxTelegramLink : InboxL10n.inboxSignalLink,
               isPresented: Binding(get: { chat != nil }, set: { if !$0 { chat = nil } })) {
            if let link = chat?.link.link {
                Button(chat?.signal == false ? InboxL10n.inboxTelegramOpen : InboxL10n.inboxSignalOpen) { UIApplication.shared.open(link) }
            }
            Button(InboxL10n.inboxClose, role: .cancel) {}
        } message: {
            if let chat {
                Text(chat.signal ? InboxL10n.inboxSignalCode(chat.link.number, chat.link.code)
                                 : InboxL10n.inboxTelegramCode(chat.link.number, chat.link.code))
            }
        }
        .navigationTitle(InboxL10n.inboxTitle)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if let close { Button(InboxL10n.inboxClose, action: close) }
            }
        }
        .sheet(item: $editing) { edit in
            InboxEditView(proposal: edit.proposal, choices: choices) { edits in
                editing = nil
                if let edits { decide(edit.item, edit.proposal, approve: true, edits: edits) }
            }
        }
        .task {
            choices = sync.quickChoices.choices
            await load()
        }
    }

    private func heading(_ entry: InboxEntry) -> String {
        let title = entry.title.isEmpty ? InboxL10n.inboxShared : entry.title
        return entry.byName.isEmpty ? title : InboxL10n.inboxFrom(title, entry.byName)
    }

    @ViewBuilder private func row(_ entry: InboxEntry, _ proposal: InboxProposal) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(proposal.title).font(.headline)
            let when = InboxWords.whenText(proposal)
            Text([InboxL10n.proposalKind(proposal.kind), when].filter { !$0.isEmpty }.joined(separator: " · "))
                .font(.subheadline)
            if !proposal.location.isEmpty { Text(proposal.location).font(.subheadline).foregroundColor(.secondary) }
            if !proposal.repeat.isEmpty {
                Text(InboxL10n.inboxRepeats(proposal.repeat)).font(.subheadline).foregroundColor(.secondary)
            }
            if !proposal.who.isEmpty {
                Text(InboxL10n.inboxFor(proposal.who.joined(separator: ", "))).font(.subheadline).foregroundColor(.secondary)
            }
            Text(InboxL10n.sureness(InboxWords.sureness(proposal.confidence)))
                .font(.footnote.weight(.semibold))
                .foregroundColor(InboxWords.sureness(proposal.confidence) == .check ? .orange : .secondary)
            ForEach(proposal.warnings, id: \.self) { Text($0).font(.footnote).foregroundColor(.orange) }
            if !proposal.error.isEmpty { Text(proposal.error).font(.footnote).foregroundColor(.red) }
            if !proposal.may { Text(InboxL10n.inboxAskAdult).font(.footnote).foregroundColor(.secondary) }
            HStack(spacing: 20) {
                if proposal.may {
                    Button(InboxL10n.inboxApprove) { decide(entry.id, proposal, approve: true, edits: nil) }
                    Button(InboxL10n.inboxEdit) { editing = Editing(item: entry.id, proposal: proposal) }
                }
                Button(InboxL10n.inboxReject, role: .destructive) { decide(entry.id, proposal, approve: false, edits: nil) }
            }
            // Each its own button, not the row's.
            .buttonStyle(.borderless)
            .disabled(busy)
            .padding(.top, 4)
        }
        .padding(.vertical, 4)
    }

    private func load() async {
        away = false
        switch await sync.inbox() {
        case .items(let items): entries = items
        case .away: away = true
        }
        if let fresh = await sync.refreshQuickChoices() { choices = fresh }
    }

    /// Signal or Telegram: a one-time code for this person, to send to the house's bot.
    private func linkChat(signal: Bool) {
        guard !busy else { return }
        busy = true
        Task {
            let result = signal ? await sync.signalCode() : await sync.telegramCode()
            busy = false
            switch result {
            case .made(let link):
                failed = false
                said = nil
                chat = (link, signal)
            case .failed(let words):
                failed = true
                said = words ?? (signal ? InboxL10n.inboxSignalFailed : InboxL10n.inboxTelegramFailed)
            }
        }
    }

    private func decide(_ item: String, _ proposal: InboxProposal, approve: Bool, edits: [String: Any]?) {
        guard !busy else { return }
        busy = true
        Task {
            let result = await sync.decide(item: item, proposal: proposal.id, approve: approve, edits: edits)
            busy = false
            switch result {
            case .done(let entry):
                failed = false
                let title = (edits?["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? proposal.title
                said = approve ? InboxL10n.inboxAdded(title) : InboxL10n.inboxRejected(title)
                if let at = entries?.firstIndex(where: { $0.id == item }) { entries?[at] = entry }
            case .failed(let words):
                failed = true
                said = words ?? InboxL10n.inboxFailed
            }
        }
    }
}

/// "Change it, then approve": the title, the day and the time, and where it goes.
struct InboxEditView: View {
    let proposal: InboxProposal
    let choices: QuickChoices
    /// The edits to approve with, or nil for cancel.
    let done: ([String: Any]?) -> Void

    @State private var title = ""
    @State private var day = Date()
    @State private var time = Date()
    @State private var place = ""
    @State private var calendar = ""
    @State private var list = ""
    @State private var slot = ""
    @State private var once = false

    private var hasDay: Bool { InboxWords.dayOf(proposal) != nil }
    private var timed: Bool { InboxWords.timeOf(proposal) != nil }

    var body: some View {
        NavigationView {
            Form {
                Section {
                    TextField(InboxL10n.inboxEditName, text: $title)
                    if hasDay { DatePicker(InboxL10n.inboxEditDay, selection: $day, displayedComponents: .date) }
                    if timed { DatePicker(InboxL10n.inboxEditTime, selection: $time, displayedComponents: .hourAndMinute) }
                }
                Section {
                    switch proposal.kind {
                    case "todo":
                        if !lists.isEmpty { picker(InboxL10n.inboxEditList, lists, $list) }
                    case "meal":
                        Picker(InboxL10n.inboxEditSlot, selection: $slot) {
                            ForEach(slots, id: \.self) { Text(InboxL10n.slot($0)).tag($0) }
                        }
                    default:
                        TextField(InboxL10n.inboxEditLocation, text: $place)
                        if !calendars.isEmpty { picker(InboxL10n.inboxEditCalendar, calendars, $calendar) }
                        if !proposal.repeat.isEmpty {
                            Text(InboxL10n.inboxRepeats(proposal.repeat)).foregroundColor(.secondary)
                            Toggle(InboxL10n.inboxEditOnce, isOn: $once)
                        }
                    }
                }
            }
            .navigationTitle(InboxL10n.inboxEditTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(InboxL10n.quickCancel) { done(nil) } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(InboxL10n.inboxApprove) { done(edits()) }
                        .disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
        .navigationViewStyle(.stack)
        .onAppear(perform: begin)
    }

    /// The proposal's own place first, named even when it is not one quick add offers.
    private func withOwn(_ own: String, _ all: [QuickChoice]) -> [QuickChoice] {
        own.isEmpty || all.contains { $0.id == own } ? all
            : [QuickChoice(id: own, name: InboxWords.nameOf(own, choices: all))] + all
    }
    private var calendars: [QuickChoice] { withOwn(proposal.calendar, choices.calendars) }
    private var lists: [QuickChoice] { withOwn(proposal.list, choices.lists) }
    private var slots: [String] { choices.slots.contains(proposal.slot) || proposal.slot.isEmpty ? choices.slots : [proposal.slot] + choices.slots }

    private func picker(_ name: String, _ all: [QuickChoice], _ chosen: Binding<String>) -> some View {
        Picker(name, selection: chosen) { ForEach(all) { Text($0.name).tag($0.id) } }
    }

    private func begin() {
        title = proposal.title
        place = proposal.location
        calendar = proposal.calendar.isEmpty ? (choices.calendar ?? "") : proposal.calendar
        list = proposal.list.isEmpty ? (choices.list ?? "") : proposal.list
        slot = proposal.slot.isEmpty ? choices.slot : proposal.slot
        day = InboxDates.local(day: InboxWords.dayOf(proposal).map(InboxWords.dayText)) ?? Date()
        time = InboxDates.local(time: InboxWords.timeOf(proposal)) ?? Date()
    }

    private func edits() -> [String: Any] {
        InboxWords.fullEdits(
            proposal, title: title, date: hasDay ? InboxDates.dayText(day) : nil,
            time: timed ? InboxDates.timeText(time) : nil,
            more: InboxMore(
                location: proposal.kind == "event" ? place : nil,
                // The picker's choice: the proposal's own, else quick add's default. The
                // server refuses an event or a list item with nowhere to go, so a
                // proposal that had none gets the one shown (sent only when it differs).
                calendar: proposal.kind == "event" ? calendar : nil,
                list: proposal.kind == "todo" ? list : nil,
                slot: slot, once: once))
    }
}

/// A day and a time of day between the server's words ("2026-03-12",
/// "18:30") and the pickers' dates on this device's own calendar.
enum InboxDates {
    static func local(day: String?, calendar: Calendar = .current) -> Date? {
        guard let parts = day?.split(separator: "-").compactMap({ Int($0) }), parts.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: 12))
    }

    static func local(time: String?, calendar: Calendar = .current) -> Date? {
        guard let parts = time?.split(separator: ":").compactMap({ Int($0) }), parts.count >= 2 else { return nil }
        return calendar.date(bySettingHour: parts[0], minute: parts[1], second: 0, of: Date())
    }

    static func dayText(_ date: Date, calendar: Calendar = .current) -> String { QuickDefaults.day(date, calendar: calendar) }

    static func timeText(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }
}
