import Foundation

// The ESPHome native API on the wire, as much of it as a voice satellite
// speaks (tv-app/esphomeproto/src/main/proto/api.proto; the Android app's
// satellite uses the generated classes). Written by hand: the app has no
// package dependencies, and these are two dozen small messages.
//
// Plaintext framing only, as on the Android app: a zero byte, the payload's
// length and the message type as varints, then the protobuf payload. A client
// that opens with the encrypted framing (a first byte of 1) wants a key this
// device does not have, and is dropped.

/// Protobuf's wire format, written.
struct ProtoWriter {
    private(set) var bytes: [UInt8] = []

    static func varint(_ value: UInt64) -> [UInt8] {
        var out: [UInt8] = []
        var rest = value
        repeat {
            let low = UInt8(rest & 0x7F)
            rest >>= 7
            out.append(rest == 0 ? low : low | 0x80)
        } while rest != 0
        return out
    }

    private mutating func key(_ field: Int, _ wire: UInt64) {
        bytes += Self.varint(UInt64(field) << 3 | wire)
    }

    /// Proto3: a field at its default is left out.
    mutating func uint(_ field: Int, _ value: UInt64) {
        guard value != 0 else { return }
        key(field, 0)
        bytes += Self.varint(value)
    }

    mutating func bool(_ field: Int, _ value: Bool) { uint(field, value ? 1 : 0) }

    mutating func string(_ field: Int, _ value: String) {
        guard !value.isEmpty else { return }
        data(field, Data(value.utf8))
    }

    mutating func data(_ field: Int, _ value: Data, always: Bool = false) {
        guard !value.isEmpty || always else { return }
        key(field, 2)
        bytes += Self.varint(UInt64(value.count))
        bytes += value
    }

    mutating func float(_ field: Int, _ value: Float) {
        guard value != 0 else { return }
        key(field, 5)
        let bits = value.bitPattern
        bytes += [UInt8(bits & 0xFF), UInt8(bits >> 8 & 0xFF), UInt8(bits >> 16 & 0xFF), UInt8(bits >> 24)]
    }

    /// A `fixed32` (an entity's key): four bytes, little end first.
    mutating func fixed32(_ field: Int, _ value: UInt32) {
        guard value != 0 else { return }
        key(field, 5)
        bytes += [UInt8(value & 0xFF), UInt8(value >> 8 & 0xFF), UInt8(value >> 16 & 0xFF), UInt8(value >> 24)]
    }

    mutating func message(_ field: Int, _ inner: ProtoWriter) {
        data(field, Data(inner.bytes), always: true)
    }
}

/// Protobuf's wire format, read: every field of a message, in order. A field
/// this app does not know is skipped, as protobuf means it to be.
struct ProtoReader {
    enum Value: Equatable {
        case varint(UInt64)
        case fixed32(UInt32)
        case fixed64(UInt64)
        case bytes(Data)

        var uint: UInt64 {
            switch self {
            case .varint(let v): return v
            // An entity's key is a fixed32; read as a number like any other.
            case .fixed32(let v): return UInt64(v)
            default: return 0
            }
        }
        var float: Float {
            if case .fixed32(let v) = self { return Float(bitPattern: v) }
            return 0
        }
        var bool: Bool { uint != 0 }
        var data: Data {
            if case .bytes(let d) = self { return d }
            return Data()
        }
        var string: String { String(decoding: data, as: UTF8.self) }
    }

    /// Nil for bytes that are not a protobuf message.
    static func fields(_ payload: Data) -> [(Int, Value)]? {
        let bytes = [UInt8](payload)
        var at = 0
        var out: [(Int, Value)] = []
        while at < bytes.count {
            guard let key = varint(bytes, &at) else { return nil }
            let field = Int(key >> 3)
            guard field > 0 else { return nil }
            switch key & 7 {
            case 0:
                guard let value = varint(bytes, &at) else { return nil }
                out.append((field, .varint(value)))
            case 1:
                guard at + 8 <= bytes.count else { return nil }
                var value: UInt64 = 0
                for i in 0..<8 { value |= UInt64(bytes[at + i]) << (8 * UInt64(i)) }
                at += 8
                out.append((field, .fixed64(value)))
            case 2:
                guard let length = varint(bytes, &at), length <= UInt64(bytes.count - at) else { return nil }
                out.append((field, .bytes(Data(bytes[at..<at + Int(length)]))))
                at += Int(length)
            case 5:
                guard at + 4 <= bytes.count else { return nil }
                var value: UInt32 = 0
                for i in 0..<4 { value |= UInt32(bytes[at + i]) << (8 * UInt32(i)) }
                at += 4
                out.append((field, .fixed32(value)))
            default:
                return nil
            }
        }
        return out
    }

    /// A varint at `at`, which moves past it; nil when it runs off the end or past 64 bits.
    static func varint(_ bytes: [UInt8], _ at: inout Int) -> UInt64? {
        var value: UInt64 = 0
        var shift: UInt64 = 0
        while at < bytes.count {
            let byte = bytes[at]
            at += 1
            value |= UInt64(byte & 0x7F) << shift
            if byte & 0x80 == 0 { return value }
            shift += 7
            if shift > 63 { return nil }
        }
        return nil
    }
}

/// What `DeviceInfoResponse` says of this device.
struct EspDeviceInfo: Equatable {
    var name = ""
    var macAddress = ""
    var esphomeVersion = ""
    var model = ""
    var projectName = ""
    var projectVersion = ""
    var manufacturer = ""
    var friendlyName = ""
    var voiceAssistantFlags: UInt32 = 0
}

/// A wake word the device can listen for (`VoiceAssistantWakeWord`).
struct EspWakeWord: Equatable {
    var id: String
    var phrase: String
    var languages: [String] = []
}

/// `VoiceAssistantEvent`, the ones a run is made of.
enum EspVoiceEvent {
    static let error = 0
    static let runStart = 1
    static let runEnd = 2
    static let sttStart = 3
    static let sttEnd = 4
    static let intentStart = 5
    static let intentEnd = 6
    static let ttsStart = 7
    static let ttsEnd = 8
    static let sttVadStart = 11
    static let sttVadEnd = 12
    static let intentProgress = 100
}

/// `VoiceAssistantTimerEvent`.
enum EspTimerEvent {
    static let started = 0
    static let updated = 1
    static let cancelled = 2
    static let finished = 3
}

/// `VoiceAssistantFeature`: what the device tells Home Assistant it can do.
enum EspVoiceFeature {
    static let voiceAssistant: UInt32 = 1 << 0
    static let apiAudio: UInt32 = 1 << 2
    static let timers: UInt32 = 1 << 3
    static let announce: UInt32 = 1 << 4
    static let startConversation: UInt32 = 1 << 5
}

/// `MediaPlayerState`: what the media player tells Home Assistant it is doing.
enum EspMediaState {
    static let idle: UInt32 = 1
    static let playing: UInt32 = 2
    static let paused: UInt32 = 3
    static let announcing: UInt32 = 4
}

/// `MediaPlayerCommand`, the ones a media player of this kind answers.
enum EspMediaCommand {
    static let play: UInt32 = 0
    static let pause: UInt32 = 1
    static let stop: UInt32 = 2
    static let mute: UInt32 = 3
    static let unmute: UInt32 = 4
    static let toggle: UInt32 = 5
    static let volumeUp: UInt32 = 6
    static let volumeDown: UInt32 = 7
}

/// `MediaPlayerCommandRequest`: a command, a volume, or an address to play
/// (an announcement when `announcement`). Each is there only when its
/// `has_` field says so.
struct EspMediaCommandRequest: Equatable {
    var key: UInt32 = 0
    var command: UInt32?
    var volume: Float?
    var url: String?
    var announcement = false
}

/// The messages a voice satellite and Home Assistant exchange, both ways
/// (the tests play Home Assistant). Anything else is `other`, and ignored.
enum EspMessage: Equatable {
    case helloRequest(client: String, major: UInt32, minor: UInt32)
    case helloResponse(major: UInt32, minor: UInt32, server: String, name: String)
    /// Deprecated in the protocol, still sent by older clients: there is no password.
    case authRequest
    case authResponse(invalid: Bool)
    case disconnectRequest
    case disconnectResponse
    case pingRequest
    case pingResponse
    case deviceInfoRequest
    case deviceInfoResponse(EspDeviceInfo)
    case listEntitiesRequest
    case listEntitiesDone
    case subscribeStates
    case subscribeVoiceAssistant(subscribe: Bool)
    /// A run asked for (`start`) or given up; `phrase` is the wake word heard, "" for a tap.
    case voiceRequest(start: Bool, phrase: String)
    case voiceResponse(port: UInt32, error: Bool)
    case voiceEvent(type: Int, data: [String: String])
    case voiceAudio(Data, end: Bool)
    case timerEvent(type: Int, id: String, name: String, total: UInt32, left: UInt32, active: Bool)
    case announceRequest(media: String, text: String, preannounce: String, startConversation: Bool)
    case announceFinished(success: Bool)
    case configurationRequest
    case configurationResponse(available: [EspWakeWord], active: [String], max: UInt32)
    case setConfiguration(active: [String])
    /// The media player entity (`ListEntitiesMediaPlayerResponse`).
    case listEntitiesMediaPlayer(key: UInt32, objectId: String, name: String, supportsPause: Bool)
    /// `MediaPlayerStateResponse`: volume 0...1.
    case mediaPlayerState(key: UInt32, state: UInt32, volume: Float, muted: Bool)
    case mediaPlayerCommand(EspMediaCommandRequest)
    /// A switch entity (`ListEntitiesSwitchResponse`); `category` 1 is "config".
    case listEntitiesSwitch(key: UInt32, objectId: String, name: String, icon: String, category: UInt32)
    /// `SwitchStateResponse`.
    case switchState(key: UInt32, state: Bool)
    /// `SwitchCommandRequest`: Home Assistant switches it.
    case switchCommand(key: UInt32, state: Bool)
    case other(type: Int)

    /// The protocol's message id (`option (id)` in api.proto).
    var type: Int {
        switch self {
        case .helloRequest: return 1
        case .helloResponse: return 2
        case .authRequest: return 3
        case .authResponse: return 4
        case .disconnectRequest: return 5
        case .disconnectResponse: return 6
        case .pingRequest: return 7
        case .pingResponse: return 8
        case .deviceInfoRequest: return 9
        case .deviceInfoResponse: return 10
        case .listEntitiesRequest: return 11
        case .listEntitiesDone: return 19
        case .subscribeStates: return 20
        case .subscribeVoiceAssistant: return 89
        case .voiceRequest: return 90
        case .voiceResponse: return 91
        case .voiceEvent: return 92
        case .voiceAudio: return 106
        case .timerEvent: return 115
        case .announceRequest: return 119
        case .announceFinished: return 120
        case .configurationRequest: return 121
        case .configurationResponse: return 122
        case .setConfiguration: return 123
        case .listEntitiesMediaPlayer: return 63
        case .mediaPlayerState: return 64
        case .mediaPlayerCommand: return 65
        case .listEntitiesSwitch: return 17
        case .switchState: return 26
        case .switchCommand: return 33
        case .other(let type): return type
        }
    }

    var payload: Data {
        var w = ProtoWriter()
        switch self {
        case .helloRequest(let client, let major, let minor):
            w.string(1, client)
            w.uint(2, UInt64(major))
            w.uint(3, UInt64(minor))
        case .helloResponse(let major, let minor, let server, let name):
            w.uint(1, UInt64(major))
            w.uint(2, UInt64(minor))
            w.string(3, server)
            w.string(4, name)
        case .authResponse(let invalid):
            w.bool(1, invalid)
        case .deviceInfoResponse(let info):
            w.string(2, info.name)
            w.string(3, info.macAddress)
            w.string(4, info.esphomeVersion)
            w.string(6, info.model)
            w.string(8, info.projectName)
            w.string(9, info.projectVersion)
            w.string(12, info.manufacturer)
            w.string(13, info.friendlyName)
            w.uint(17, UInt64(info.voiceAssistantFlags))
        case .subscribeVoiceAssistant(let subscribe):
            w.bool(1, subscribe)
        case .voiceRequest(let start, let phrase):
            w.bool(1, start)
            if start {
                // What a Voice PE asks for: no noise suppression, no auto gain,
                // unity volume. Home Assistant multiplies what it hears by
                // `volume_multiplier`, and an unset one reads as zero: silence
                // (the Android app's VoicePipeline.AUDIO_SETTINGS).
                var settings = ProtoWriter()
                settings.float(3, 1)
                w.message(4, settings)
            }
            w.string(5, phrase)
        case .voiceResponse(let port, let error):
            w.uint(1, UInt64(port))
            w.bool(2, error)
        case .voiceEvent(let type, let data):
            w.uint(1, UInt64(type))
            for name in data.keys.sorted() {
                var pair = ProtoWriter()
                pair.string(1, name)
                pair.string(2, data[name] ?? "")
                w.message(2, pair)
            }
        case .voiceAudio(let data, let end):
            w.data(1, data)
            w.bool(2, end)
        case .timerEvent(let type, let id, let name, let total, let left, let active):
            w.uint(1, UInt64(type))
            w.string(2, id)
            w.string(3, name)
            w.uint(4, UInt64(total))
            w.uint(5, UInt64(left))
            w.bool(6, active)
        case .announceRequest(let media, let text, let preannounce, let startConversation):
            w.string(1, media)
            w.string(2, text)
            w.string(3, preannounce)
            w.bool(4, startConversation)
        case .announceFinished(let success):
            w.bool(1, success)
        case .configurationResponse(let available, let active, let max):
            for word in available {
                var inner = ProtoWriter()
                inner.string(1, word.id)
                inner.string(2, word.phrase)
                for language in word.languages { inner.data(3, Data(language.utf8), always: true) }
                w.message(1, inner)
            }
            for id in active { w.data(2, Data(id.utf8), always: true) }
            w.uint(3, UInt64(max))
        case .setConfiguration(let active):
            for id in active { w.data(1, Data(id.utf8), always: true) }
        case .listEntitiesMediaPlayer(let key, let objectId, let name, let supportsPause):
            w.string(1, objectId)
            w.fixed32(2, key)
            w.string(3, name)
            w.bool(8, supportsPause)
        case .mediaPlayerState(let key, let state, let volume, let muted):
            w.fixed32(1, key)
            w.uint(2, UInt64(state))
            w.float(3, volume)
            w.bool(4, muted)
        case .mediaPlayerCommand(let request):
            w.fixed32(1, request.key)
            if let command = request.command {
                w.bool(2, true)
                w.uint(3, UInt64(command))
            }
            if let volume = request.volume {
                w.bool(4, true)
                w.float(5, volume)
            }
            if let url = request.url {
                w.bool(6, true)
                w.string(7, url)
            }
            if request.announcement {
                w.bool(8, true)
                w.bool(9, true)
            }
        case .listEntitiesSwitch(let key, let objectId, let name, let icon, let category):
            w.string(1, objectId)
            w.fixed32(2, key)
            w.string(3, name)
            w.string(5, icon)
            w.uint(8, UInt64(category))
        case .switchState(let key, let state), .switchCommand(let key, let state):
            w.fixed32(1, key)
            w.bool(2, state)
        case .authRequest, .disconnectRequest, .disconnectResponse, .pingRequest, .pingResponse,
             .deviceInfoRequest, .listEntitiesRequest, .listEntitiesDone, .subscribeStates,
             .configurationRequest, .other:
            break
        }
        return Data(w.bytes)
    }

    /// A message off the wire; nil when its payload is not protobuf.
    static func decode(type: Int, payload: Data) -> EspMessage? {
        guard let fields = ProtoReader.fields(payload) else { return nil }
        func first(_ number: Int) -> ProtoReader.Value? { fields.first { $0.0 == number }?.1 }
        func string(_ number: Int) -> String { first(number)?.string ?? "" }
        func uint(_ number: Int) -> UInt32 { UInt32(truncatingIfNeeded: first(number)?.uint ?? 0) }
        func bool(_ number: Int) -> Bool { first(number)?.bool ?? false }
        func strings(_ number: Int) -> [String] { fields.filter { $0.0 == number }.map { $0.1.string } }
        switch type {
        case 1: return .helloRequest(client: string(1), major: uint(2), minor: uint(3))
        case 2: return .helloResponse(major: uint(1), minor: uint(2), server: string(3), name: string(4))
        case 3: return .authRequest
        case 4: return .authResponse(invalid: bool(1))
        case 5: return .disconnectRequest
        case 6: return .disconnectResponse
        case 7: return .pingRequest
        case 8: return .pingResponse
        case 9: return .deviceInfoRequest
        case 10:
            return .deviceInfoResponse(EspDeviceInfo(
                name: string(2), macAddress: string(3), esphomeVersion: string(4), model: string(6),
                projectName: string(8), projectVersion: string(9), manufacturer: string(12),
                friendlyName: string(13), voiceAssistantFlags: uint(17)))
        case 11: return .listEntitiesRequest
        case 19: return .listEntitiesDone
        case 20: return .subscribeStates
        case 89: return .subscribeVoiceAssistant(subscribe: bool(1))
        case 90: return .voiceRequest(start: bool(1), phrase: string(5))
        case 91: return .voiceResponse(port: uint(1), error: bool(2))
        case 92:
            var data: [String: String] = [:]
            for (number, value) in fields where number == 2 {
                guard let pair = ProtoReader.fields(value.data) else { continue }
                let name = pair.first { $0.0 == 1 }?.1.string ?? ""
                data[name] = pair.first { $0.0 == 2 }?.1.string ?? ""
            }
            return .voiceEvent(type: Int(uint(1)), data: data)
        case 106: return .voiceAudio(first(1)?.data ?? Data(), end: bool(2))
        case 115:
            return .timerEvent(type: Int(uint(1)), id: string(2), name: string(3), total: uint(4),
                               left: uint(5), active: bool(6))
        case 119:
            return .announceRequest(media: string(1), text: string(2), preannounce: string(3),
                                    startConversation: bool(4))
        case 120: return .announceFinished(success: bool(1))
        case 121: return .configurationRequest
        case 122:
            let available: [EspWakeWord] = fields.filter { $0.0 == 1 }.compactMap { _, value in
                guard let inner = ProtoReader.fields(value.data) else { return nil }
                return EspWakeWord(
                    id: inner.first { $0.0 == 1 }?.1.string ?? "",
                    phrase: inner.first { $0.0 == 2 }?.1.string ?? "",
                    languages: inner.filter { $0.0 == 3 }.map { $0.1.string })
            }
            return .configurationResponse(available: available, active: strings(2), max: uint(3))
        case 123: return .setConfiguration(active: strings(1))
        case 63:
            return .listEntitiesMediaPlayer(key: uint(2), objectId: string(1), name: string(3), supportsPause: bool(8))
        case 64:
            return .mediaPlayerState(key: uint(1), state: uint(2), volume: first(3)?.float ?? 0, muted: bool(4))
        case 65:
            return .mediaPlayerCommand(EspMediaCommandRequest(
                key: uint(1),
                command: bool(2) ? uint(3) : nil,
                volume: bool(4) ? (first(5)?.float ?? 0) : nil,
                url: bool(6) ? string(7) : nil,
                announcement: bool(8) && bool(9)))
        case 17:
            return .listEntitiesSwitch(key: uint(2), objectId: string(1), name: string(3), icon: string(5),
                                       category: uint(8))
        case 26: return .switchState(key: uint(1), state: bool(2))
        case 33: return .switchCommand(key: uint(1), state: bool(2))
        default: return .other(type: type)
        }
    }

    /// The message as one plaintext frame.
    var frame: Data {
        let body = payload
        var out: [UInt8] = [0]
        out += ProtoWriter.varint(UInt64(body.count))
        out += ProtoWriter.varint(UInt64(type))
        return Data(out) + body
    }
}

/// The stream of bytes from Home Assistant, cut into messages.
struct EspFramer {
    enum Failure: Error, Equatable {
        /// The client speaks the encrypted framing: it wants a key.
        case encrypted
        /// Not this protocol, or a frame longer than any message is.
        case broken
    }

    /// The longest payload taken: an announcement's URLs are the largest
    /// thing Home Assistant sends a satellite, and they are far below this.
    static let maxPayload = 256 * 1024
    private var buffer: [UInt8] = []

    /// The messages `more` completes. Throws once on bytes that cannot be the protocol.
    mutating func push(_ more: Data) throws -> [EspMessage] {
        buffer += more
        var out: [EspMessage] = []
        while !buffer.isEmpty {
            guard buffer[0] == 0 else { throw buffer[0] == 1 ? Failure.encrypted : Failure.broken }
            var at = 1
            guard let length = ProtoReader.varint(buffer, &at),
                  let type = ProtoReader.varint(buffer, &at) else {
                // Not all of the header yet; a header never takes this many bytes.
                if buffer.count > 12 { throw Failure.broken }
                return out
            }
            guard length <= UInt64(Self.maxPayload), type <= 100_000 else { throw Failure.broken }
            let end = at + Int(length)
            guard buffer.count >= end else { return out }
            let payload = Data(buffer[at..<end])
            buffer.removeFirst(end)
            if let message = EspMessage.decode(type: Int(type), payload: payload) { out.append(message) }
        }
        return out
    }
}
