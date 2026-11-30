# Alarm sounds: license

The sound files in this directory (`*.ogg`) and the catalogue `sounds.json`
were generated for Homeframe by `scripts/make_alarm_sounds.py`. They are
synthesised from scratch by that script (sine waves, sweeps, filtered noise,
and nothing else). No recordings, samples or third-party audio went into
them.

To the extent possible under law, the Homeframe authors have dedicated these
sounds to the public domain worldwide under the
[CC0 1.0 Universal Public Domain Dedication](https://creativecommons.org/publicdomain/zero/1.0/).
You may copy, modify, distribute and use them, even commercially, without
asking permission or giving credit.

To regenerate them (the output is deterministic):

    python3 scripts/make_alarm_sounds.py
