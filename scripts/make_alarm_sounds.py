#!/usr/bin/env python3
"""
Make the alarm sounds: a small library of wake sounds synthesised here, from
nothing but arithmetic, so the repo carries no recorded or licensed audio.
What this script writes is dedicated to the public domain (CC0 1.0); see
backend/homeframe/alarms/sounds/LICENSE.md.

    python3 scripts/make_alarm_sounds.py [--out DIR] [--only id,id] [--wav]

Every sound is a loop. The player repeats the file and ramps the volume up
itself, so nothing here fades in slowly; what matters is the seam. Each sound
is rendered into a ring buffer one loop long: a note that rings past the end
carries on at the start, so the last sample leads into the first as it would
have in one long take. The timelines also keep the seam itself quiet (a rest,
a decayed tail, a pad at its darkest) so the very first play starts softly
rather than mid-note.

Pure standard library (no numpy), deterministic (each sound has its own fixed
random seed), mono 16-bit at 32 kHz. Notes that repeat (a chime, a piano key)
are rendered once and mixed in as many times as they are struck, which keeps
the whole run to a minute or so of CPU. The WAVs become OGG Vorbis through
ffmpeg when it is on PATH; without it the WAVs are kept instead.
"""

import argparse
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import wave
from array import array

SR = 32000  # sample rate: everything here sits below 8 kHz, so 32 kHz is plenty
TAU = 2 * math.pi
PEAK_DBFS = -3.0  # the loudest sample of every sound
TARGET_RMS_DBFS = -19.0  # loudness every sound is brought to, as near as its peak allows

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, '..', 'backend', 'homeframe', 'alarms', 'sounds')


# --- small building blocks ---------------------------------------------------

def zeros(n):
    return array('d', bytes(8 * n))


def mix(ring, samples, at, gain=1.0):
    """Add `samples` into the loop `ring` starting at second `at`, wrapping past the end."""
    n = len(ring)
    start = int(round(at * SR)) % n
    for i, s in enumerate(samples):
        ring[(start + i) % n] += gain * s


def note_freq(name):
    """'A4' -> 440.0, 'C#5' -> 554.37 (equal temperament)."""
    names = {'C': -9, 'D': -7, 'E': -5, 'F': -4, 'G': -2, 'A': 0, 'B': 2}
    semis = names[name[0]]
    rest = name[1:]
    if rest[0] == '#':
        semis, rest = semis + 1, rest[1:]
    elif rest[0] == 'b':
        semis, rest = semis - 1, rest[1:]
    return 440.0 * 2 ** ((semis + 12 * (int(rest) - 4)) / 12)


def one_pole_lowpass(x, cutoff):
    """A gentle 6 dB/octave low-pass, in place: distance and softness."""
    a = math.exp(-TAU * cutoff / SR)
    y = 0.0
    for i in range(len(x)):
        y = (1 - a) * x[i] + a * y
        x[i] = y
    return x


def loop_cycles(freq, seconds):
    """Nudge a frequency to a whole number of cycles per loop, so a held tone joins at the seam."""
    return max(1, round(freq * seconds)) / seconds


def struck(partials, seconds, attack=0.002):
    """
    One struck note: a sum of decaying sines. `partials` are (freq, amp, decay
    seconds) and each decays exponentially from a short linear attack. Sines
    start at phase zero, so the note begins at silence.
    """
    n = int(seconds * SR)
    out = zeros(n)
    att = max(1, int(attack * SR))
    sin = math.sin
    for freq, amp, decay in partials:
        if freq >= SR * 0.45:
            continue  # above what the file can hold
        step = TAU * freq / SR
        fall = math.exp(-1.0 / (decay * SR))
        a = amp
        # Stop once the partial is 70 dB down: nothing more to hear.
        stop = min(n, int(decay * SR * 8.1))
        for i in range(stop):
            env = a if i >= att else a * i / att
            out[i] += env * sin(step * i)
            a *= fall
    # A short fade over the last 20 ms, so a render cut short ends at zero.
    tail = int(0.02 * SR)
    for i in range(tail):
        out[n - 1 - i] *= i / tail
    return out


# --- birdsong ----------------------------------------------------------------

def bird_syllable(seconds, path, amp=1.0, vib_rate=0.0, vib_depth=0.0, overtone=0.08, shape=0.7):
    """
    One sung syllable. `path(t)` gives the pitch at t in 0..1 (the sweep);
    vibrato wobbles it, a faint second harmonic gives the reedy edge of a real
    syrinx, and the envelope swells quickly and tails off.
    """
    n = max(8, int(seconds * SR))
    out = zeros(n)
    phase = 0.0
    sin = math.sin
    for i in range(n):
        t = i / n
        f = path(t)
        if vib_depth:
            f += vib_depth * sin(TAU * vib_rate * i / SR)
        phase += TAU * f / SR
        env = sin(math.pi * t ** shape) ** 2
        out[i] = amp * env * (sin(phase) + overtone * sin(2 * phase))
    return out


def sweep(f0, f1, curve='line'):
    """Pitch paths: a straight slide, an arch (up and back), or a dip (down and back)."""
    if curve == 'arch':
        return lambda t: f0 + (f1 - f0) * math.sin(math.pi * t)
    if curve == 'dip':
        return lambda t: f0 - (f0 - f1) * math.sin(math.pi * t)
    if curve == 'fall':
        return lambda t: f1 + (f0 - f1) * (1 - t) ** 2
    return lambda t: f0 + (f1 - f0) * t


def make_carol(rng):
    """A robin-like phrase: a few clear, sliding syllables with short gaps."""
    base = rng.uniform(2300, 3300)
    notes = []
    for _ in range(rng.randint(3, 6)):
        f0 = base * rng.uniform(0.9, 1.35)
        f1 = f0 * rng.uniform(0.7, 1.4)
        notes.append((rng.uniform(0.07, 0.16), sweep(f0, f1, rng.choice(['line', 'arch', 'dip'])),
                      rng.uniform(0.04, 0.1), rng.uniform(0.6, 1.0), 0.0, 0.0))
    return notes


def make_trill(rng):
    """A sparrow-like trill: one quick down-chirp repeated fast and even."""
    f0, f1 = rng.uniform(5500, 6800), rng.uniform(3800, 4600)
    rate = rng.uniform(12, 19)
    length = 1 / rate * rng.uniform(0.45, 0.6)
    count = rng.randint(14, 26)
    return [(length, sweep(f0, f1, 'fall'), 1 / rate - length, 0.75 + 0.25 * math.sin(math.pi * k / count), 0.0, 0.0)
            for k in range(count)]


def make_whistle(rng):
    """A chickadee-like whistle: two to four long pure notes stepping down, with a little vibrato."""
    f = rng.uniform(3400, 4300)
    notes = []
    for _ in range(rng.randint(2, 4)):
        f_next = f * rng.uniform(0.82, 0.95)
        notes.append((rng.uniform(0.25, 0.45), sweep(f * 1.02, f, 'line'),
                      rng.uniform(0.05, 0.12), 0.8, rng.uniform(5, 8), f * 0.006))
        f = f_next
    return notes


def make_warble(rng):
    """A finch-like warble: a run of quick notes jumping about the scale, with a fast flutter."""
    notes = []
    f = rng.uniform(3000, 4500)
    for _ in range(rng.randint(12, 24)):
        f = min(6800, max(2600, f * rng.uniform(0.78, 1.28)))
        notes.append((rng.uniform(0.04, 0.08), sweep(f, f * rng.uniform(0.85, 1.2), rng.choice(['line', 'arch'])),
                      rng.uniform(0.005, 0.025), rng.uniform(0.55, 1.0), rng.uniform(30, 55), rng.uniform(60, 160)))
    return notes


def make_call(rng):
    """A short 'chip' call, two to four times."""
    f0 = rng.uniform(4500, 5600)
    return [(0.035, sweep(f0, f0 * 0.72, 'fall'), rng.uniform(0.25, 0.55), 0.9, 0.0, 0.0)
            for _ in range(rng.randint(2, 4))]


def render_phrase(notes):
    """A phrase (list of syllables and the gaps after them) as one buffer."""
    pieces, total = [], 0.0
    for seconds, path, gap, amp, vib_rate, vib_depth in notes:
        pieces.append((total, bird_syllable(seconds, path, amp, vib_rate, vib_depth)))
        total += seconds + gap
    out = zeros(int(total * SR) + 16)
    for at, s in pieces:
        start = int(at * SR)
        for i, v in enumerate(s):
            out[start + i] += v
    return out


def at_distance(phrase, distance):
    """
    Place a bird nearer or further: further is quieter, duller (high
    frequencies fall off with distance) and wetter (a couple of faint echoes
    off the trees). There is no stereo; distance is all level and tone.
    """
    out = array('d', phrase)
    one_pole_lowpass(out, 9000 - 5500 * distance)
    taps = [(0.041, 0.22 * distance), (0.093, 0.13 * distance), (0.157, 0.07 * distance)]
    longest = int(taps[-1][0] * SR)
    out.extend(zeros(longest))
    dry = array('d', out)
    for delay, g in taps:
        d = int(delay * SR)
        for i in range(len(dry) - d):
            out[i + d] += g * dry[i]
    gain = 1.0 - 0.72 * distance
    for i in range(len(out)):
        out[i] *= gain
    return out


def birdsong(seconds):
    rng = random.Random(1001)
    ring = zeros(int(seconds * SR))
    # The cast: each bird has a song type, a distance, when it joins, and how
    # long it rests between phrases. They join one by one, so the loop opens
    # with one or two birds and fills up into a chorus.
    birds = [
        ('carol', 0.15, 0.25, (2.2, 3.8)),
        ('whistle', 0.55, 3.5, (4.0, 6.5)),
        ('trill', 0.45, 6.0, (3.5, 6.0)),
        ('carol', 0.7, 9.0, (2.5, 4.5)),
        ('warble', 0.3, 12.0, (3.0, 5.5)),
        ('call', 0.85, 7.5, (2.0, 4.0)),
        ('trill', 0.9, 15.0, (4.0, 7.0)),
        ('whistle', 0.8, 17.0, (5.0, 8.0)),
    ]
    makers = {'carol': make_carol, 'trill': make_trill, 'whistle': make_whistle,
              'warble': make_warble, 'call': make_call}
    for kind, distance, joins, rests in birds:
        # Each bird knows two or three songs and repeats them, as real birds do.
        songs = [at_distance(render_phrase(makers[kind](rng)), distance) for _ in range(rng.randint(2, 3))]
        t = joins + rng.uniform(0, 0.8)
        while True:
            song = rng.choice(songs)
            # Leave the last half second clear so the seam is quiet.
            if t + len(song) / SR > seconds - 0.5:
                break
            mix(ring, song, t, rng.uniform(0.8, 1.0))
            t += len(song) / SR + rng.uniform(*rests)
    # The air: very quiet filtered noise that breathes slowly. It is made a
    # little longer than the loop and its end cross-faded into its start, so
    # it has no seam of its own.
    fade = int(1.0 * SR)
    n = len(ring)
    noise = array('d', (rng.uniform(-1, 1) for _ in range(n + fade)))
    one_pole_lowpass(noise, 1800)
    low = array('d', noise)
    one_pole_lowpass(low, 250)
    for i in range(len(noise)):
        noise[i] -= low[i]  # high-pass by removing the lows: a soft hiss of leaves, not rumble
    for i in range(fade):
        w = i / fade
        noise[i] = noise[i] * w + noise[n + i] * (1 - w)
    air = 0.012
    for i in range(n):
        ring[i] += air * (1 + 0.3 * math.sin(TAU * 2 * i / n)) * noise[i]
    return ring


# --- wind chimes -------------------------------------------------------------

def chimes(seconds):
    rng = random.Random(2002)
    ring = zeros(int(seconds * SR))
    # Six tubes tuned to a C major pentatonic. A struck tube rings at the
    # free-bar modes (1, 2.76, 5.40, 8.93 times the fundamental), which is
    # what makes a chime sound like metal and not a flute. Each tube has two
    # renders a hair apart, so repeated strikes are not identical.
    tubes = ['C6', 'D6', 'E6', 'G6', 'A6', 'C7']
    renders = []
    for name in tubes:
        f = note_freq(name)
        versions = []
        for detune in (1.0, 1.0015):
            g = f * detune
            versions.append(struck([
                (g, 1.0, 2.6), (g * 1.0021, 0.35, 2.4),  # a slow beat in the fundamental
                (g * 2.756, 0.45, 1.2), (g * 5.404, 0.22, 0.45), (g * 8.933, 0.1, 0.18),
            ], 6.0, attack=0.003))
        renders.append(versions)
    # Strikes come in gusts: a cluster of quick, uneven touches, then a lull.
    t = 0.15
    last = None
    while t < seconds - 7.0:  # the last gust finishes ringing before the seam
        for _ in range(rng.randint(2, 6)):
            k = rng.randrange(len(tubes))
            if k == last:
                k = (k + rng.choice([-1, 1])) % len(tubes)
            last = k
            mix(ring, rng.choice(renders[k]), t, rng.uniform(0.3, 1.0))
            t += rng.uniform(0.12, 0.7)
        t += rng.uniform(1.2, 3.2)
    return ring


# --- marimba -----------------------------------------------------------------

def marimba_note(f):
    # A tuned marimba bar: the fundamental, a partial tuned near four times it
    # (the bar is cut so it lands there) that dies quickly, and a brief
    # knock high up for the mallet.
    return struck([(f, 1.0, 0.42), (f * 3.93, 0.32, 0.09), (f * 9.2, 0.1, 0.02)], 1.8, attack=0.0015)


def marimba(seconds):
    rng = random.Random(3003)
    beat = 0.3125  # 96 bpm, in eighths
    bar = 8 * beat
    ring = zeros(int(seconds * SR))
    cache = {}

    def hit(name, at, gain):
        if name not in cache:
            cache[name] = marimba_note(note_freq(name))
        mix(ring, cache[name], at, gain * rng.uniform(0.9, 1.0))

    # A rising motif over four chords (I vi IV V in F). Each bar climbs the
    # chord and settles; the last bar of the loop ends on the tonic and rests
    # so the seam falls in a breath.
    chords = [
        ('F3', ['F4', 'A4', 'C5', 'F5', 'A5', 'C6']),
        ('D3', ['D4', 'F4', 'A4', 'D5', 'F5', 'A5']),
        ('Bb2', ['Bb3', 'D4', 'F4', 'Bb4', 'D5', 'F5']),
        ('C3', ['C4', 'E4', 'G4', 'C5', 'E5', 'G5']),
    ]
    bars = int(round(seconds / bar))
    for b in range(bars):
        root, tones = chords[b % 4]
        t0 = b * bar
        hit(root, t0, 0.5)
        # Rise through five chord tones, then answer down two.
        steps = [0, 1, 2, 3, 4, None, 3, 2]
        if b == bars - 1:
            steps = [0, 1, 2, 3, 4, None, None, None]
        for k, s in enumerate(steps):
            if s is not None:
                hit(tones[s], t0 + k * beat, 0.75 if k == 0 else 0.6)
        # Every other bar, a high grace note at the top of the climb.
        if b % 2 == 1 and b != bars - 1:
            hit(tones[5], t0 + 4.5 * beat, 0.35)
    return ring


# --- sunrise -----------------------------------------------------------------

def pad_tables(levels=8, size=2048, harmonics=18):
    """
    Single-cycle waves from dark to bright: a sawtooth's harmonics, with the
    upper ones faded more for the dark ones. Sweeping across them is a slow
    filter opening, done additively.
    """
    tables = []
    for lv in range(levels):
        bright = 0.6 + 5.5 * lv / (levels - 1)
        tab = array('d', [0.0]) * (size + 1)
        for k in range(1, harmonics + 1):
            a = (1 / k) * math.exp(-(k - 1) / bright)
            for i in range(size + 1):
                tab[i] += a * math.sin(TAU * k * i / size)
        peak = max(abs(v) for v in tab)
        tables.append(array('d', (v / peak for v in tab)))
    return tables


def sunrise(seconds):
    rng = random.Random(4004)
    n = int(seconds * SR)
    ring = zeros(n)
    tables = pad_tables()
    size = len(tables[0]) - 1
    top = len(tables) - 1
    # Two chords, each detuned in pairs: F major 9 and its relative, D minor 7.
    # They cross-fade over the loop (F at the seam, Dm at the middle) and the
    # brightness swells to its peak mid-loop. Every frequency is nudged to a
    # whole number of cycles per loop, so the pad joins at the seam exactly.
    chord_a = ['F2', 'C3', 'A3', 'E4', 'G4']
    chord_b = ['D2', 'A2', 'F3', 'C4', 'E4']
    voices = []
    for which, names in ((0, chord_a), (1, chord_b)):
        for name in names:
            f = note_freq(name)
            for cents in (-7, 6):
                freq = loop_cycles(f * 2 ** (cents / 1200), seconds)
                voices.append((which, freq * size / SR, 1.0 / (1 + 0.4 * names.index(name))))
    swell = array('d', (0.5 - 0.5 * math.cos(TAU * i / n) for i in range(n)))
    for which, inc, amp in voices:
        phase = 0.0
        for i in range(n):
            s = swell[i]
            # F holds near the seam, D minor near the middle.
            mixw = s if which else 1 - s
            pos = s * top
            lo = int(pos)
            hi = lo + 1 if lo < top else lo
            frac = pos - lo
            j = int(phase)
            a = tables[lo][j]
            b = tables[hi][j]
            ring[i] += amp * mixw * (0.45 + 0.55 * s) * (a + (b - a) * frac)
            phase += inc
            if phase >= size:
                phase -= size
    for i in range(n):
        ring[i] *= 0.12
    # On top, a slow arpeggio of soft bell tones from whichever chord is
    # sounding, six notes and two rests per phrase. The loop's last phrase
    # stops after four, so the bells have died away by the seam.
    bell = {}
    step = 0.5
    up_a = ['A4', 'C5', 'E5', 'G5', 'A5', 'C6']
    up_b = ['F4', 'A4', 'D5', 'E5', 'F5', 'A5']
    order = [0, 1, 2, 3, 4, 3]
    count = int(seconds / step)
    for k in range(count):
        slot = k % 8
        if slot >= 6 or (k >= count - 8 and slot >= 4):
            continue
        t = k * step + 0.05
        s = 0.5 - 0.5 * math.cos(TAU * t / seconds)
        name = (up_b if s > 0.5 else up_a)[order[slot]]
        if name not in bell:
            f = note_freq(name)
            bell[name] = struck([(f, 1.0, 0.9), (f * 2, 0.12, 0.4), (f * 3.01, 0.04, 0.2)], 3.0, attack=0.06)
        mix(ring, bell[name], t, 0.22 * rng.uniform(0.85, 1.0))
    return ring


# --- piano -------------------------------------------------------------------

def piano_note(f):
    """
    A piano-ish string: harmonics stretched sharp by the string's stiffness
    (inharmonicity B), brighter partials dying faster, each partial a pair of
    strings a fraction of a hertz apart (the slow shimmer of a real unison),
    and a quick dull thump of hammer felt at the start.
    """
    B = 0.00035
    base = 3.2 * (261.6 / f) ** 0.5  # lower notes ring longer
    partials = []
    for k in range(1, 11):
        fk = k * f * math.sqrt(1 + B * k * k)
        amp = (1 / k ** 1.3) * (1.0 if k < 4 else 0.7)
        decay = base / (1 + 0.45 * (k - 1))
        partials.append((fk, amp * 0.6, decay))
        if k <= 3:
            partials.append((fk + 0.35 * k, amp * 0.4, decay * 0.8))
    out = struck(partials, 3.6, attack=0.003)
    # The hammer: a few milliseconds of low, decaying thud.
    thud = 0.12
    for i in range(int(0.012 * SR)):
        out[i] += thud * math.exp(-i / (0.003 * SR)) * math.sin(TAU * 140 * i / SR)
    return out


def piano(seconds):
    rng = random.Random(5005)
    ring = zeros(int(seconds * SR))
    cache = {}
    beat = 0.3
    bar = 10 * beat  # eight arpeggio notes, then a held breath of two beats
    # D major: I V vi IV, rolled upward from the bass, with the pedal down
    # through each bar and lifted just before the next.
    chords = [
        ['D3', 'A3', 'D4', 'F#4', 'A4', 'D5', 'F#5', 'A5'],
        ['A2', 'E3', 'A3', 'C#4', 'E4', 'A4', 'C#5', 'E5'],
        ['B2', 'F#3', 'B3', 'D4', 'F#4', 'B4', 'D5', 'F#5'],
        ['G2', 'D3', 'G3', 'B3', 'D4', 'G4', 'B4', 'D5'],
    ]
    release = 0.5
    for b in range(int(round(seconds / bar))):
        notes = chords[b % 4]
        t0 = b * bar
        for k, name in enumerate(notes):
            if name not in cache:
                cache[name] = piano_note(note_freq(name))
            src = cache[name]
            at = t0 + k * beat + rng.uniform(0, 0.012)  # a human hand is never exactly on time
            # The pedal lifts at the end of the bar: the note is damped over half a second.
            keep = int((t0 + bar - release - at) * SR)
            fade = int(release * SR)
            sound = array('d', src[:min(len(src), keep + fade)])
            for i in range(keep, len(sound)):
                w = 1 - (i - keep) / fade
                sound[i] *= w * w
            gain = (0.55 if k == 0 else 0.42) * rng.uniform(0.85, 1.0) * (1 - 0.03 * k)
            mix(ring, sound, at, gain)
    return ring


# --- the two from the screen's Web Audio, as files ---------------------------

def web_audio_tone(freq, length, peak, square=False):
    """
    One note as frontend/src/core/alarm-sound.js plays it: an exponential rise
    from 0.0001 to `peak` in 15 ms and an exponential fall back to 0.0001 by
    `length`. A square wave is built from its odd harmonics up to the band
    limit, so it does not alias.
    """
    n = int((length + 0.02) * SR)
    out = zeros(n)
    rise = 0.015
    ks = [k for k in range(1, 40, 2) if k * freq < SR * 0.45] if square else [1]
    for i in range(n):
        t = i / SR
        if t < rise:
            env = 0.0001 * (peak / 0.0001) ** (t / rise)
        elif t < length:
            env = peak * (0.0001 / peak) ** ((t - rise) / (length - rise))
        else:
            env = 0.0
        if square:
            v = sum(math.sin(TAU * k * freq * t) / k for k in ks) * 4 / math.pi
        else:
            v = math.sin(TAU * freq * t)
        out[i] = env * v
    return out


def gentle(seconds):
    ring = zeros(int(seconds * SR))
    notes = [(0, 523.25), (0.45, 659.25), (0.9, 783.99), (1.35, 1046.5)]  # C5 E5 G5 C6
    tones = {f: web_audio_tone(f, 1.4, 0.5) for _, f in notes}
    for cycle in range(int(seconds / 4)):
        for offset, f in notes:
            mix(ring, tones[f], cycle * 4 + offset)
    return ring


def classic(seconds):
    ring = zeros(int(seconds * SR))
    beep = web_audio_tone(1000, 0.09, 0.22, square=True)
    for second in range(int(seconds)):
        for offset in (0, 0.16, 0.32, 0.48):
            mix(ring, beep, second + offset)
    return ring


# --- the catalogue -----------------------------------------------------------

SOUNDS = [
    # id, name, description, loop seconds, maker
    ('birdsong', 'Birdsong', 'A dawn chorus', 32, birdsong),
    ('chimes', 'Wind chimes', 'Soft chimes in a light breeze', 30, chimes),
    ('sunrise', 'Sunrise', 'A warm swelling pad with a slow arpeggio', 32, sunrise),
    ('piano', 'Piano', 'Gentle arpeggios in D major', 36, piano),
    ('marimba', 'Marimba', 'A calm rising marimba pattern', 30, marimba),
    ('gentle', 'Gentle', 'Four soft notes rising, every four seconds', 32, gentle),
    ('classic', 'Classic', 'The bedside-clock beep', 20, classic),
]


def level(x):
    peak = max(abs(v) for v in x)
    rms = math.sqrt(sum(v * v for v in x) / len(x))
    return peak, rms


def db(v):
    return 20 * math.log10(max(v, 1e-12))


def finish(x):
    """
    Remove any DC, then set the level: bring the RMS to TARGET_RMS_DBFS unless
    that would push the peak over PEAK_DBFS, in which case the peak decides.
    Sparse sounds (birds, chimes) end up a little under the target; that is
    the honest trade against squashing them.
    """
    mean = sum(x) / len(x)
    for i in range(len(x)):
        x[i] -= mean
    peak, rms = level(x)
    gain = min(10 ** (TARGET_RMS_DBFS / 20) / rms, 10 ** (PEAK_DBFS / 20) / peak)
    for i in range(len(x)):
        x[i] *= gain
    return x


def write_wav(path, x):
    pcm = array('h', (max(-32767, min(32767, int(round(v * 32767)))) for v in x))
    if sys.byteorder != 'little':
        pcm.byteswap()
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def ffmpeg_command():
    """ffmpeg on PATH, or one run from a container image; None when there is no route."""
    if shutil.which('ffmpeg'):
        return ['ffmpeg']
    if shutil.which('docker'):
        for image in ('linuxserver/ffmpeg', 'jrottenberg/ffmpeg'):
            ok = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True).returncode == 0
            if ok:
                return ['docker', 'run', '--rm', '-v', '/tmp:/tmp', image]
    return None


def to_ogg(ffmpeg, wav, ogg):
    # Quality 4 is ~ 80 kb/s for mono at this rate; bitexact keeps the
    # encoder's version string out, so reruns give the same file.
    cmd = ffmpeg + ['-hide_banner', '-loglevel', 'error', '-y', '-i', wav,
                    '-map_metadata', '-1', '-fflags', '+bitexact', '-flags:a', '+bitexact',
                    '-c:a', 'libvorbis', '-q:a', '4', ogg]
    subprocess.run(cmd, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--out', default=DEFAULT_OUT)
    parser.add_argument('--only', default='', help='comma-separated ids to make (default: all)')
    parser.add_argument('--wav', action='store_true', help='keep WAV files instead of converting to OGG')
    args = parser.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    only = set(filter(None, args.only.split(',')))
    ffmpeg = None if args.wav else ffmpeg_command()
    if not args.wav and ffmpeg is None:
        print('no ffmpeg found: keeping WAV files', file=sys.stderr)
    ext = 'ogg' if ffmpeg else 'wav'

    catalogue = []
    # /tmp so a containerised ffmpeg (which mounts /tmp) can read the WAVs too.
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        for sid, name, description, seconds, maker in SOUNDS:
            catalogue.append({'id': sid, 'name': name, 'description': description,
                              'file': f'{sid}.{ext}', 'seconds': seconds})
            if only and sid not in only:
                continue
            x = finish(maker(seconds))
            peak, rms = level(x)
            print(f'{sid:9s} {seconds:3d} s  peak {db(peak):6.1f} dBFS  rms {db(rms):6.1f} dBFS')
            if ffmpeg:
                wav = os.path.join(tmp, f'{sid}.wav')
                write_wav(wav, x)
                to_ogg(ffmpeg, wav, os.path.join(out, f'{sid}.ogg'))
            else:
                write_wav(os.path.join(out, f'{sid}.wav'), x)
    with open(os.path.join(out, 'sounds.json'), 'w') as f:
        json.dump(catalogue, f, indent=2)
        f.write('\n')


if __name__ == '__main__':
    main()
