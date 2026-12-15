import Foundation

/// The words the widgets and the app both say, by id, with their US English
/// (the Android app's own: tv-app/tablet res/values/strings.xml). Each target's
/// String Catalog holds the same ids for translators.
enum SharedL10n {
    /// A next event with no time of day.
    static var allDay: String {
        String(localized: "widget.allDay", defaultValue: "All day")
    }
    /// A widget on a device that is not someone's own app yet.
    static var setup: String {
        String(localized: "widget.setup", defaultValue: "Open Homeframe to set up")
    }
    /// The next event widget: nothing left today.
    static var nothing: String {
        String(localized: "widget.nothing", defaultValue: "Nothing else today")
    }
    /// The next event widget: the small word above the event.
    static var next: String {
        String(localized: "widget.next", defaultValue: "Next")
    }
    /// The chores widget's heading.
    static var choresTitle: String {
        String(localized: "widget.chores.title", defaultValue: "Your chores today")
    }
    /// The chores widget: no chores today.
    static var choresNone: String {
        String(localized: "widget.chores.none", defaultValue: "Nothing on your list today")
    }
    /// The chores widget: how many are still to do; %lld is the number.
    static func choresLeft(_ count: Int) -> String {
        if count == 0 { return String(localized: "widget.chores.allDone", defaultValue: "All done") }
        if count == 1 { return String(localized: "widget.chores.left.one", defaultValue: "1 left") }
        return String(format: String(localized: "widget.chores.left.many", defaultValue: "%lld left"), count)
    }
    /// The chores widget, for VoiceOver: a chore still to do; %@ is its name.
    static func choreTodo(_ name: String) -> String {
        String(format: String(localized: "widget.chores.row.todo", defaultValue: "%@, not done"), name)
    }
    /// The chores widget, for VoiceOver: a chore that is done; %@ is its name.
    static func choreDone(_ name: String) -> String {
        String(format: String(localized: "widget.chores.row.done", defaultValue: "%@, done"), name)
    }
    /// The chores widget's heading over chores for anyone, or of someone away (#136).
    static var choresGrabs: String {
        String(localized: "widget.chores.grabs", defaultValue: "Up for grabs")
    }
    /// The chores widget's heading over the pets (#136).
    static var choresPets: String {
        String(localized: "widget.chores.pets", defaultValue: "Pets")
    }
    /// The chores widget, for VoiceOver: a chore up for grabs; %@ is its name.
    static func grabRow(_ name: String) -> String {
        String(format: String(localized: "widget.chores.grab.row", defaultValue: "%@, up for grabs. Tap to say you did it"), name)
    }
    /// The chores widget: when a pet was fed; %@ is the time.
    static func petFed(_ time: String) -> String {
        String(format: String(localized: "widget.chores.pet.fed", defaultValue: "Fed %@"), time)
    }
    /// The chores widget: when and by whom a pet was fed; %1$@ is the time, %2$@ the person.
    static func petFedBy(_ time: String, _ name: String) -> String {
        String(format: String(localized: "widget.chores.pet.fedBy", defaultValue: "Fed %1$@ · %2$@"), time, name)
    }
    /// The chores widget: a pet's next meal time; %@ is the time.
    static func petNext(_ time: String) -> String {
        String(format: String(localized: "widget.chores.pet.next", defaultValue: "Next meal %@"), time)
    }
    /// The chores widget: a pet not fed for this meal.
    static var petNotFed: String {
        String(localized: "widget.chores.pet.notFed", defaultValue: "Not fed yet")
    }
    /// The chores widget, for VoiceOver: a pet and how it stands; %1$@ is its name, %2$@ e.g. Not fed yet.
    static func petRow(_ name: String, _ words: String) -> String {
        String(format: String(localized: "widget.chores.pet.row", defaultValue: "%1$@, %2$@"), name, words)
    }
    /// The household widget's heading.
    static var householdTitle: String {
        String(localized: "widget.household.title", defaultValue: "Household")
    }
    /// The household widget: who is home; %@ is their names.
    static func home(_ names: String) -> String {
        String(format: String(localized: "widget.household.home", defaultValue: "Home: %@"), names)
    }
    /// The household widget: everyone is out.
    static var nobodyHome: String {
        String(localized: "widget.household.nobody", defaultValue: "Nobody’s home")
    }
    /// The household widget: what is open; %@ is the doors' and windows' names.
    static func open(_ names: String) -> String {
        String(format: String(localized: "widget.household.open", defaultValue: "Open: %@"), names)
    }
    /// The household widget: more open than fit; %1$@ is the names, %2$lld how many more.
    static func openMore(_ names: String, _ more: Int) -> String {
        String(format: String(localized: "widget.household.openMore", defaultValue: "Open: %1$@ and %2$lld more"),
               names, more)
    }
    /// The household widget: nothing is open.
    static var allClosed: String {
        String(localized: "widget.household.allClosed", defaultValue: "Doors and windows closed")
    }
    /// The household widget: the next event; %@ is its title and time.
    static func householdNext(_ event: String) -> String {
        String(format: String(localized: "widget.household.next", defaultValue: "Next: %@"), event)
    }
    /// The household widget: no event left today.
    static var householdNoEvent: String {
        String(localized: "widget.household.noEvent", defaultValue: "No more events today")
    }
    /// The messages widget's heading (Android's notification channel says the same).
    static var messagesTitle: String {
        String(localized: "widget.messages.title", defaultValue: "Messages for you")
    }
    /// The messages widget: none in the last week.
    static var messagesNone: String {
        String(localized: "widget.messages.none", defaultValue: "No messages this week")
    }
    /// The messages widget: placed, and not asked yet.
    static var messagesWaiting: String {
        String(localized: "widget.messages.waiting", defaultValue: "Your messages show here after the next check.")
    }
    /// The messages widget: an urgent one.
    static var messagesUrgent: String {
        String(localized: "widget.messages.urgent", defaultValue: "Urgent")
    }
    /// Who a message is from; %@ is their name.
    static func messageFrom(_ name: String) -> String {
        String(format: String(localized: "widget.messages.from", defaultValue: "From %@"), name)
    }
    /// The messages widget, for VoiceOver: one not seen yet; %1$@ is its words, %2$@ who and when.
    static func messageNew(_ text: String, _ meta: String) -> String {
        String(format: String(localized: "widget.messages.row.new", defaultValue: "New: %1$@. %2$@"), text, meta)
    }
    /// The Quick add control's name (Android's tile says the same).
    static var quickControlName: String {
        String(localized: "control.quick.name", defaultValue: "Quick add")
    }
    /// The control's name before a scene is chosen (Android's tile says the same).
    static var controlName: String {
        String(localized: "control.name", defaultValue: "Goodnight")
    }
    /// The control was pressed with no scene chosen.
    static var controlChoose: String {
        String(localized: "control.choose", defaultValue: "Choose what this runs in the Homeframe app’s settings.")
    }
    /// The control was pressed on a device that is not someone's own app.
    static var controlPersonalOnly: String {
        String(localized: "control.personalOnly", defaultValue: "This is for a personal Homeframe app. Open Homeframe to set it up.")
    }
    /// The control was pressed and the server did not answer.
    static var controlAway: String {
        String(localized: "control.away", defaultValue: "Can’t reach your Homeframe server.")
    }
    /// The control was pressed and the scene did not run, with no reason given.
    static var controlFailed: String {
        String(localized: "control.failed", defaultValue: "That didn’t run.")
    }
}
