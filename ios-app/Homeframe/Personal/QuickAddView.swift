import SwiftUI

/// The plus over someone's own board: quick add, without leaving the board
/// (the Android app's button, in the same corner).
struct QuickAddButton: View {
    var body: some View {
        Button {
            PersonalRuntime.shared.show(.quick(nil))
        } label: {
            Image(systemName: "plus")
                .font(.system(size: 24, weight: .semibold))
                .foregroundColor(Theme.onAccent)
                .frame(width: 56, height: 56)
                .background(Circle().fill(Theme.accent))
                .shadow(color: .black.opacity(0.4), radius: 6, y: 2)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(InboxL10n.quickOpen)
        .accessibilityIdentifier("quick-add")
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
        .padding(16)
    }
}

/// Quick add: an event, a task, a list item or a meal in two taps. Today,
/// their own calendar, the shopping list and dinner are the defaults; each is
/// a tap to change. With no connection it waits in the app and is added later.
struct QuickAddView: View {
    let sync: PersonalSync
    var start: QuickKind?
    let close: () -> Void

    @State private var draft = QuickDraft()
    @State private var choices = QuickChoices()
    @State private var known = false
    @State private var hasDue = true
    @State private var due = Date()
    @State private var busy = false
    @State private var said: String?
    @State private var failed = false
    @FocusState private var typing: Bool

    private var kinds: [QuickKind] { choices.kinds(known: known) }

    var body: some View {
        NavigationView {
            Form {
                if kinds.isEmpty {
                    Text(InboxL10n.quickNothingAllowed).foregroundColor(.secondary)
                } else {
                    Section {
                        Picker(InboxL10n.quickKinds, selection: $draft.kind) {
                            ForEach(kinds) { Text(InboxL10n.kind($0)).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        TextField(InboxL10n.hint(draft.kind), text: $draft.title)
                            .focused($typing)
                            .submitLabel(.done)
                            .onSubmit(add)
                            .accessibilityIdentifier("quick-title")
                    }
                    Section { details }
                }
                if let said {
                    Section {
                        Text(said)
                            .foregroundColor(failed ? .red : .secondary)
                            .accessibilityIdentifier("quick-said")
                    }
                }
            }
            .navigationTitle(InboxL10n.quickTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(InboxL10n.quickCancel, action: close) }
                ToolbarItem(placement: .confirmationAction) {
                    Button(InboxL10n.quickAdd, action: add).disabled(busy || !draft.ready || kinds.isEmpty)
                }
            }
        }
        .navigationViewStyle(.stack)
        .onAppear(perform: begin)
        .task {
            // Fresh choices in the background: a calendar added since, a new profile.
            if let fresh = await sync.refreshQuickChoices() { take(fresh, known: true) }
        }
    }

    @ViewBuilder private var details: some View {
        switch draft.kind {
        case .event:
            Toggle(InboxL10n.quickAllDay, isOn: $draft.allDay)
            if draft.allDay {
                DatePicker(InboxL10n.quickDay, selection: $draft.when, displayedComponents: .date)
            } else {
                DatePicker(InboxL10n.quickWhen, selection: $draft.when)
            }
            if !choices.calendars.isEmpty {
                picker(InboxL10n.quickCalendar, choices.calendars, $draft.calendar)
            }
        case .task:
            Toggle(InboxL10n.quickHasDue, isOn: $hasDue)
            if hasDue {
                DatePicker(InboxL10n.quickDue, selection: $due, displayedComponents: .date)
                if known, !choices.keepsDue(draft.taskList) {
                    Text(InboxL10n.quickNoDueKept).font(.footnote).foregroundColor(.secondary)
                }
            }
            if !choices.taskLists.isEmpty {
                picker(InboxL10n.quickList, choices.taskLists, $draft.taskList)
            }
        case .todo:
            if !choices.lists.isEmpty {
                picker(InboxL10n.quickList, choices.lists, $draft.list)
            }
        case .meal:
            DatePicker(InboxL10n.quickDay, selection: $draft.when, displayedComponents: .date)
            Picker(InboxL10n.quickSlot, selection: $draft.slot) {
                ForEach(choices.slots, id: \.self) { Text(InboxL10n.slot($0)).tag($0) }
            }
        }
    }

    private func picker(_ title: String, _ all: [QuickChoice], _ chosen: Binding<String?>) -> some View {
        Picker(title, selection: chosen) {
            ForEach(all) { Text($0.name).tag(Optional($0.id)) }
        }
    }

    private func begin() {
        let kept = sync.quickChoices
        draft.when = QuickDefaults.start(now: Date())
        take(kept.choices, known: kept.known)
        draft.kind = start ?? QuickKind.of(sync.prefs.quickKind.isEmpty ? nil : sync.prefs.quickKind)
        if !kinds.contains(draft.kind), let first = kinds.first { draft.kind = first }
        typing = true
    }

    /// The choices, with what was used last where it is still offered.
    private func take(_ fresh: QuickChoices, known: Bool) {
        choices = fresh
        self.known = known
        func kept(_ last: String, _ all: [QuickChoice], _ fallback: String?) -> String? {
            all.contains { $0.id == last } ? last : fallback
        }
        draft.calendar = kept(draft.calendar ?? sync.prefs.quickCalendar, fresh.calendars, fresh.calendar)
        draft.list = kept(draft.list ?? sync.prefs.quickList, fresh.lists, fresh.list)
        draft.taskList = kept(draft.taskList ?? sync.prefs.quickTaskList, fresh.taskLists, fresh.taskList)
        if !fresh.slots.contains(draft.slot) { draft.slot = fresh.slot }
        if !kinds.contains(draft.kind), let first = kinds.first { draft.kind = first }
    }

    private func add() {
        guard !busy, draft.ready, !kinds.isEmpty else { return }
        busy = true
        failed = false
        var sending = draft
        sending.due = hasDue ? due : nil
        sync.prefs.quickKind = sending.kind.rawValue
        if let calendar = sending.calendar { sync.prefs.quickCalendar = calendar }
        if let list = sending.list { sync.prefs.quickList = list }
        if let taskList = sending.taskList { sync.prefs.quickTaskList = taskList }
        let label = sending.title.trimmingCharacters(in: .whitespacesAndNewlines)
        Task {
            let (outcome, words) = await sync.submit(sending.pending(at: Date()))
            busy = false
            switch outcome {
            case .sent:
                said = added(sending)
                draft.title = ""
                try? await Task.sleep(nanoseconds: 900_000_000)
                close()
            case .retry:
                said = InboxL10n.quickQueued
                draft.title = ""
                try? await Task.sleep(nanoseconds: 2_200_000_000)
                close()
            case .drop:
                failed = true
                said = InboxL10n.quickFailed(label, words ?? InboxL10n.inboxFailed)
            }
        }
    }

    /// "Added to Family calendar".
    private func added(_ sent: QuickDraft) -> String {
        let name: String?
        switch sent.kind {
        case .event: name = choices.calendars.first { $0.id == sent.calendar }?.name
        case .task: name = choices.taskLists.first { $0.id == sent.taskList }?.name
        case .todo: name = choices.lists.first { $0.id == sent.list }?.name
        case .meal: return InboxL10n.quickAddedMeal
        }
        return name.map(InboxL10n.quickAdded) ?? InboxL10n.quickAddedPlain
    }
}
