import Foundation

/// Every word a person reads in the Apple TV app, by id, with its US English.
/// The String Catalog (Localizable.xcstrings in this folder) holds the same ids
/// for translators; the English here is what shows when a language has no
/// translation yet. Add a string in both.
enum TVL10n {
    /// First run: the screen's heading.
    static var setupTitle: String {
        String(localized: "setup.title", defaultValue: "Set up Homeframe")
    }
    /// First run: what the app is, under the heading.
    static var setupIntro: String {
        String(localized: "setup.intro", defaultValue: "This Apple TV shows your home: the day, who is home, this room's lights, the cameras, music and the morning brief.")
    }
    /// First run: what tvOS does not allow, said before pairing.
    static var setupLimits: String {
        String(localized: "setup.limits", defaultValue: "An Apple TV app is only connected while it is open. The doorbell and other alerts show here while Homeframe is on screen, not over another app.")
    }
    /// First run: while the network is searched.
    static var setupLooking: String {
        String(localized: "setup.looking", defaultValue: "Looking for your Homeframe server on this network…")
    }
    /// First run: nothing announced itself, so known addresses are tried.
    static var setupTryingKnown: String {
        String(localized: "setup.tryingKnown", defaultValue: "Trying the server this TV used before, and homeframe.local…")
    }
    /// First run: a server was found or typed; %@ is its address.
    static func setupAsking(_ value: String) -> String {
        String(format: String(localized: "setup.asking", defaultValue: "Asking %@ for a code…"), value)
    }
    /// First run: small capitals above the pairing code.
    static var setupCodeHeading: String {
        String(localized: "setup.code.heading", defaultValue: "THIS TV'S CODE")
    }
    /// First run: the code for VoiceOver; %@ is the code, a character at a time.
    static func setupCodeSpoken(_ value: String) -> String {
        String(format: String(localized: "setup.code.spoken", defaultValue: "Code %@"), value)
    }
    /// First run: what to do with the code. Screens, Add a screen and Enter the code on the screen are the admin's own labels.
    static var setupCodeSteps: String {
        String(localized: "setup.code.steps", defaultValue: "In the Homeframe admin, open Screens, then Add a screen, then Enter the code on the screen. Type this code and choose this TV's room.")
    }
    /// First run: under the code; %@ is the server's address.
    static func setupServer(_ value: String) -> String {
        String(format: String(localized: "setup.server", defaultValue: "Server: %@"), value)
    }
    /// First run: the button that goes back to choosing a server.
    static var setupOtherServer: String {
        String(localized: "setup.otherServer", defaultValue: "Use another server")
    }
    /// First run: the search found nothing.
    static var setupNothingAnswered: String {
        String(localized: "setup.nothingAnswered", defaultValue: "No Homeframe server answered on this network.")
    }
    /// First run: above the list of servers found.
    static var setupWhichServer: String {
        String(localized: "setup.whichServer", defaultValue: "More than one Homeframe server answered. Which one is yours?")
    }
    /// First run: the address field's label.
    static var setupAddressPrompt: String {
        String(localized: "setup.address.prompt", defaultValue: "Or type the address you open the Homeframe admin at.")
    }
    /// First run: an example address. Do not translate.
    static var setupAddressPlaceholder: String {
        String(localized: "setup.address.placeholder", defaultValue: "192.168.0.20:8080")
    }
    /// First run: the button that asks the typed server for a code.
    static var setupConnect: String {
        String(localized: "setup.connect", defaultValue: "Connect")
    }
    /// First run: the button that searches the network again.
    static var setupSearchAgain: String {
        String(localized: "setup.searchAgain", defaultValue: "Search again")
    }
    /// First run: what was typed is not an address.
    static var setupBadAddress: String {
        String(localized: "setup.badAddress", defaultValue: "That does not look like an address. Try something like 192.168.0.20:8080.")
    }
    /// First run: the server did not answer; %@ is its address.
    static func setupCantReach(_ value: String) -> String {
        String(format: String(localized: "setup.cantReach", defaultValue: "Can’t reach %@. Check the address, and that this TV is on your home network."), value)
    }
    /// First run: the server stopped answering while the code was shown.
    static var setupLostServer: String {
        String(localized: "setup.lostServer", defaultValue: "The server stopped answering. Asking for a new code…")
    }
    /// First run: the keychain refused the key.
    static var setupCouldNotSave: String {
        String(localized: "setup.couldNotSave", defaultValue: "This TV could not keep its key. Try again.")
    }
    /// First run: the server refused because the TV is not on the home network.
    static var setupRefusedNetwork: String {
        String(localized: "setup.refused.network", defaultValue: "The server only gives codes to screens on your home network.")
    }
    /// First run: the server refused because too many codes were asked for.
    static var setupRefusedTooMany: String {
        String(localized: "setup.refused.tooMany", defaultValue: "Too many codes were asked for. Try again in a moment.")
    }
    /// First run: the server has no pairing by code.
    static var setupRefusedOld: String {
        String(localized: "setup.refused.old", defaultValue: "That server is too old to pair by code. Update it first.")
    }
    /// First run: the server refused; %@ is the HTTP status.
    static func setupRefusedOther(_ value: String) -> String {
        String(format: String(localized: "setup.refused.other", defaultValue: "The server answered %@."), value)
    }
    /// The home screen before the server's first answer.
    static var connecting: String {
        String(localized: "house.connecting", defaultValue: "Connecting to your Homeframe server…")
    }
    /// A small notice at the top while the server is not answering.
    static var reconnecting: String {
        String(localized: "house.reconnecting", defaultValue: "Reconnecting to the server…")
    }
    /// A banner's title when the server or Home Assistant refused something.
    static var didNotWork: String {
        String(localized: "house.didNotWork", defaultValue: "That didn’t work")
    }
    /// A banner's words when a press could not be sent.
    static var serverNotAnswering: String {
        String(localized: "house.serverNotAnswering", defaultValue: "The server isn’t answering.")
    }
    /// The home screen's calendar card, and music's queue heading.
    static var upNext: String {
        String(localized: "home.upNext", defaultValue: "Up next")
    }
    /// The home screen's card of who is home and what is open.
    static var atHome: String {
        String(localized: "home.atHome", defaultValue: "At home")
    }
    /// An event's day.
    static var today: String {
        String(localized: "day.today", defaultValue: "Today")
    }
    /// An event's day.
    static var tomorrow: String {
        String(localized: "day.tomorrow", defaultValue: "Tomorrow")
    }
    /// An event that has started.
    static var now: String {
        String(localized: "day.now", defaultValue: "Now")
    }
    /// An event with no time.
    static var allDay: String {
        String(localized: "day.allDay", defaultValue: "All day")
    }
    /// After a person's name on the home screen: they are at home.
    static var personHome: String {
        String(localized: "person.home", defaultValue: "home")
    }
    /// After a person's name on the home screen: they are not at home.
    static var personAway: String {
        String(localized: "person.away", defaultValue: "away")
    }
    /// The front door's name when the house gave none.
    static var frontDoor: String {
        String(localized: "door.front", defaultValue: "Front door")
    }
    /// The garage door's name when the house gave none.
    static var garage: String {
        String(localized: "door.garage", defaultValue: "Garage")
    }
    /// A door that is unlocked; %@ is its name.
    static func doorUnlocked(_ value: String) -> String {
        String(format: String(localized: "door.unlocked", defaultValue: "%@ unlocked"), value)
    }
    /// A door that is locked; %@ is its name.
    static func doorLocked(_ value: String) -> String {
        String(format: String(localized: "door.locked", defaultValue: "%@ locked"), value)
    }
    /// A door or gate that is open; %@ is its name.
    static func doorOpen(_ value: String) -> String {
        String(format: String(localized: "door.open", defaultValue: "%@ open"), value)
    }
    /// The At home card in the evening when nothing is open.
    static var houseLockedUp: String {
        String(localized: "door.allLocked", defaultValue: "House locked up")
    }
    /// The lights tile and the lights screen's heading.
    static var lights: String {
        String(localized: "lights.title", defaultValue: "Lights")
    }
    /// Under the Lights tile: no light is on.
    static var lightsOff: String {
        String(localized: "lights.off", defaultValue: "All off")
    }
    /// Under the Lights tile; %lld is how many lights are on.
    static func lightsOn(_ value: Int) -> String {
        String(format: String(localized: "lights.on", defaultValue: "%lld on"), value)
    }
    /// The lights screen's first row while any light is on.
    static var lightsAllOff: String {
        String(localized: "lights.allOff", defaultValue: "Turn all off")
    }
    /// The lights screen's first row while every light is off.
    static var lightsMainOn: String {
        String(localized: "lights.mainOn", defaultValue: "Turn the main light on")
    }
    /// The lights screen: what the remote does.
    static var lightsHint: String {
        String(localized: "lights.hint", defaultValue: "Select turns a light on or off  ·  The sun buttons dim and brighten it")
    }
    /// A lit light's dimmer button, for VoiceOver; %@ is the light.
    static func lightDimmer(_ value: String) -> String {
        String(format: String(localized: "lights.dimmer", defaultValue: "Dim %@"), value)
    }
    /// A lit light's brighter button, for VoiceOver; %@ is the light.
    static func lightBrighter(_ value: String) -> String {
        String(format: String(localized: "lights.brighter", defaultValue: "Brighten %@"), value)
    }
    /// A room's quieter button, for VoiceOver; %@ is the room.
    static func roomQuieter(_ value: String) -> String {
        String(format: String(localized: "music.room.quieter", defaultValue: "%@ quieter"), value)
    }
    /// A room's louder button, for VoiceOver; %@ is the room.
    static func roomLouder(_ value: String) -> String {
        String(format: String(localized: "music.room.louder", defaultValue: "%@ louder"), value)
    }
    /// A light or switch that is on; also Shuffle's state.
    static var stateOn: String {
        String(localized: "state.on", defaultValue: "On")
    }
    /// A light or switch that is off; also Shuffle's and Repeat's state.
    static var stateOff: String {
        String(localized: "state.off", defaultValue: "Off")
    }
    /// A lock's state.
    static var stateLocked: String {
        String(localized: "state.locked", defaultValue: "Locked")
    }
    /// A lock's state.
    static var stateUnlocked: String {
        String(localized: "state.unlocked", defaultValue: "Unlocked")
    }
    /// The cameras tile and the cameras screen's heading.
    static var cameras: String {
        String(localized: "cameras.title", defaultValue: "Cameras")
    }
    /// Under the Cameras tile, with one camera.
    static var cameraCountOne: String {
        String(localized: "cameras.count.one", defaultValue: "1 camera")
    }
    /// Under the Cameras tile; %lld is how many (2 or more).
    static func cameraCountMany(_ value: Int) -> String {
        String(format: String(localized: "cameras.count.many", defaultValue: "%lld cameras"), value)
    }
    /// The cameras screen when the server has no camera connection and gave no reason.
    static var camerasNone: String {
        String(localized: "cameras.none", defaultValue: "No camera connection")
    }
    /// The cameras screen when the server has no Frigate connection (`camera_message_key` "no_frigate").
    static var camerasNeedFrigate: String {
        String(localized: "cameras.needFrigate",
               defaultValue: "Cameras need Frigate: connect it in the admin, under Connections.")
    }
    /// What the cameras screen says with no camera connection: the server's reason by its key in the
    /// TV's language, else its own words (an older server, or a reason this app does not know), else
    /// "No camera connection" (#240).
    static func cameraReason(key: String, message: String) -> String {
        if key == "no_frigate" { return camerasNeedFrigate }
        return message.isEmpty ? camerasNone : message
    }
    /// The cameras screen: these are not live video.
    static var camerasStills: String {
        String(localized: "cameras.stills", defaultValue: "Still pictures, refreshed every few seconds")
    }
    /// Over a camera's picture when a refresh failed.
    static var cameraNotAnswering: String {
        String(localized: "cameras.notAnswering", defaultValue: "Not answering. This is the last picture.")
    }
    /// The music tile.
    static var music: String {
        String(localized: "music.title", defaultValue: "Music")
    }
    /// Music mode's name, as the rest of Homeframe says it.
    static var musicMode: String {
        String(localized: "music.mode", defaultValue: "Music mode")
    }
    /// Under the Music tile while a session is on.
    static var musicModeOn: String {
        String(localized: "music.mode.on", defaultValue: "Music mode is on")
    }
    /// The music screen with nothing playing.
    static var musicNothing: String {
        String(localized: "music.nothing", defaultValue: "Nothing is playing")
    }
    /// The music screen with nothing playing: where music is started.
    static var musicNothingHint: String {
        String(localized: "music.nothing.hint", defaultValue: "Start music from a wall screen, your phone or Music Assistant, and it shows here.")
    }
    /// A guest's TV: music is view only.
    static var musicNotYours: String {
        String(localized: "music.notYours", defaultValue: "This TV can see the music, not change it.")
    }
    /// A music call the server refused without saying why.
    static var musicRefused: String {
        String(localized: "music.refused", defaultValue: "The server didn’t take it.")
    }
    /// The button that starts music mode in this room; %@ is the room.
    static func musicStartHere(_ value: String) -> String {
        String(format: String(localized: "music.start.here", defaultValue: "Music mode in %@"), value)
    }
    /// The button that starts music mode in every room.
    static var musicStartEverywhere: String {
        String(localized: "music.start.everywhere", defaultValue: "Music mode everywhere")
    }
    /// The music screen: what the remote does.
    static var musicHint: String {
        String(localized: "music.hint", defaultValue: "The remote’s Play/Pause button works here and on the home screen  ·  The speakers play, not the TV")
    }
    /// The progress line for VoiceOver; the position, then the length.
    static func musicPosition(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "music.position", defaultValue: "%1$@ of %2$@"), value1, value2)
    }
    /// The button that ends the session.
    static var endMusicMode: String {
        String(localized: "music.end", defaultValue: "End music mode")
    }
    /// The button and screen for music mode's rooms.
    static var roomsAndVolume: String {
        String(localized: "music.rooms", defaultValue: "Rooms and volume")
    }
    /// The rooms screen: what the remote does.
    static var roomsHint: String {
        String(localized: "music.rooms.hint", defaultValue: "Select adds or removes a room  ·  The speaker buttons set its volume")
    }
    /// A room whose speaker cannot be reached.
    static var roomUnavailable: String {
        String(localized: "music.room.unavailable", defaultValue: "Not available")
    }
    /// A room that is not in the session.
    static var roomNotPlaying: String {
        String(localized: "music.room.out", defaultValue: "Not playing")
    }
    /// A room in the session whose volume is unknown.
    static var roomPlaying: String {
        String(localized: "music.room.in", defaultValue: "Playing")
    }
    /// A room in the session that is muted.
    static var roomMuted: String {
        String(localized: "music.room.muted", defaultValue: "Muted")
    }
    /// A volume; %lld is the percent.
    static func volumeLevel(_ value: Int) -> String {
        String(format: String(localized: "music.volume.level", defaultValue: "Volume %lld%%"), value)
    }
    /// The button that lowers the whole session's volume.
    static var volumeDown: String {
        String(localized: "music.volume.down", defaultValue: "Quieter")
    }
    /// The button that raises the whole session's volume.
    static var volumeUp: String {
        String(localized: "music.volume.up", defaultValue: "Louder")
    }
    /// The shuffle button; %@ is On or Off.
    static func shuffle(_ value: String) -> String {
        String(format: String(localized: "music.shuffle", defaultValue: "Shuffle · %@"), value)
    }
    /// The repeat button; %@ is Off, All or One.
    static func repeatMode(_ value: String) -> String {
        String(format: String(localized: "music.repeat", defaultValue: "Repeat · %@"), value)
    }
    /// Repeat's state: the whole queue.
    static var repeatAll: String {
        String(localized: "music.repeat.all", defaultValue: "All")
    }
    /// Repeat's state: this song.
    static var repeatOne: String {
        String(localized: "music.repeat.one", defaultValue: "One")
    }
    /// The previous-track button, for VoiceOver.
    static var previous: String {
        String(localized: "music.previous", defaultValue: "Previous")
    }
    /// The next-track button, for VoiceOver.
    static var next: String {
        String(localized: "music.next", defaultValue: "Next")
    }
    /// The play button, for VoiceOver.
    static var play: String {
        String(localized: "music.play", defaultValue: "Play")
    }
    /// The pause button, for VoiceOver.
    static var pause: String {
        String(localized: "music.pause", defaultValue: "Pause")
    }
    /// The now-playing card's heading; %@ is the rooms.
    static func nowPlayingIn(_ value: String) -> String {
        String(format: String(localized: "music.nowPlayingIn", defaultValue: "Now playing · %@"), value)
    }
    /// The now-playing card's song, for VoiceOver; %@ is the title.
    static func openMusic(_ value: String) -> String {
        String(format: String(localized: "music.open", defaultValue: "%@. Open music"), value)
    }
    /// The brief's tile.
    static var brief: String {
        String(localized: "brief.title", defaultValue: "Morning brief")
    }
    /// The brief's greeting.
    static var goodMorning: String {
        String(localized: "brief.goodMorning", defaultValue: "Good morning")
    }
    /// The brief's greeting.
    static var goodAfternoon: String {
        String(localized: "brief.goodAfternoon", defaultValue: "Good afternoon")
    }
    /// The brief's greeting.
    static var goodEvening: String {
        String(localized: "brief.goodEvening", defaultValue: "Good evening")
    }
    /// The greeting when names follow on the next line; %@ is the greeting.
    static func greetingTo(_ value: String) -> String {
        String(format: String(localized: "brief.greetingTo", defaultValue: "%@,"), value)
    }
    /// Names joined: the first ones, then the last.
    static func listAnd(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "brief.listAnd", defaultValue: "%1$@ and %2$@"), value1, value2)
    }
    /// The brief's weather card.
    static var weather: String {
        String(localized: "brief.weather", defaultValue: "Weather")
    }
    /// The brief's card of doors and lights.
    static var beforeYouGo: String {
        String(localized: "brief.beforeYouGo", defaultValue: "Before you go")
    }
    /// Today's forecast; the high, then the low.
    static func highLow(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "brief.highLow", defaultValue: "High %1$@ · Low %2$@"), value1, value2)
    }
    /// The brief's Today card with no events.
    static var briefNothingOn: String {
        String(localized: "brief.nothingOn", defaultValue: "Nothing on the calendar today")
    }
    /// The brief's Before you go card with nothing to say.
    static var briefAllSet: String {
        String(localized: "brief.allSet", defaultValue: "Nothing to check")
    }
    /// The brief's Before you go card, one light on.
    static var briefLightsOnOne: String {
        String(localized: "brief.lightsOn.one", defaultValue: "1 light is on in this room")
    }
    /// The brief's Before you go card; %lld is how many (2 or more).
    static func briefLightsOnMany(_ value: Int) -> String {
        String(format: String(localized: "brief.lightsOn.many", defaultValue: "%lld lights are on in this room"), value)
    }
    /// Under the brief: how to leave it.
    static var briefHint: String {
        String(localized: "brief.hint", defaultValue: "Press Select or Back for the home screen")
    }
    /// How long they slept; %lld is hours.
    static func sleptHours(_ value: Int) -> String {
        String(format: String(localized: "brief.slept.hours", defaultValue: "Slept %lldh"), value)
    }
    /// How long they slept; %lld is minutes.
    static func sleptMinutes(_ value: Int) -> String {
        String(format: String(localized: "brief.slept.minutes", defaultValue: "Slept %lldm"), value)
    }
    /// How long they slept; hours, then minutes.
    static func sleptHoursMinutes(_ value1: Int, _ value2: Int) -> String {
        String(format: String(localized: "brief.slept.both", defaultValue: "Slept %1$lldh %2$lldm"), value1, value2)
    }
    /// When to leave; %@ is the time.
    static func leaveBy(_ value: String) -> String {
        String(format: String(localized: "brief.leaveBy", defaultValue: "Leave by %@"), value)
    }
    /// When someone leaves; their name, then the time.
    static func leavesBy(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "brief.leavesBy", defaultValue: "%1$@ leaves by %2$@"), value1, value2)
    }
    /// When to leave; %lld is minutes from now.
    static func leavingIn(_ value: Int) -> String {
        String(format: String(localized: "brief.leavingIn", defaultValue: "Leaving in %lld min"), value)
    }
    /// When someone leaves; their name, then minutes from now.
    static func leavesIn(_ value1: String, _ value2: Int) -> String {
        String(format: String(localized: "brief.leavesIn", defaultValue: "%1$@ leaves in %2$lld min"), value1, value2)
    }
    /// A leave time just passed; %@ is the time.
    static func wasLeaving(_ value: String) -> String {
        String(format: String(localized: "brief.wasLeaving", defaultValue: "Was leaving at %@"), value)
    }
    /// A leave time just passed; their name, then the time.
    static func wasLeavingNamed(_ value1: String, _ value2: String) -> String {
        String(format: String(localized: "brief.wasLeavingNamed", defaultValue: "%1$@ was leaving at %2$@"), value1, value2)
    }
    /// A closing note on the brief.
    static var noteWonderfulDay: String {
        String(localized: "brief.note.wonderful", defaultValue: "Have a wonderful day.")
    }
    /// A closing note on the brief.
    static var noteTakeItEasy: String {
        String(localized: "brief.note.easy", defaultValue: "Take it easy today.")
    }
    /// A closing note on the brief.
    static var noteYouGotThis: String {
        String(localized: "brief.note.gotThis", defaultValue: "You’ve got this.")
    }
    /// The settings tile and screen.
    static var settings: String {
        String(localized: "settings.title", defaultValue: "Settings")
    }
    /// The settings' card of facts about the TV.
    static var settingsAbout: String {
        String(localized: "settings.about", defaultValue: "This TV")
    }
    /// A fact's name: the TV's room.
    static var settingsRoom: String {
        String(localized: "settings.room", defaultValue: "Room")
    }
    /// A fact's name: the server's address.
    static var settingsServer: String {
        String(localized: "settings.server", defaultValue: "Server")
    }
    /// A fact's name: whether the TV is connected.
    static var settingsStatus: String {
        String(localized: "settings.status", defaultValue: "Status")
    }
    /// A fact's name.
    static var settingsVersion: String {
        String(localized: "settings.version", defaultValue: "App version")
    }
    /// The TV is connected to the server and Home Assistant.
    static var statusConnected: String {
        String(localized: "settings.status.connected", defaultValue: "Connected")
    }
    /// The server answers and Home Assistant has not yet.
    static var statusNoHA: String {
        String(localized: "settings.status.noHA", defaultValue: "Connected, waiting for Home Assistant")
    }
    /// The server is not answering.
    static var statusNoServer: String {
        String(localized: "settings.status.noServer", defaultValue: "Not connected")
    }
    /// The button that forgets the pairing.
    static var settingsSetUpAgain: String {
        String(localized: "settings.setUpAgain", defaultValue: "Set up again")
    }
    /// The question before the pairing is forgotten.
    static var settingsSetUpAgainAsk: String {
        String(localized: "settings.setUpAgain.ask", defaultValue: "Set this TV up again?")
    }
    /// Under the question: what happens.
    static var settingsSetUpAgainDetail: String {
        String(localized: "settings.setUpAgain.detail", defaultValue: "It forgets its server and shows a new code. The TV stays listed in the Homeframe admin until you remove it there.")
    }
    /// A dialog's cancel button.
    static var cancel: String {
        String(localized: "common.cancel", defaultValue: "Cancel")
    }
    /// The settings' card of what an Apple TV cannot do.
    static var settingsLimitsTitle: String {
        String(localized: "settings.limits", defaultValue: "Good to know")
    }
    /// What tvOS does not allow.
    static var limitOpenOnly: String {
        String(localized: "settings.limit.openOnly", defaultValue: "An Apple TV app is only connected while it is open, so the admin shows this TV as closed the rest of the time.")
    }
    /// What tvOS does not allow.
    static var limitDoorbell: String {
        String(localized: "settings.limit.doorbell", defaultValue: "The doorbell and other alerts show here while Homeframe is on screen. tvOS lets no app appear over another, so they cannot interrupt a show.")
    }
    /// What this version does not do.
    static var limitCameras: String {
        String(localized: "settings.limit.cameras", defaultValue: "Cameras are still pictures refreshed every few seconds, not live video.")
    }
    /// Where the TV is configured.
    static var limitAdmin: String {
        String(localized: "settings.limit.admin", defaultValue: "What this TV shows (its room, calendars, lights and cameras) is set in the Homeframe admin, under Screens.")
    }
    /// A weather condition.
    static var weatherSunny: String {
        String(localized: "weather.sunny", defaultValue: "Sunny")
    }
    /// A weather condition, at night.
    static var weatherClear: String {
        String(localized: "weather.clear", defaultValue: "Clear")
    }
    /// A weather condition.
    static var weatherPartlyCloudy: String {
        String(localized: "weather.partlyCloudy", defaultValue: "Partly cloudy")
    }
    /// A weather condition.
    static var weatherCloudy: String {
        String(localized: "weather.cloudy", defaultValue: "Cloudy")
    }
    /// A weather condition.
    static var weatherFog: String {
        String(localized: "weather.fog", defaultValue: "Fog")
    }
    /// A weather condition.
    static var weatherRain: String {
        String(localized: "weather.rain", defaultValue: "Rain")
    }
    /// A weather condition.
    static var weatherHeavyRain: String {
        String(localized: "weather.heavyRain", defaultValue: "Heavy rain")
    }
    /// A weather condition.
    static var weatherSnow: String {
        String(localized: "weather.snow", defaultValue: "Snow")
    }
    /// A weather condition.
    static var weatherSleet: String {
        String(localized: "weather.sleet", defaultValue: "Sleet")
    }
    /// A weather condition.
    static var weatherHail: String {
        String(localized: "weather.hail", defaultValue: "Hail")
    }
    /// A weather condition.
    static var weatherThunder: String {
        String(localized: "weather.thunder", defaultValue: "Thunderstorms")
    }
    /// A weather condition.
    static var weatherWindy: String {
        String(localized: "weather.windy", defaultValue: "Windy")
    }
    /// The button and screen for music mode's queue.
    static var queue: String {
        String(localized: "music.queue", defaultValue: "Queue")
    }
    /// The button and screen that search the music library.
    static var search: String {
        String(localized: "music.search", defaultValue: "Search")
    }
    /// A guest's TV: the button and screen that search for a song to add to the queue.
    static var addSongs: String {
        String(localized: "music.addSongs", defaultValue: "Add songs")
    }
    /// The search box's placeholder.
    static var searchPrompt: String {
        String(localized: "music.search.prompt", defaultValue: "Search music")
    }
    /// The search screen: what the remote does.
    static var searchHint: String {
        String(localized: "music.search.hint", defaultValue: "Select the box to type or dictate  ·  Select a result to play it")
    }
    /// A guest's search screen: what the remote does.
    static var searchHintGuest: String {
        String(localized: "music.search.hint.guest", defaultValue: "Select the box to type or dictate  ·  Select a song to add it to the queue")
    }
    /// While the library is searched.
    static var searchSearching: String {
        String(localized: "music.search.searching", defaultValue: "Searching…")
    }
    /// A search found nothing; %@ is what was typed.
    static func searchNothing(_ value: String) -> String {
        String(format: String(localized: "music.search.nothing", defaultValue: "Nothing found for “%@”"), value)
    }
    /// A search got no answer from the server or Home Assistant.
    static var searchFailed: String {
        String(localized: "music.search.failed", defaultValue: "The search didn’t answer. Select the box to try again.")
    }
    /// A row of search results.
    static var searchPlaylists: String {
        String(localized: "music.search.playlists", defaultValue: "Playlists")
    }
    /// A row of search results.
    static var searchArtists: String {
        String(localized: "music.search.artists", defaultValue: "Artists")
    }
    /// A row of search results.
    static var searchAlbums: String {
        String(localized: "music.search.albums", defaultValue: "Albums")
    }
    /// A row of search results.
    static var searchSongs: String {
        String(localized: "music.search.songs", defaultValue: "Songs")
    }
    /// A row of search results.
    static var searchRadio: String {
        String(localized: "music.search.radio", defaultValue: "Radio")
    }
    /// A search result's or a queued song's option.
    static var pickPlayNow: String {
        String(localized: "music.pick.now", defaultValue: "Play now")
    }
    /// A search result's or a queued song's option.
    static var pickPlayNext: String {
        String(localized: "music.pick.next", defaultValue: "Play next")
    }
    /// A search result's option.
    static var pickAdd: String {
        String(localized: "music.pick.add", defaultValue: "Add to the queue")
    }
    /// A search result's option outside music mode; %@ is the speaker's room.
    static func pickPlayIn(_ value: String) -> String {
        String(format: String(localized: "music.pick.in", defaultValue: "Play in %@"), value)
    }
    /// A guest's TV chose a song with no music mode on.
    static var pickNotPlaying: String {
        String(localized: "music.pick.notPlaying", defaultValue: "Music is not playing right now. Your host can start it.")
    }
    /// A guest's TV chose an album, a playlist or an artist.
    static var pickSongsOnly: String {
        String(localized: "music.pick.songsOnly", defaultValue: "Guests can add songs one at a time.")
    }
    /// A TV that may not use music chose a search result.
    static var pickNotAllowed: String {
        String(localized: "music.pick.notAllowed", defaultValue: "Music is not available on this screen.")
    }
    /// A search result was chosen and the house has no speaker for this TV.
    static var pickNoSpeaker: String {
        String(localized: "music.pick.noSpeaker", defaultValue: "There is no speaker to play on.")
    }
    /// Said after a song was added.
    static var musicAdded: String {
        String(localized: "music.added", defaultValue: "Added to the queue")
    }
    /// Said after a guest's song was added; %lld is its place in line.
    static func musicAddedPlace(_ value: Int) -> String {
        String(format: String(localized: "music.added.place", defaultValue: "Added. It is number %lld in line."), value)
    }
    /// Said after a search result was sent to a speaker outside music mode.
    static var musicSent: String {
        String(localized: "music.sent", defaultValue: "Sent to the speaker")
    }
    /// Beside the queue's song that is playing.
    static var queueNow: String {
        String(localized: "music.queue.now", defaultValue: "Playing now")
    }
    /// Beside a song of the queue that has already played.
    static var queuePlayed: String {
        String(localized: "music.queue.played", defaultValue: "Played")
    }
    /// Under the queue's heading when the queue is longer than what is listed; how many are listed, then how many there are.
    static func queueShowing(_ value1: Int, _ value2: Int) -> String {
        String(format: String(localized: "music.queue.showing", defaultValue: "Showing %1$lld of %2$lld"), value1, value2)
    }
    /// Under the queue's heading: the playing song's place, then how many there are.
    static func queuePlace(_ value1: Int, _ value2: Int) -> String {
        String(format: String(localized: "music.queue.place", defaultValue: "Song %1$lld of %2$lld"), value1, value2)
    }
    /// The button that empties the queue, and the dialog's button that confirms it.
    static var queueClear: String {
        String(localized: "music.queue.clear", defaultValue: "Clear the queue")
    }
    /// The dialog before the queue is emptied.
    static var queueClearAsk: String {
        String(localized: "music.queue.clear.ask", defaultValue: "Clear the queue? The song playing now stays.")
    }
    /// The dialog's button that leaves the queue as it is.
    static var queueKeep: String {
        String(localized: "music.queue.keep", defaultValue: "Keep the queue")
    }
    /// The queue screen with no songs.
    static var queueEmpty: String {
        String(localized: "music.queue.empty", defaultValue: "Nothing queued yet.")
    }
    /// A guest's queue screen with no songs.
    static var queueEmptyGuest: String {
        String(localized: "music.queue.empty.guest", defaultValue: "Nothing queued yet. Add songs to start one.")
    }
    /// The queue screen: what the remote does.
    static var queueHint: String {
        String(localized: "music.queue.hint", defaultValue: "Select a song to play it now, move it or remove it")
    }
    /// A guest's queue screen.
    static var queueHintGuest: String {
        String(localized: "music.queue.hint.guest", defaultValue: "This TV can see the queue, not change it.")
    }
    /// A queued song's option.
    static var queueMoveUp: String {
        String(localized: "music.queue.up", defaultValue: "Move up")
    }
    /// A queued song's option.
    static var queueMoveDown: String {
        String(localized: "music.queue.down", defaultValue: "Move down")
    }
    /// A queued song's option.
    static var queueRemove: String {
        String(localized: "music.queue.remove", defaultValue: "Remove from the queue")
    }
    /// The only option of the song that is playing now.
    static var queueKeepPlaying: String {
        String(localized: "music.queue.keepPlaying", defaultValue: "Keep playing")
    }
    /// A search result's option outside music mode, when the speaker has no name to say.
    static var pickPlayHere: String {
        String(localized: "music.pick.here", defaultValue: "Play here")
    }
    /// One camera full screen: the picture is live video.
    static var cameraLive: String {
        String(localized: "cameras.live", defaultValue: "Live")
    }
    /// One camera full screen: stills are shown while live video starts.
    static var cameraLiveStarting: String {
        String(localized: "cameras.live.starting", defaultValue: "Starting live video…")
    }
    /// One camera full screen: live video did not start or stopped, and stills are shown.
    static var cameraLiveFailed: String {
        String(localized: "cameras.live.failed", defaultValue: "Live video isn’t available. Stills, refreshed every second.")
    }
    /// One camera full screen on a server that offers no live video.
    static var cameraStillsEachSecond: String {
        String(localized: "cameras.full.stills", defaultValue: "Stills, refreshed every second")
    }
    /// One camera full screen: what the remote does.
    static var cameraSwitchHint: String {
        String(localized: "cameras.full.switch", defaultValue: "Left and right: another camera")
    }
    /// The cameras screen on a server that offers live video.
    static var camerasStillsThenLive: String {
        String(localized: "cameras.stills.thenLive", defaultValue: "Stills here, refreshed every few seconds  ·  Select a camera to watch it live")
    }
    /// Settings, what an Apple TV does differently: cameras, on a server that offers live video.
    static var limitCamerasLive: String {
        String(localized: "settings.limit.cameras.live", defaultValue: "One camera full screen is live video, a few seconds behind. The cameras together are still pictures, refreshed every few seconds.")
    }

    /// Under the Cameras tile: how many cameras.
    static func cameraCount(_ count: Int) -> String {
        count == 1 ? cameraCountOne : cameraCountMany(count)
    }

    /// The brief's Before you go card: how many of the room's lights are on.
    static func briefLightsOn(_ count: Int) -> String {
        count == 1 ? briefLightsOnOne : briefLightsOnMany(count)
    }

    // MARK: the lists page (#241) and a task's details (#239)
    /// The lists page's heading and its home tile.
    static var lists: String {
        String(localized: "lists.title", defaultValue: "Lists")
    }
    /// While the lists are read.
    static var listsLoading: String {
        String(localized: "lists.loading", defaultValue: "Loading the lists…")
    }
    /// The server did not answer, or the list's service is away.
    static var listsUnavailable: String {
        String(localized: "lists.unavailable", defaultValue: "The lists can't be read right now.")
    }
    /// The TV's profile reads no lists.
    static var listsNone: String {
        String(localized: "lists.none", defaultValue: "There are no lists for this TV.")
    }
    /// An empty list.
    static var listsEmpty: String {
        String(localized: "lists.empty", defaultValue: "Nothing on this list.")
    }
    /// The TV's profile may read the list but not change it.
    static var listsReadOnly: String {
        String(localized: "lists.readOnly", defaultValue: "Only to look at on this TV.")
    }
    /// Under a task: its due date has passed.
    static var listsOverdue: String {
        String(localized: "lists.due.overdue", defaultValue: "Overdue")
    }
    /// Under a task.
    static var listsDueToday: String {
        String(localized: "lists.due.today", defaultValue: "Due today")
    }
    /// Under a task.
    static var listsDueTomorrow: String {
        String(localized: "lists.due.tomorrow", defaultValue: "Due tomorrow")
    }
    /// Under a task.
    static var listsHigh: String {
        String(localized: "lists.priority.high", defaultValue: "High priority")
    }
    /// Under a task.
    static var listsMedium: String {
        String(localized: "lists.priority.medium", defaultValue: "Medium priority")
    }
    /// Under a task.
    static var listsLow: String {
        String(localized: "lists.priority.low", defaultValue: "Low priority")
    }
    /// Under a task: changed here, not yet taken by the task manager the list is kept in.
    static var listsWaiting: String {
        String(localized: "lists.waiting", defaultValue: "Waiting to sync")
    }
    /// The button at a task's end that opens its due date, priority and sub-task.
    static var listsDetails: String {
        String(localized: "lists.details", defaultValue: "Details")
    }
    /// The task editor: the due date row.
    static var listsDetailsDue: String {
        String(localized: "lists.details.due", defaultValue: "Due")
    }
    /// The task editor: the due time row.
    static var listsDetailsTime: String {
        String(localized: "lists.details.time", defaultValue: "Time")
    }
    /// The task editor: a due day.
    static var listsDetailsToday: String {
        String(localized: "lists.details.today", defaultValue: "Today")
    }
    /// The task editor: a due day.
    static var listsDetailsTomorrow: String {
        String(localized: "lists.details.tomorrow", defaultValue: "Tomorrow")
    }
    /// The task editor: clears the due date.
    static var listsDetailsNoDate: String {
        String(localized: "lists.details.noDate", defaultValue: "No due date")
    }
    /// The task editor: keeps just the day.
    static var listsDetailsNoTime: String {
        String(localized: "lists.details.noTime", defaultValue: "No time")
    }
    /// The task editor's − button, for VoiceOver.
    static var listsDetailsDayEarlier: String {
        String(localized: "lists.details.dayEarlier", defaultValue: "A day earlier")
    }
    /// The task editor's + button, for VoiceOver.
    static var listsDetailsDayLater: String {
        String(localized: "lists.details.dayLater", defaultValue: "A day later")
    }
    /// The time's − button, for VoiceOver.
    static var listsDetailsTimeEarlier: String {
        String(localized: "lists.details.timeEarlier", defaultValue: "Earlier")
    }
    /// The time's + button, for VoiceOver.
    static var listsDetailsTimeLater: String {
        String(localized: "lists.details.timeLater", defaultValue: "Later")
    }
    /// The task editor: the priority row.
    static var listsDetailsPriority: String {
        String(localized: "lists.details.priority", defaultValue: "Priority")
    }
    /// The task editor: no priority.
    static var listsDetailsNoPriority: String {
        String(localized: "lists.details.noPriority", defaultValue: "None")
    }
    /// The task editor: a priority.
    static var listsDetailsHigh: String {
        String(localized: "lists.details.high", defaultValue: "High")
    }
    /// The task editor: a priority.
    static var listsDetailsMedium: String {
        String(localized: "lists.details.medium", defaultValue: "Medium")
    }
    /// The task editor: a priority.
    static var listsDetailsLow: String {
        String(localized: "lists.details.low", defaultValue: "Low")
    }
    /// The task editor: the task this one sits under.
    static var listsDetailsParent: String {
        String(localized: "lists.details.parent", defaultValue: "Sub-task of")
    }
    /// The task editor: under no task.
    static var listsDetailsNoParent: String {
        String(localized: "lists.details.noParent", defaultValue: "Not a sub-task")
    }
    /// The task editor: its parent is ticked off, so not on the list.
    static var listsDetailsHiddenParent: String {
        String(localized: "lists.details.hiddenParent", defaultValue: "A task not shown")
    }
    /// The task editor's button.
    static var listsDetailsSave: String {
        String(localized: "lists.details.save", defaultValue: "Save")
    }
    /// The task editor's button.
    static var listsDetailsCancel: String {
        String(localized: "lists.details.cancel", defaultValue: "Cancel")
    }
    /// While a change is sent.
    static var listsDetailsSaving: String {
        String(localized: "lists.details.saving", defaultValue: "Saving…")
    }
    /// The server did not answer a change.
    static var listsDetailsFailed: String {
        String(localized: "lists.details.failed", defaultValue: "Couldn't change the task.")
    }
    /// Under a task; %@ is its time.
    static func listsDueTodayAt(_ value: String) -> String {
        String(format: String(localized: "lists.due.todayAt", defaultValue: "Due today %@"), value)
    }
    /// Under a task; %@ is its time.
    static func listsDueTomorrowAt(_ value: String) -> String {
        String(format: String(localized: "lists.due.tomorrowAt", defaultValue: "Due tomorrow %@"), value)
    }
    /// Under a task; %@ is its day, like Dec 24.
    static func listsDueOn(_ value: String) -> String {
        String(format: String(localized: "lists.due.on", defaultValue: "Due %@"), value)
    }
    /// The Details button for VoiceOver; %@ is the task.
    static func listsDetailsOf(_ value: String) -> String {
        String(format: String(localized: "lists.details.of", defaultValue: "Details of %@"), value)
    }
}
