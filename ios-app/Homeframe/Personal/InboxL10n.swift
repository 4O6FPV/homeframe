import Foundation

/// The words of quick add, the household inbox and the offline queue, by id,
/// with their US English (the Android app's own: tv-app/tablet res/values/strings.xml).
/// Localizable.xcstrings holds the same ids.
enum InboxL10n {
    /// Quick add: the sheet's title.
    static var quickTitle: String {
        String(localized: "quick.title", defaultValue: "Add to Homeframe")
    }
    /// The plus button over the personal board, for VoiceOver, and a settings row.
    static var quickOpen: String {
        String(localized: "quick.open", defaultValue: "Quick add")
    }
    /// Quick add: the picker of what to add, for VoiceOver.
    static var quickKinds: String {
        String(localized: "quick.kinds", defaultValue: "What to add")
    }
    /// Quick add: a calendar event.
    static var quickKindEvent: String {
        String(localized: "quick.kind.event", defaultValue: "Event")
    }
    /// Quick add: a to-do with a due date.
    static var quickKindTask: String {
        String(localized: "quick.kind.task", defaultValue: "Task")
    }
    /// Quick add: an item on a list.
    static var quickKindTodo: String {
        String(localized: "quick.kind.todo", defaultValue: "To-do")
    }
    /// Quick add: a meal on the meal plan.
    static var quickKindMeal: String {
        String(localized: "quick.kind.meal", defaultValue: "Meal")
    }
    /// Quick add: the text field's hint for an event.
    static var quickHintEvent: String {
        String(localized: "quick.hint.event", defaultValue: "What’s happening?")
    }
    /// Quick add: the text field's hint for a task.
    static var quickHintTask: String {
        String(localized: "quick.hint.task", defaultValue: "What needs doing?")
    }
    /// Quick add: the text field's hint for a list item.
    static var quickHintTodo: String {
        String(localized: "quick.hint.todo", defaultValue: "Add an item")
    }
    /// Quick add: the text field's hint for a meal.
    static var quickHintMeal: String {
        String(localized: "quick.hint.meal", defaultValue: "What’s the meal?")
    }
    /// Quick add: an event's day and time.
    static var quickWhen: String {
        String(localized: "quick.when", defaultValue: "Starts")
    }
    /// Quick add: an all-day event's or a meal's day.
    static var quickDay: String {
        String(localized: "quick.day", defaultValue: "Day")
    }
    /// Quick add: the switch for an event with no time of day.
    static var quickAllDay: String {
        String(localized: "quick.allDay", defaultValue: "All day")
    }
    /// Quick add: which calendar an event goes to.
    static var quickCalendar: String {
        String(localized: "quick.calendar", defaultValue: "Calendar")
    }
    /// Quick add: which list an item or a task goes to.
    static var quickList: String {
        String(localized: "quick.list", defaultValue: "List")
    }
    /// Quick add: the switch for a task's due date.
    static var quickHasDue: String {
        String(localized: "quick.hasDue", defaultValue: "Due date")
    }
    /// Quick add: a task's due date.
    static var quickDue: String {
        String(localized: "quick.due", defaultValue: "Due")
    }
    /// Quick add: under a task's list that cannot keep a due date.
    static var quickNoDueKept: String {
        String(localized: "quick.noDueKept", defaultValue: "This list keeps no due dates. The task is added without one.")
    }
    /// Quick add: which meal of the day.
    static var quickSlot: String {
        String(localized: "quick.slot", defaultValue: "Meal")
    }
    /// A meal of the day.
    static var quickSlotBreakfast: String {
        String(localized: "quick.slot.breakfast", defaultValue: "Breakfast")
    }
    /// A meal of the day.
    static var quickSlotLunch: String {
        String(localized: "quick.slot.lunch", defaultValue: "Lunch")
    }
    /// A meal of the day.
    static var quickSlotDinner: String {
        String(localized: "quick.slot.dinner", defaultValue: "Dinner")
    }
    /// A meal of the day: a side dish.
    static var quickSlotSide: String {
        String(localized: "quick.slot.side", defaultValue: "Side")
    }
    /// Quick add: the button that adds it.
    static var quickAdd: String {
        String(localized: "quick.add", defaultValue: "Add")
    }
    /// Quick add and the inbox's edit: leave without changing anything.
    static var quickCancel: String {
        String(localized: "quick.cancel", defaultValue: "Cancel")
    }
    /// Quick add: a meal was added.
    static var quickAddedMeal: String {
        String(localized: "quick.added.meal", defaultValue: "Added to the meal plan")
    }
    /// Quick add: it was added, and the place has no name to say.
    static var quickAddedPlain: String {
        String(localized: "quick.added.plain", defaultValue: "Added")
    }
    /// Quick add: the server did not answer, so it waits in the app.
    static var quickQueued: String {
        String(localized: "quick.queued", defaultValue: "No connection right now. It will be added when you’re back online.")
    }
    /// Quick add: this person's permissions allow none of the kinds.
    static var quickNothingAllowed: String {
        String(localized: "quick.nothingAllowed", defaultValue: "Your profile can’t add anything from your phone.")
    }
    /// Settings: the heading of what was added with no connection.
    static var quickWaiting: String {
        String(localized: "quick.waiting", defaultValue: "Waiting to be sent")
    }
    /// The household inbox's title, a settings row, and its notification's title when the item has no words.
    static var inboxTitle: String {
        String(localized: "inbox.title", defaultValue: "Household inbox")
    }
    /// The household inbox's notification, under its headline.
    static var inboxNotifyText: String {
        String(localized: "inbox.notify.text", defaultValue: "Tap to approve, edit or reject each one.")
    }
    /// The household inbox while it asks the server.
    static var inboxLoading: String {
        String(localized: "inbox.loading", defaultValue: "Loading…")
    }
    /// The household inbox when the server cannot be reached.
    static var inboxOffline: String {
        String(localized: "inbox.offline", defaultValue: "Homeframe did not answer. Try again in a moment.")
    }
    /// The household inbox: ask the server again.
    static var inboxRetry: String {
        String(localized: "inbox.retry", defaultValue: "Try again")
    }
    /// The household inbox with no proposals.
    static var inboxNothing: String {
        String(localized: "inbox.nothing", defaultValue: "Nothing waits to be decided.")
    }
    /// An inbox item with no title.
    static var inboxShared: String {
        String(localized: "inbox.shared", defaultValue: "Something shared")
    }
    /// An inbox proposal's kind.
    static var inboxKindEvent: String {
        String(localized: "inbox.kind.event", defaultValue: "Event")
    }
    /// An inbox proposal's kind.
    static var inboxKindTodo: String {
        String(localized: "inbox.kind.todo", defaultValue: "List item")
    }
    /// An inbox proposal's kind.
    static var inboxKindMeal: String {
        String(localized: "inbox.kind.meal", defaultValue: "Meal")
    }
    /// How sure the reader was of a proposal: very.
    static var inboxSure: String {
        String(localized: "inbox.sure", defaultValue: "Sure")
    }
    /// How sure the reader was of a proposal: fairly.
    static var inboxLikely: String {
        String(localized: "inbox.likely", defaultValue: "Likely")
    }
    /// How sure the reader was of a proposal: not very.
    static var inboxCheck: String {
        String(localized: "inbox.check", defaultValue: "Check this")
    }
    /// An inbox proposal: add it as it is.
    static var inboxApprove: String {
        String(localized: "inbox.approve", defaultValue: "Approve")
    }
    /// An inbox proposal: change it first.
    static var inboxEdit: String {
        String(localized: "inbox.edit", defaultValue: "Edit")
    }
    /// An inbox proposal: do not add it.
    static var inboxReject: String {
        String(localized: "inbox.reject", defaultValue: "Reject")
    }
    /// Close the household inbox.
    static var inboxClose: String {
        String(localized: "inbox.close", defaultValue: "Close")
    }
    /// A button in the household inbox: link this person's Signal to the house's number.
    static var inboxSignalLink: String {
        String(localized: "inbox.signal.link", defaultValue: "Link Signal")
    }
    /// A button that opens Signal with the house's number.
    static var inboxSignalOpen: String {
        String(localized: "inbox.signal.open", defaultValue: "Open Signal")
    }
    /// The household inbox when a Signal link code could not be made.
    static var inboxSignalFailed: String {
        String(localized: "inbox.signal.failed", defaultValue: "Signal could not be linked.")
    }
    /// A Signal link code: the house's number to send it to, and the code.
    static func inboxSignalCode(_ number: String, _ code: String) -> String {
        String(format: String(localized: "inbox.signal.code", defaultValue: "Send this code to %1$@ on Signal: %2$@. It works once and runs out soon."), number, code)
    }
    /// A button in the household inbox: link this person's Telegram to the house's bot.
    static var inboxTelegramLink: String {
        String(localized: "inbox.telegram.link", defaultValue: "Link Telegram")
    }
    /// A button that opens Telegram with the house's bot.
    static var inboxTelegramOpen: String {
        String(localized: "inbox.telegram.open", defaultValue: "Open Telegram")
    }
    /// The household inbox when a Telegram link code could not be made.
    static var inboxTelegramFailed: String {
        String(localized: "inbox.telegram.failed", defaultValue: "Telegram could not be linked.")
    }
    /// A Telegram link code: the bot's name to send it to, and the code.
    static func inboxTelegramCode(_ bot: String, _ code: String) -> String {
        String(format: String(localized: "inbox.telegram.code", defaultValue: "Send this code to @%1$@ on Telegram: %2$@. It works once and runs out soon."), bot, code)
    }
    /// An inbox proposal this person may not approve.
    static var inboxAskAdult: String {
        String(localized: "inbox.askAdult", defaultValue: "An adult approves calendar events. Ask one, or reject it.")
    }
    /// The inbox's edit sheet: its title.
    static var inboxEditTitle: String {
        String(localized: "inbox.edit.title", defaultValue: "Change it, then approve")
    }
    /// The inbox's edit sheet: the proposal's title.
    static var inboxEditName: String {
        String(localized: "inbox.edit.name", defaultValue: "Title")
    }
    /// The inbox's edit sheet: the day.
    static var inboxEditDay: String {
        String(localized: "inbox.edit.day", defaultValue: "Day")
    }
    /// The inbox's edit sheet: an event's start time.
    static var inboxEditTime: String {
        String(localized: "inbox.edit.time", defaultValue: "Time")
    }
    /// The inbox's edit sheet: an event's place.
    static var inboxEditLocation: String {
        String(localized: "inbox.edit.location", defaultValue: "Place")
    }
    /// The inbox's edit sheet: an event's calendar.
    static var inboxEditCalendar: String {
        String(localized: "inbox.edit.calendar", defaultValue: "Calendar")
    }
    /// The inbox's edit sheet: a list item's list.
    static var inboxEditList: String {
        String(localized: "inbox.edit.list", defaultValue: "List")
    }
    /// The inbox's edit sheet: which meal of the day.
    static var inboxEditSlot: String {
        String(localized: "inbox.edit.slot", defaultValue: "Meal")
    }
    /// The inbox's edit sheet: make an event that repeats a single one.
    static var inboxEditOnce: String {
        String(localized: "inbox.edit.once", defaultValue: "Only once")
    }
    /// The household inbox: approving did not work.
    static var inboxFailed: String {
        String(localized: "inbox.failed", defaultValue: "It could not be added. Try again.")
    }
    /// Quick add: it was added; %@ is the calendar's or the list's name.
    static func quickAdded(_ value1: String) -> String {
        String(format: String(localized: "quick.added", defaultValue: "Added to %@"), value1)
    }
    /// Quick add: the server refused; %1$@ is what was typed, %2$@ the server's reason.
    static func quickFailed(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "quick.failed", defaultValue: "Couldn’t add “%1$@”: %2$@"), value1, value2)
    }
    /// A notification: something added with no connection was refused later; %@ is what it was.
    static func outboxDropped(_ value1: String) -> String {
        String(format: String(localized: "outbox.dropped", defaultValue: "Couldn’t add “%@”"), value1)
    }
    /// An inbox item's heading; %1$@ is its title, %2$@ who shared it.
    static func inboxFrom(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "inbox.from", defaultValue: "%1$@, from %2$@"), value1, value2)
    }
    /// An inbox proposal: who it is for; %@ is their names.
    static func inboxFor(_ value1: String) -> String {
        String(format: String(localized: "inbox.for", defaultValue: "For %@"), value1)
    }
    /// An inbox proposal that repeats; %@ says how.
    static func inboxRepeats(_ value1: String) -> String {
        String(format: String(localized: "inbox.repeats", defaultValue: "Repeats (%@)"), value1)
    }
    /// The household inbox: a proposal was approved; %@ is its title.
    static func inboxAdded(_ value1: String) -> String {
        String(format: String(localized: "inbox.added", defaultValue: "Added: %@"), value1)
    }
    /// The household inbox: a proposal was rejected; %@ is its title.
    static func inboxRejected(_ value1: String) -> String {
        String(format: String(localized: "inbox.rejected", defaultValue: "Rejected: %@"), value1)
    }
    /// An inbox proposal's due date; %@ is the day.
    static func due(_ value1: String) -> String {
        String(format: String(localized: "inbox.due", defaultValue: "Due %@"), value1)
    }
    /// An inbox proposal's day, for an all-day event; %@ is the day.
    static func allDay(_ value1: String) -> String {
        String(format: String(localized: "inbox.allDay", defaultValue: "%@ (all day)"), value1)
    }

    static func kind(_ kind: QuickKind) -> String {
        switch kind {
        case .event: return quickKindEvent
        case .task: return quickKindTask
        case .todo: return quickKindTodo
        case .meal: return quickKindMeal
        }
    }

    static func hint(_ kind: QuickKind) -> String {
        switch kind {
        case .event: return quickHintEvent
        case .task: return quickHintTask
        case .todo: return quickHintTodo
        case .meal: return quickHintMeal
        }
    }

    /// A meal of the day by the server's word for it; an unknown one as it is.
    static func slot(_ slot: String) -> String {
        switch slot {
        case "breakfast": return quickSlotBreakfast
        case "lunch": return quickSlotLunch
        case "dinner": return quickSlotDinner
        case "side": return quickSlotSide
        default: return slot.prefix(1).uppercased() + slot.dropFirst()
        }
    }

    static func proposalKind(_ kind: String) -> String {
        switch kind {
        case "todo": return inboxKindTodo
        case "meal": return inboxKindMeal
        default: return inboxKindEvent
        }
    }

    static func sureness(_ sureness: InboxWords.Sureness) -> String {
        switch sureness {
        case .sure: return inboxSure
        case .likely: return inboxLikely
        case .check: return inboxCheck
        }
    }
}
