import AVFoundation
import Foundation

/// The alarm's own sound as its notification's sound.
///
/// iOS plays a notification's sound from a file in the app's bundle or its
/// `Library/Sounds`, of 30 seconds at most, as linear PCM, IMA4, µ-law or
/// a-law: not the AAC the app's own copies are, and not an uploaded MP3. So
/// each sound a ring ahead uses is written once as a PCM WAV of 29 seconds:
/// from the app's copy of the server's file when iOS can read it, else from
/// the copy that comes with the app. A shorter sound repeats to fill the time,
/// a longer one is cut, and the end fades. iOS plays it once, at the device's
/// notification volume: there is no rise.
struct AlarmNoticeSounds: @unchecked Sendable {
    static let seconds = 29.0
    /// The end's fade, so a cut sound does not click.
    static let fadeSeconds = 0.4
    static let prefix = "hf-alarm-"

    /// Where iOS looks for a notification's sound.
    let folder: URL
    /// The files to make it from, the first readable one wins.
    let sources: @Sendable (String) -> [URL]

    static var libraryFolder: URL {
        FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Sounds", isDirectory: true)
    }

    /// The app's: the server's file, then the bundled copy.
    static func forApp(sounds: AlarmSounds?) -> AlarmNoticeSounds {
        AlarmNoticeSounds(folder: libraryFolder) { sound in
            [sounds?.file(sound), BundledAlarmSounds.url(sound)].compactMap { $0 }
        }
    }

    /// The file's name for a sound, or nil for a name that is no sound's.
    static func fileName(_ sound: String) -> String? {
        AlarmRing.isSoundId(sound) ? "\(prefix)\(sound).wav" : nil
    }

    /// How many frames the notification's file holds.
    static func frames(rate: Double) -> Int64 { Int64((seconds * rate).rounded(.down)) }

    /// How loud frame `at` of `total` is: 1, falling to 0 over the last `fadeSeconds`.
    static func gain(at: Int64, total: Int64, rate: Double) -> Float {
        let fade = Int64(fadeSeconds * rate)
        let left = total - at
        guard fade > 0, left < fade else { return 1 }
        return Float(max(left, 0)) / Float(fade)
    }

    /// The notification sound's file name for `sound`, made now when it is
    /// not there yet; nil when nothing readable has that sound.
    func name(for sound: String) -> String? {
        guard let name = Self.fileName(sound) else { return nil }
        let target = folder.appendingPathComponent(name)
        if FileManager.default.fileExists(atPath: target.path) { return name }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for source in sources(sound) where Self.write(from: source, to: target) { return name }
        return nil
    }

    /// Drop the files no ring ahead uses.
    func prune(keeping sounds: Set<String>) {
        let keep = Set(sounds.compactMap(Self.fileName))
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
        where name.hasPrefix(Self.prefix) && !keep.contains(name) {
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(name))
        }
    }

    /// `source` as 16-bit PCM in a WAV at `target`, `seconds` long. False when
    /// iOS cannot read the source (Ogg, or not a sound at all).
    static func write(from source: URL, to target: URL) -> Bool {
        guard let input = try? AVAudioFile(forReading: source), input.length > 0 else { return false }
        let format = input.processingFormat
        let rate = format.sampleRate
        guard rate > 0, format.channelCount > 0,
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 16_384) else { return false }
        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: rate,
            AVNumberOfChannelsKey: Int(format.channelCount), AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false,
        ]
        // Written beside the target and moved, so iOS never plays half a file.
        let scratch = target.deletingLastPathComponent()
            .appendingPathComponent("making-" + target.lastPathComponent)
        try? FileManager.default.removeItem(at: scratch)
        defer { try? FileManager.default.removeItem(at: scratch) }
        let total = frames(rate: rate)
        do {
            // Its own scope: the file is complete when the writer is let go.
            try autoreleasepool {
                let output = try AVAudioFile(forWriting: scratch, settings: settings,
                                             commonFormat: format.commonFormat,
                                             interleaved: format.isInterleaved)
                var written: Int64 = 0
                while written < total {
                    if input.framePosition >= input.length { input.framePosition = 0 }
                    try input.read(into: buffer)
                    guard buffer.frameLength > 0 else { break }
                    let take = min(Int64(buffer.frameLength), total - written)
                    buffer.frameLength = AVAudioFrameCount(take)
                    fade(buffer, from: written, total: total, rate: rate)
                    try output.write(from: buffer)
                    written += take
                }
                guard written == total else { throw CocoaError(.fileWriteUnknown) }
            }
            try? FileManager.default.removeItem(at: target)
            try FileManager.default.moveItem(at: scratch, to: target)
            return true
        } catch {
            return false
        }
    }

    private static func fade(_ buffer: AVAudioPCMBuffer, from start: Int64, total: Int64, rate: Double) {
        let count = Int(buffer.frameLength)
        guard start + Int64(count) > total - Int64(fadeSeconds * rate),
              let channels = buffer.floatChannelData else { return }
        // Deinterleaved float, as AVAudioFile reads: one run of samples per channel.
        let runs = buffer.format.isInterleaved ? 1 : Int(buffer.format.channelCount)
        let stride = buffer.format.isInterleaved ? Int(buffer.format.channelCount) : 1
        for run in 0..<runs {
            for i in 0..<count {
                let g = gain(at: start + Int64(i), total: total, rate: rate)
                for s in 0..<stride { channels[run][i * stride + s] *= g }
            }
        }
    }
}
