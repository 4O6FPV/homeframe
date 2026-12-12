import SwiftUI

/// The morning brief (MorningUi.kt): a greeting for whoever is in the room,
/// the weather, today, and what to know before leaving. On the Android TV the
/// server brings it up in the morning by itself; an Apple TV shows it when the
/// app is opened, or when the server asks while the app is open.
struct TVBriefView: View {
    @ObservedObject var house: TVHouse
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool

    var body: some View {
        TVClock { now in
            ZStack {
                backdrop
                VStack(alignment: .leading, spacing: 0) {
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 6) {
                            greeting(now)
                            Text(TVFormat.dayDate(now)).font(TVStyle.font(38)).foregroundStyle(TVStyle.sub)
                        }
                        Spacer()
                        Text(TVFormat.clock(now))
                            .font(.system(size: 150, weight: .thin).monospacedDigit())
                            .foregroundStyle(.white.opacity(0.9))
                    }
                    Spacer(minLength: 20)
                    HStack(alignment: .top, spacing: 28) {
                        weatherCard(now).frame(maxWidth: .infinity)
                        todayCard(now).frame(maxWidth: .infinity)
                        beforeYouGoCard.frame(maxWidth: .infinity)
                    }
                    let notes = BriefLogic.notes(configured: house.config.morningNotes,
                                                 pets: house.config.entities.petNames)
                    if !notes.isEmpty {
                        let day = Int(now.timeIntervalSince1970 / 86_400)
                        Label(notes[day % notes.count], systemImage: "heart")
                            .font(TVStyle.font(36, .light))
                            .foregroundStyle(.white.opacity(0.85))
                            .frame(maxWidth: .infinity)
                            .padding(.top, 36)
                    }
                    TVHint(words: TVL10n.briefHint)
                        .frame(maxWidth: .infinity)
                        .padding(.top, 10)
                }
                .padding(.horizontal, TVStyle.marginX + 20)
                .padding(.vertical, TVStyle.marginY)
            }
        }
        .focusable()
        .focused($focused)
        .onAppear { focused = true }
        .onTapGesture { dismiss() }
        .accessibilityIdentifier("brief")
        .toolbar(.hidden, for: .navigationBar)
    }

    private var backdrop: some View {
        ZStack {
            Color(red: 0.03, green: 0.04, blue: 0.06)
            RadialGradient(colors: [Color(red: 0.42, green: 0.36, blue: 0.24).opacity(0.5), .clear],
                           center: UnitPoint(x: 0.78, y: 0.2), startRadius: 0, endRadius: 700)
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }

    private func greeting(_ now: Date) -> some View {
        let hour = Calendar.current.component(.hour, from: now)
        var names = BriefLogic.names(house.bundle.brief)
        if names.isEmpty { names = HomeLogic.homeNames(house.config, states: house.states) }
        let words = BriefLogic.greeting(hour: hour)
        return VStack(alignment: .leading, spacing: 0) {
            Text(names.isEmpty ? words : TVL10n.greetingTo(words))
            if !names.isEmpty { Text(BriefLogic.joinNames(names)) }
        }
        .font(TVStyle.font(80, .light))
        .foregroundStyle(.white.opacity(0.94))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("brief-greeting")
    }

    private func weatherCard(_ now: Date) -> some View {
        TVCard(title: TVL10n.weather) {
            if let weather = house.weather {
                HStack(spacing: 20) {
                    Image(systemName: HomeLogic.conditionSymbol(weather.condition, night: house.night))
                        .symbolRenderingMode(.multicolor).font(.system(size: 64))
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(HomeLogic.degrees(weather.temp))  \(HomeLogic.conditionLabel(weather.condition))")
                            .font(TVStyle.font(38)).foregroundStyle(.white)
                        if let today = weather.today {
                            Text(TVL10n.highLow(HomeLogic.degrees(today.high), HomeLogic.degrees(today.low)))
                                .font(TVStyle.font(27)).foregroundStyle(TVStyle.sub)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
                HStack(spacing: 18) {
                    ForEach(Array(weather.hoursAhead(now: now).prefix(5).enumerated()), id: \.offset) { _, hour in
                        VStack(spacing: 6) {
                            Text(hour.time.map { TVFormat.hour($0).lowercased() } ?? "")
                                .font(TVStyle.font(25)).foregroundStyle(TVStyle.sub)
                                .lineLimit(1).fixedSize()
                            Image(systemName: HomeLogic.conditionSymbol(hour.condition, night: isNight(hour.time)))
                                .symbolRenderingMode(.multicolor).font(.system(size: 30))
                                .frame(height: 36)
                            Text(HomeLogic.degrees(hour.high)).font(TVStyle.font(27)).foregroundStyle(.white)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .padding(.top, 10)
            } else {
                Text("—").font(TVStyle.body).foregroundStyle(.white)
            }
        }
    }

    private func isNight(_ time: Date?) -> Bool {
        guard let time else { return false }
        let hour = Calendar.current.component(.hour, from: time)
        return hour < 7 || hour >= 19
    }

    private func todayCard(_ now: Date) -> some View {
        let lines = BriefLogic.lines(house.bundle.brief, now: now)
        let events = BriefLogic.today(own: house.events, brief: house.bundle.brief,
                                      hide: house.config.calendarHide, now: now)
        let trip = house.bundle.trip.isEmpty ? (house.bundle.brief?.trip ?? "") : house.bundle.trip
        return TVCard(title: TVL10n.today) {
            if !trip.isEmpty {
                Label(trip, systemImage: "airplane").font(TVStyle.font(29)).foregroundStyle(.white)
            }
            ForEach(lines) { line in
                Text(line.text)
                    .font(TVStyle.font(line.leave ? 29 : 27))
                    .foregroundStyle(line.leave ? Theme.accent : TVStyle.sub)
                    .lineLimit(2)
            }
            if events.isEmpty && lines.filter(\.leave).isEmpty {
                Text(TVL10n.briefNothingOn).font(TVStyle.font(29)).foregroundStyle(TVStyle.sub)
            }
            ForEach(events.prefix(4)) { event in
                HStack(spacing: 14) {
                    Circle().fill(Color.white).frame(width: 10, height: 10)
                    Text("\(event.allDay ? TVL10n.allDay : TVFormat.time(event.start))  ·  \(HomeLogic.title(event))")
                        .font(TVStyle.font(29)).foregroundStyle(.white).lineLimit(1)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    private var beforeYouGoCard: some View {
        let house = self.house
        let entities = house.config.entities
        var lines: [InfoLine] = []
        if !entities.frontLock.isEmpty, let lock = house.states[entities.frontLock] {
            let door = entities.names[entities.frontLock] ?? TVL10n.frontDoor
            lines.append(lock.state == "locked"
                ? InfoLine(text: TVL10n.doorLocked(door))
                : InfoLine(text: TVL10n.doorUnlocked(door), alert: lock.state == "unlocked"))
        }
        if !entities.garageDoor.isEmpty, house.states[entities.garageDoor]?.state == "open" {
            lines.append(InfoLine(text: TVL10n.doorOpen(entities.names[entities.garageDoor] ?? TVL10n.garage), alert: true))
        }
        for sensor in entities.doorSensors where house.states[sensor]?.state == "on" {
            lines.append(InfoLine(text: TVL10n.doorOpen(entities.label(sensor, house.states)), alert: true))
        }
        let on = house.lights.filter { house.states[$0]?.state == "on" }.count
        if on > 0 { lines.append(InfoLine(text: TVL10n.briefLightsOn(on))) }
        return TVCard(title: TVL10n.beforeYouGo) {
            if lines.isEmpty {
                Text(TVL10n.briefAllSet).font(TVStyle.font(29)).foregroundStyle(TVStyle.sub)
            }
            ForEach(lines) { line in
                Text(line.text).font(TVStyle.font(29))
                    .foregroundStyle(line.alert ? Theme.accent : .white)
            }
        }
    }
}
