import Foundation

/// The audio waiting to be played, on the server's timeline, and where the
/// output is in it: the player's half of Sendspin's "Playback
/// synchronization", without the audio hardware (tv-app/tablet
/// speaker/PcmTimeline.kt, line for line).
///
/// Positions are frames since `base` (the stream's first chunk), so timestamps
/// of any size stay exact. The output asks for blocks with the frame the
/// server's clock says it should be playing (`render`'s `want`); this keeps
/// its own cursor and corrects it the way the spec suggests: a frame or two
/// dropped or repeated per block while the error is small (inaudible), a jump
/// when it is large or playback starts.
///
/// Thread-safe: the socket's queue adds and clears, the audio thread renders.
final class PcmTimeline {
    private struct Chunk {
        let start: Int64
        let samples: [Int16]
        let frames: Int
        var end: Int64 { start + Int64(frames) }
    }

    let format: PcmFormat
    /// Within this many frames, nothing is corrected (the output clock's jitter).
    private let deadbandFrames: Double
    /// Beyond this, the cursor jumps instead of easing back.
    private let snapFrames: Double
    /// Told of each jump and underrun, for the logs.
    private let event: (String) -> Void

    private let ch: Int
    private let rate: Int
    private var chunks: [Chunk] = []
    private var base: Int64?
    /// The next frame to play; nil until playback (re)starts.
    private var cursor: Int64?
    private let lock = NSLock()

    private(set) var corrections: Int64 = 0
    private(set) var snaps: Int64 = 0
    private(set) var underruns: Int64 = 0
    /// Frames taken in, and the output's error against the clock at the last block (frames; + is early).
    private(set) var received: Int64 = 0
    private(set) var lastError: Double = 0

    init(format: PcmFormat = PcmFormat(), deadbandFrames: Double? = nil, snapFrames: Double? = nil,
         event: @escaping (String) -> Void = { _ in }) {
        self.format = format
        self.deadbandFrames = deadbandFrames ?? Double(format.sampleRate) * 0.0004
        self.snapFrames = snapFrames ?? Double(format.sampleRate) * 0.03
        self.event = event
        ch = format.channels
        rate = format.sampleRate
    }

    func bufferedFrames() -> Int64 {
        lock.lock(); defer { lock.unlock() }
        return chunks.reduce(0) { $0 + Int64($1.frames) }
    }

    private func frameOf(_ serverUs: Int64, base: Int64) -> Int64 {
        Int64((Double(serverUs - base) * Double(rate) / 1_000_000.0).rounded())
    }

    /// Frames since `base` for a server time, as a fraction.
    func position(_ serverUs: Int64) -> Double? {
        lock.lock(); defer { lock.unlock() }
        return base.map { Double(serverUs - $0) * Double(rate) / 1_000_000.0 }
    }

    /// One chunk of little-endian PCM16; `serverUs` is when its first frame plays.
    func add(_ serverUs: Int64, _ data: Data) {
        let frames = data.count / format.bytesPerFrame
        guard frames > 0 else { return }
        var samples = [Int16](repeating: 0, count: frames * ch)
        data.withUnsafeBytes { raw in
            for s in 0..<samples.count {
                let lo = UInt16(raw[2 * s])
                let hi = UInt16(raw[2 * s + 1])
                samples[s] = Int16(bitPattern: lo | (hi << 8))
            }
        }
        lock.lock(); defer { lock.unlock() }
        if base == nil { base = serverUs }
        var start = frameOf(serverUs, base: base!)
        let last = chunks.last
        // Timestamps in microseconds round: a chunk a frame off the last one's end follows it.
        if let last, abs(start - last.end) <= 1 { start = last.end }
        var chunk = Chunk(start: start, samples: samples, frames: frames)
        // Overlapping what is queued (a resend after a clear from a timestamp): keep the new tail only.
        if let last, chunk.start < last.end {
            let skip = Int(last.end - chunk.start)
            if skip >= chunk.frames { return }
            chunk = Chunk(start: last.end, samples: Array(samples[(skip * ch)...]), frames: frames - skip)
        }
        chunks.append(chunk)
        received += Int64(chunk.frames)
    }

    /// `stream/clear`: everything, or only what plays at or after `fromServerUs`.
    func clear(_ fromServerUs: Int64?) {
        lock.lock(); defer { lock.unlock() }
        guard let fromServerUs, let base else {
            chunks.removeAll()
            cursor = nil
            self.base = nil
            return
        }
        let from = frameOf(fromServerUs, base: base)
        while let last = chunks.last, last.start >= from { chunks.removeLast() }
        guard let last = chunks.last else { return }
        if last.end > from {
            chunks.removeLast()
            let keep = Int(from - last.start)
            chunks.append(Chunk(start: last.start, samples: Array(last.samples[0..<(keep * ch)]), frames: keep))
        }
    }

    /// Fills `out` with `frames` frames for an output whose first frame plays
    /// when the server's timeline is at `want` (frames since the stream's
    /// start; nil: the clock is not known yet, so silence). Returns whether any
    /// audio was in it.
    @discardableResult
    func render(_ out: UnsafeMutablePointer<Int16>, frames: Int, want: Double?) -> Bool {
        lock.lock(); defer { lock.unlock() }
        out.initialize(repeating: 0, count: frames * ch)
        guard let want, base != nil else { return false }
        var known = cursor
        if let k = known, abs(Double(k) - want) > snapFrames {
            event(String(format: "jump: cursor %lld want %.1f", k, want))
            known = nil
            cursor = nil
            snaps += 1
        }
        var at = 0
        var dup = 0
        var c: Int64
        if let k = known {
            c = k
            let err = Double(c) - want // positive: the output is ahead of the server's clock
            lastError = err
            // One frame a block, two while the error is over 2 ms: at most 0.42% speed at 10 ms
            // blocks, under the spec's 0.5%, and back within a millisecond in seconds.
            let step = abs(err) > Double(format.sampleRate) * 0.002 && frames >= 400 ? 2 : 1
            if err > deadbandFrames {
                dup = step; corrections += 1
            } else if err < -deadbandFrames {
                c += Int64(step); corrections += 1
            }
        } else {
            guard let first = chunks.first else { return false }
            let target = Int64(want.rounded())
            if first.start >= target + Int64(frames) { return false } // not yet
            if first.start > target {
                at = Int(first.start - target) // silence until it starts
                c = first.start
            } else {
                c = target // late audio before it is dropped
            }
        }
        dropBefore(c)
        var any = false
        for _ in 0..<dup {
            // The frame at the cursor plays again: the output waits a frame.
            any = copyFrame(c, out, at) || any
            at += 1
        }
        var idx = 0
        while at < frames {
            while idx < chunks.count && chunks[idx].end <= c { idx += 1 }
            if idx >= chunks.count {
                // Nothing left: an underrun. Playback starts again, in sync, from the next data.
                event(String(format: "underrun: cursor %lld want %.1f", c, want))
                underruns += 1
                cursor = nil
                return any
            }
            let chunk = chunks[idx]
            if chunk.start > c { // a gap in the stream: silence
                let n = Int(min(Int64(frames - at), chunk.start - c))
                at += n
                c += Int64(n)
                continue
            }
            let n = Int(min(Int64(frames - at), chunk.end - c))
            let from = Int(c - chunk.start) * ch
            chunk.samples.withUnsafeBufferPointer { src in
                (out + at * ch).update(from: src.baseAddress! + from, count: n * ch)
            }
            any = true
            at += n
            c += Int64(n)
        }
        cursor = c
        dropBefore(c)
        return any
    }

    private func copyFrame(_ frame: Int64, _ out: UnsafeMutablePointer<Int16>, _ at: Int) -> Bool {
        guard let chunk = chunks.first(where: { frame >= $0.start && frame < $0.end }) else { return false }
        let from = Int(frame - chunk.start) * ch
        for k in 0..<ch { out[at * ch + k] = chunk.samples[from + k] }
        return true
    }

    private func dropBefore(_ frame: Int64) {
        var n = 0
        while n < chunks.count && chunks[n].end <= frame { n += 1 }
        if n > 0 { chunks.removeFirst(n) }
    }
}
