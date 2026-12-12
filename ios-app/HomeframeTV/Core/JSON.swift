import Foundation

/// A value from the server's JSON, read without ever failing: a field that is
/// missing or of another type is its empty value, as the Android TV app's
/// decoder treats it (Model.kt: every field has a default). A server newer or
/// older than this app never stops the screen from drawing.
struct J {
    let raw: Any?

    init(_ raw: Any?) { self.raw = raw is NSNull ? nil : raw }

    init(text: String) {
        self.init(try? JSONSerialization.jsonObject(with: Data(text.utf8), options: [.fragmentsAllowed]))
    }

    init(data: Data) {
        self.init(try? JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed]))
    }

    subscript(key: String) -> J { J((raw as? [String: Any])?[key]) }

    var exists: Bool { raw != nil }
    var string: String? { raw as? String }
    var str: String { string ?? "" }
    /// A number, never a Bool (JSON's `true` bridges to NSNumber too).
    var number: Double? {
        guard let value = raw as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() else {
            return (raw as? String).flatMap(Double.init)
        }
        return value.doubleValue
    }
    var int: Int? { number.flatMap { $0.isFinite ? Int($0) : nil } }
    var bool: Bool? {
        guard let value = raw as? NSNumber, CFGetTypeID(value) == CFBooleanGetTypeID() else { return nil }
        return value.boolValue
    }
    var array: [J] { (raw as? [Any])?.map(J.init) ?? [] }
    var strings: [String] { (raw as? [Any])?.compactMap { $0 as? String } ?? [] }
    var object: [String: J] { (raw as? [String: Any])?.mapValues(J.init) ?? [:] }
    var dictionary: [String: Any] { raw as? [String: Any] ?? [:] }
    var stringMap: [String: String] {
        (raw as? [String: Any])?.compactMapValues { $0 as? String } ?? [:]
    }
}

enum JSONText {
    /// A message for the socket: compact, keys sorted so the tests can read it.
    static func encode(_ object: [String: Any]) -> String {
        guard JSONSerialization.isValidJSONObject(object),
              let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return "{}" }
        return text
    }
}
