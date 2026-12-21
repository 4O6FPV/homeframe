import SwiftUI

/// The lists page (the Android TV app's ListsScreen, #241): the lists down the
/// leading side, the chosen list's items beside them. Select on an item ticks
/// it off (or back on) where the TV's profile may change the list; a list that
/// keeps a due date, a priority or sub-tasks has a Details button at each open
/// task's end (#239), which opens its details in place of the items. Menu
/// closes the details, then the page. The arrows only ever move the focus.
struct TVListsView: View {
    @ObservedObject var house: TVHouse
    @FocusState private var focus: String?
    /// The task whose details are open: its list and uid.
    @State private var editing: (list: String, uid: String)?
    /// Where the focus goes once the items are back: the Details just closed.
    @State private var returnTo: String?

    var body: some View {
        ZStack {
            TVGround()
            VStack(alignment: .leading, spacing: 30) {
                TVScreenTitle(title: TVL10n.lists)
                content
            }
            .padding(.vertical, TVStyle.marginY)
            .padding(.horizontal, TVStyle.marginX)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .toolbar(.hidden, for: .navigationBar)
        .task(id: house.hubConnected) {
            if house.hubConnected && (!house.listsLoaded || house.lists == nil) { await house.readLists() }
        }
        .onExitCommand(perform: editing == nil ? nil : { close() })
    }

    @ViewBuilder private var content: some View {
        if !house.listsLoaded {
            said(TVL10n.listsLoading)
        } else if let lists = house.lists {
            if lists.isEmpty {
                said(TVL10n.listsNone)
            } else {
                let chosen = min(max(house.chosenList, 0), lists.count - 1)
                HStack(alignment: .top, spacing: 40) {
                    ScrollView {
                        VStack(spacing: 10) {
                            ForEach(Array(lists.enumerated()), id: \.element.id) { i, list in
                                tab(list, selected: i == chosen) { house.chosenList = i; editing = nil }
                            }
                        }
                        .padding(20)
                    }
                    .frame(width: 420)
                    .padding(-20)
                    .scrollClipDisabled()
                    .focusSection()
                    items(lists[chosen])
                        .frame(maxWidth: .infinity, alignment: .topLeading)
                        .focusSection()
                }
            }
        } else {
            said(TVL10n.listsUnavailable)
        }
    }

    /// Words in place of the lists; they hold the focus, so Menu still leaves.
    private func said(_ words: String) -> some View {
        Text(words).font(TVStyle.font(34)).foregroundStyle(TVStyle.sub).focusable()
    }

    private func tab(_ list: HouseList, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack {
                Text(list.name).font(TVStyle.font(32, selected ? .semibold : .regular)).lineLimit(1)
                Spacer()
                if !list.open.isEmpty { Text("\(list.open.count)").font(TVStyle.font(28)).opacity(0.75) }
            }
            .padding(.horizontal, 26)
            .frame(height: 80)
        }
        .buttonStyle(TVButtonStyle(radius: 20, active: selected, grow: 1.03))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("list-\(list.id)")
    }

    @ViewBuilder private func items(_ list: HouseList) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            if !list.mayCheck { Text(TVL10n.listsReadOnly).font(TVStyle.font(26)).foregroundStyle(TVStyle.sub) }
            if let editing, editing.list == list.id, let item = list.items.first(where: { $0.uid == editing.uid }) {
                TVTaskEditor(house: house, item: item, list: list) { close() }
                    .id(item.uid)
            } else if !list.read {
                said(TVL10n.listsUnavailable)
            } else if list.items.isEmpty {
                said(TVL10n.listsEmpty)
            } else {
                let details = list.mayCheck && list.fields.any
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(ListsLogic.nested(list.open) + list.done.map { ListRow(item: $0, sub: false) }) { row in
                            HStack(spacing: 18) {
                                itemRow(row.item, list: list, sub: row.sub)
                                if details && !row.item.done {
                                    Button { editing = (list.id, row.item.uid) } label: {
                                        Text(TVL10n.listsDetails).font(TVStyle.font(28, .medium))
                                            .padding(.horizontal, 26).frame(height: 80)
                                    }
                                    .buttonStyle(TVButtonStyle(radius: 20, grow: 1.05))
                                    .focused($focus, equals: "details-\(row.item.uid)")
                                    .accessibilityLabel(TVL10n.listsDetailsOf(row.item.summary))
                                    .accessibilityIdentifier("details-\(row.item.uid)")
                                }
                            }
                            .padding(.leading, row.sub ? 50 : 0)
                            .focusSection()
                        }
                    }
                    .padding(20)
                }
                .padding(-20)
                .scrollClipDisabled()
                .task {
                    // After the items are drawn again: asked at once, the focus engine
                    // had already given it to the first list.
                    guard let target = returnTo else { return }
                    try? await Task.sleep(nanoseconds: 100_000_000)
                    focus = target
                    returnTo = nil
                }
            }
        }
    }

    private func itemRow(_ item: ListItem, list: HouseList, sub: Bool) -> some View {
        let meta = TVListWords.meta(item)
        return Button { if list.mayCheck { house.tick(list, item) } } label: {
            HStack(spacing: 22) {
                Image(systemName: item.done ? "checkmark.square" : "square").font(.system(size: 34)).frame(width: 48)
                VStack(alignment: .leading, spacing: 4) {
                    Text(item.summary).font(TVStyle.font(32, .medium)).lineLimit(1)
                        .opacity(item.done ? 0.6 : 1)
                    if !meta.isEmpty { Text(meta).font(TVStyle.font(24)).opacity(0.75).lineLimit(1) }
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 26)
            .frame(minHeight: 80)
        }
        .buttonStyle(TVButtonStyle(radius: 20, grow: 1.02))
        .focused($focus, equals: "item-\(item.uid)")
        .accessibilityLabel(meta.isEmpty ? item.summary : "\(item.summary), \(meta)")
        .accessibilityAddTraits(list.mayCheck && item.done ? .isSelected : [])
        .accessibilityIdentifier("item-\(item.uid)")
    }

    /// The details closed: the focus goes back to the task's Details button.
    private func close() {
        returnTo = editing.map { "details-\($0.uid)" }
        editing = nil
    }
}

/// A task's details (#239): rows of buttons the remote walks, Save and Cancel at the end.
struct TVTaskEditor: View {
    @ObservedObject var house: TVHouse
    let item: ListItem
    let list: HouseList
    let done: () -> Void

    private let first: TaskDraft
    @State private var draft: TaskDraft
    @State private var busy = false
    @State private var said = ""
    @FocusState private var focus: String?

    init(house: TVHouse, item: ListItem, list: HouseList, done: @escaping () -> Void) {
        self.house = house
        self.item = item
        self.list = list
        self.done = done
        let first = ListsLogic.draft(of: item, calendar: .current)
        self.first = first
        _draft = State(initialValue: first)
    }

    private var calendar: Calendar { Calendar.current }
    private var today: String { ListsLogic.today(Date(), calendar: calendar) }

    var body: some View {
        let fields = list.fields
        // The details fit the screen: no scroll view (the parents scroll sideways).
        VStack(alignment: .leading, spacing: 26) {
                Text(item.summary).font(TVStyle.font(40, .semibold)).foregroundStyle(.white).lineLimit(2)
                if fields.due {
                    row(TVL10n.listsDetailsDue) {
                        chip("−", id: "top", label: TVL10n.listsDetailsDayEarlier) { setDay(ListsLogic.shiftDay(draft.day, by: -1, today: today, calendar: calendar)) }
                        Text(TVListWords.day(draft.day, today: today, calendar: calendar))
                            .font(TVStyle.font(30)).foregroundStyle(.white).frame(minWidth: 240)
                        chip("+", label: TVL10n.listsDetailsDayLater) { setDay(ListsLogic.shiftDay(draft.day, by: 1, today: today, calendar: calendar)) }
                        chip(TVL10n.listsDetailsToday, on: draft.day == today) { setDay(today) }
                        let tomorrow = ListsLogic.shiftDay(today, by: 1, today: today, calendar: calendar)
                        chip(TVL10n.listsDetailsTomorrow, on: draft.day == tomorrow) { setDay(tomorrow) }
                        chip(TVL10n.listsDetailsNoDate, on: draft.day == nil) { setDay(nil) }
                    }
                    if fields.dueTime && draft.day != nil {
                        row(TVL10n.listsDetailsTime) {
                            chip("−", label: TVL10n.listsDetailsTimeEarlier) { draft.time = ListsLogic.shiftTime(draft.time, by: -ListsLogic.timeStep) }
                            Text(draft.time.map(TVListWords.time) ?? TVL10n.listsDetailsNoTime)
                                .font(TVStyle.font(30)).foregroundStyle(.white).frame(minWidth: 200)
                            chip("+", label: TVL10n.listsDetailsTimeLater) { draft.time = ListsLogic.shiftTime(draft.time, by: ListsLogic.timeStep) }
                            chip(TVL10n.listsDetailsNoTime, on: draft.time == nil) { draft.time = nil }
                        }
                    }
                }
                if !fields.priorities.isEmpty {
                    row(TVL10n.listsDetailsPriority) {
                        chip(TVL10n.listsDetailsNoPriority, id: fields.due ? nil : "top", on: draft.priority.isEmpty) { draft.priority = "" }
                        ForEach(fields.priorities, id: \.self) { p in
                            chip(TVListWords.priorityChoice(p), on: draft.priority == p) { draft.priority = p }
                        }
                    }
                }
                if fields.parent {
                    let choices = ListsLogic.parentChoices(item, in: list.items)
                    VStack(alignment: .leading, spacing: 10) {
                        Text(TVL10n.listsDetailsParent).font(TVStyle.font(26)).foregroundStyle(TVStyle.sub)
                        ScrollView(.horizontal) {
                            HStack(spacing: 16) {
                                chip(TVL10n.listsDetailsNoParent, id: fields.due || !fields.priorities.isEmpty ? nil : "top",
                                     on: draft.parent.isEmpty) { draft.parent = "" }
                                // A parent the list no longer shows (ticked off) stays chosen.
                                if !draft.parent.isEmpty && !choices.contains(where: { $0.uid == draft.parent }) {
                                    chip(TVL10n.listsDetailsHiddenParent, on: true) {}
                                }
                                ForEach(choices) { other in
                                    chip(other.summary, id: "parent-\(other.uid)", on: draft.parent == other.uid) { draft.parent = other.uid }
                                }
                            }
                            .padding(.vertical, 14).padding(.horizontal, 8)
                        }
                        .scrollClipDisabled()
                        .focusSection()
                    }
                }
                if !said.isEmpty {
                    Text(said).font(TVStyle.font(26)).foregroundStyle(TVStyle.sub).lineLimit(3)
                        .accessibilityIdentifier("details-said")
                }
                HStack(spacing: 20) {
                    let patch = ListsLogic.patch(draft, from: first, fields: fields)
                    chip(TVL10n.listsDetailsSave, id: "save", enabled: !busy && patch != nil) { save() }
                    chip(TVL10n.listsDetailsCancel, enabled: !busy) { done() }
                }
                .focusSection()
        }
        .onAppear { DispatchQueue.main.async { focus = "top" } }
    }

    private func setDay(_ day: String?) {
        draft.day = day
        if day == nil { draft.time = nil }
    }

    private func save() {
        guard !busy else { return }
        busy = true
        said = TVL10n.listsDetailsSaving
        Task {
            // The server's own words when the list's service can't keep it.
            if let refused = await house.save(draft, from: first, item: item, list: list) {
                busy = false
                said = refused
            } else {
                done()
            }
        }
    }

    private func row<Content: View>(_ label: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(label).font(TVStyle.font(26)).foregroundStyle(TVStyle.sub)
            HStack(spacing: 16) { content() }
                .padding(.vertical, 6)
        }
        .focusSection()
    }

    private func chip(_ text: String, id: String? = nil, label: String? = nil, on: Bool = false, enabled: Bool = true,
                      action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(text).font(TVStyle.font(28, on ? .semibold : .regular))
                .padding(.horizontal, 26).frame(height: 70)
        }
        .buttonStyle(TVButtonStyle(radius: 18, active: on, grow: 1.06))
        .disabled(!enabled)
        .focused($focus, equals: id ?? "chip-\(label ?? text)")
        .accessibilityIdentifier(id.map { "chip-\($0)" } ?? "chip-\(label ?? text)")
        .accessibilityLabel(label ?? text)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// The words the lists page says, from the logic's values.
enum TVListWords {
    /// The line under a task: when it is due, how much it matters, and "Waiting to sync".
    static func meta(_ item: ListItem, now: Date = Date(), calendar: Calendar = .current) -> String {
        var parts: [String] = []
        switch ListsLogic.due(item, now: now, calendar: calendar) {
        case .overdue: parts.append(TVL10n.listsOverdue)
        case .today(let t): parts.append(t.map { TVL10n.listsDueTodayAt(time($0)) } ?? TVL10n.listsDueToday)
        case .tomorrow(let t): parts.append(t.map { TVL10n.listsDueTomorrowAt(time($0)) } ?? TVL10n.listsDueTomorrow)
        case .on(let day): parts.append(TVL10n.listsDueOn(short(day, calendar: calendar)))
        case nil: break
        }
        switch item.priority {
        case "high": parts.append(TVL10n.listsHigh)
        case "medium": parts.append(TVL10n.listsMedium)
        case "low": parts.append(TVL10n.listsLow)
        default: break
        }
        if item.waiting { parts.append(TVL10n.listsWaiting) }
        return parts.joined(separator: " · ")
    }

    static func priorityChoice(_ p: String) -> String {
        switch p {
        case "high": return TVL10n.listsDetailsHigh
        case "medium": return TVL10n.listsDetailsMedium
        default: return TVL10n.listsDetailsLow
        }
    }

    /// The editor's day: "Today", "Tomorrow", "No due date", else "Thu, Dec 24".
    static func day(_ day: String?, today: String, calendar: Calendar) -> String {
        guard let day else { return TVL10n.listsDetailsNoDate }
        if day == today { return TVL10n.listsDetailsToday }
        if day == ListsLogic.shiftDay(today, by: 1, today: today, calendar: calendar) { return TVL10n.listsDetailsTomorrow }
        return format("EEEMMMd", day, calendar: calendar)
    }

    /// "9:30 AM" (or "09:30") from minutes after midnight.
    static func time(_ minutes: Int) -> String {
        var calendar = Calendar.current
        calendar.timeZone = .current
        let date = calendar.date(from: DateComponents(year: 2000, month: 1, day: 1, hour: minutes / 60, minute: minutes % 60)) ?? Date()
        return TVFormat.time(date)
    }

    private static func short(_ day: String, calendar: Calendar) -> String { format("MMMd", day, calendar: calendar) }

    private static func format(_ template: String, _ day: String, calendar: Calendar) -> String {
        guard let date = ListsLogic.dayDate(day, calendar: calendar) else { return day }
        let format = DateFormatter()
        format.timeZone = calendar.timeZone
        format.setLocalizedDateFormatFromTemplate(template)
        return format.string(from: date)
    }
}
