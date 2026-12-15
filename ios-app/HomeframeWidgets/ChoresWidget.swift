import AppIntents
import SwiftUI
import WidgetKit

/// Their chores today. From iOS 17 each is ticked on the widget itself; before
/// that a tap opens the app.
struct ChoresWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Chores", provider: HomeProvider(widgets: ["chores"])) { entry in
            ChoresView(entry: entry)
        }
        .configurationDisplayName(Text("widget.chores.name", comment: "The chores widget's name in the widget gallery."))
        .description(Text("widget.chores.description", comment: "The chores widget's description in the widget gallery."))
        .families(home: [.systemMedium, .systemLarge], lock: [.circular])
    }
}

/// A chore ticked on the widget (`POST /api/agent/personal/do`). The widget
/// is drawn again from the server's answer.
@available(iOS 17.0, *)
struct TickChoreIntent: AppIntent {
    static let title: LocalizedStringResource = "intent.tickChore"
    static let isDiscoverable = false

    @Parameter(title: "intent.tickChore.chore") var choreId: String
    @Parameter(title: "intent.tickChore.done") var done: Bool

    init() {}

    init(choreId: String, done: Bool) {
        self.choreId = choreId
        self.done = done
    }

    func perform() async throws -> some IntentResult {
        _ = await WidgetLoader().tick(choreId: choreId, done: done)
        return .result()
    }
}

/// A chore up for grabs claimed on the widget (#136): theirs, with its points.
@available(iOS 17.0, *)
struct ClaimChoreIntent: AppIntent {
    static let title: LocalizedStringResource = "intent.claimChore"
    static let isDiscoverable = false

    @Parameter(title: "intent.tickChore.chore") var choreId: String

    init() {}

    init(choreId: String) { self.choreId = choreId }

    func perform() async throws -> some IntentResult {
        _ = await WidgetLoader().claim(choreId: choreId)
        return .result()
    }
}

/// A pet fed from the widget (#136), by this phone's person.
@available(iOS 17.0, *)
struct FeedPetIntent: AppIntent {
    static let title: LocalizedStringResource = "intent.feedPet"
    static let isDiscoverable = false

    @Parameter(title: "intent.feedPet.pet") var petId: String

    init() {}

    init(petId: String) { self.petId = petId }

    func perform() async throws -> some IntentResult {
        _ = await WidgetLoader().feed(petId: petId)
        return .result()
    }
}

/// One row of the chores widget (#136), as the Android widget has them:
/// theirs, a section's heading, one up for grabs, a pet.
enum ChoresRow: Identifiable, Equatable {
    case mine(ChoreItem)
    case heading(String)
    case grab(GrabItem)
    case pet(PetItem, PetMeal)

    var id: String {
        switch self {
        case .mine(let chore): return "c:" + chore.id
        case .heading(let words): return "h:" + words
        case .grab(let grab): return "g:" + grab.id
        case .pet(let pet, _): return "p:" + pet.id
        }
    }

    /// Theirs (to do first), then up for grabs, then the pets: each section
    /// under its heading, only when it has something. At most `limit` rows.
    static func of(_ snapshot: WidgetSnapshot, now: Date, limit: Int) -> [ChoresRow] {
        var rows = ChoreItem.shown(snapshot.chores ?? []).map(ChoresRow.mine)
        if let grabs = snapshot.grabs, !grabs.isEmpty {
            rows.append(.heading(SharedL10n.choresGrabs))
            rows += grabs.map(ChoresRow.grab)
        }
        if let pets = snapshot.pets, !pets.isEmpty {
            rows.append(.heading(SharedL10n.choresPets))
            rows += pets.map { .pet($0, PetMeal.of($0, now: now)) }
        }
        var out = Array(rows.prefix(limit))
        // A heading with nothing under it is left off.
        if case .heading = out.last { out.removeLast() }
        return out
    }
}

struct ChoresView: View {
    let entry: HomeEntry
    @Environment(\.widgetFamily) private var family

    private var chores: [ChoreItem]? {
        if case .ready(let snapshot) = entry.content { return ChoreItem.shown(snapshot.chores ?? []) }
        return nil
    }

    private var rows: [ChoresRow] {
        guard case .ready(let snapshot) = entry.content else { return [] }
        return ChoresRow.of(snapshot, now: entry.date, limit: family == .systemLarge ? 10 : 4)
    }

    var body: some View {
        if LockFamily.of(family) != nil {
            // The Lock Screen: how many are left, in a ring's place.
            VStack(spacing: 0) {
                Image(systemName: "checklist").font(.caption)
                Text("\(ChoreItem.left(chores ?? []))").font(.title2.weight(.semibold))
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(SharedL10n.choresTitle + ": " + SharedL10n.choresLeft(ChoreItem.left(chores ?? []))))
            .accessoryGround()
            .widgetURL(WidgetTheme.open)
        } else {
            home
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .widgetGround()
                .widgetURL(WidgetTheme.open)
        }
    }

    @ViewBuilder private var home: some View {
        if let chores {
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline) {
                    Text(SharedL10n.choresTitle)
                        .font(.caption.weight(.semibold))
                        .textCase(.uppercase)
                        .foregroundColor(WidgetTheme.accent)
                    Spacer(minLength: 8)
                    if !chores.isEmpty {
                        Text(SharedL10n.choresLeft(ChoreItem.left(chores)))
                            .font(.caption)
                            .foregroundColor(WidgetTheme.dim)
                    }
                }
                if rows.isEmpty {
                    Text(SharedL10n.choresNone).font(.subheadline).foregroundColor(WidgetTheme.dim)
                } else {
                    ForEach(rows) { row in
                        switch row {
                        case .mine(let chore): self.row(chore)
                        case .heading(let words):
                            Text(words)
                                .font(.caption2.weight(.semibold))
                                .foregroundColor(WidgetTheme.dim)
                                .accessibilityAddTraits(.isHeader)
                                .padding(.top, 2)
                        case .grab(let grab): grabRow(grab)
                        case .pet(let pet, let meal): petRow(pet, meal)
                        }
                    }
                }
                Spacer(minLength: 0)
            }
        } else {
            SetupFace()
        }
    }

    @ViewBuilder private func row(_ chore: ChoreItem) -> some View {
        if #available(iOS 17.0, *) {
            Button(intent: TickChoreIntent(choreId: chore.id, done: !chore.done)) { label(chore) }
                .buttonStyle(.plain)
        } else {
            label(chore)
        }
    }

    @ViewBuilder private func grabRow(_ grab: GrabItem) -> some View {
        let shown = HStack(spacing: 8) {
            Image(systemName: "hand.raised").foregroundColor(WidgetTheme.dim)
            Text(grab.name).font(.subheadline).foregroundColor(WidgetTheme.ink).lineLimit(1)
            Spacer(minLength: 0)
            if grab.points > 0 {
                Text("+\(grab.points)").font(.caption).foregroundColor(WidgetTheme.dim)
            }
        }
        .frame(minHeight: 22)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(SharedL10n.grabRow(grab.name)))
        if #available(iOS 17.0, *) {
            Button(intent: ClaimChoreIntent(choreId: grab.id)) { shown }.buttonStyle(.plain)
        } else {
            shown
        }
    }

    @ViewBuilder private func petRow(_ pet: PetItem, _ meal: PetMeal) -> some View {
        let words = meal.words()
        let shown = HStack(spacing: 8) {
            Image(systemName: meal.fed ? "pawprint.fill" : "pawprint")
                .foregroundColor(meal.fed ? WidgetTheme.accent : WidgetTheme.dim)
            Text(pet.name).font(.subheadline).foregroundColor(WidgetTheme.ink).lineLimit(1)
            Spacer(minLength: 4)
            Text(words).font(.caption).foregroundColor(WidgetTheme.dim).lineLimit(1)
        }
        .frame(minHeight: 22)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(SharedL10n.petRow(pet.name, words)))
        // Fed for this meal: the row says when and by whom; feeding twice, or
        // taking it back, is the board's (it asks first).
        if #available(iOS 17.0, *), !meal.fed {
            Button(intent: FeedPetIntent(petId: pet.id)) { shown }.buttonStyle(.plain)
        } else {
            shown
        }
    }

    private func label(_ chore: ChoreItem) -> some View {
        HStack(spacing: 8) {
            Image(systemName: chore.done ? "checkmark.circle.fill" : "circle")
                .foregroundColor(chore.done ? WidgetTheme.accent : WidgetTheme.dim)
            Text(chore.name)
                .font(.subheadline)
                .foregroundColor(chore.done ? WidgetTheme.dim : WidgetTheme.ink)
                .strikethrough(chore.done)
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .frame(minHeight: 22)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(chore.done ? SharedL10n.choreDone(chore.name) : SharedL10n.choreTodo(chore.name)))
    }
}
