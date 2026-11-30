#!/usr/bin/env python3
"""Theme catalog comps (§16.4): one source for the eleven launch worlds.

Writes
  worlds.js     window.HF_WORLDS: variants, type, palettes and the measured
                contrast for every stage, read by kit.js and 09-themes.html
  device.css    the token sets, between the `worlds:tokens` markers

Colours are OKLCH only (§8.2). Contrast is measured, not assumed: OKLCH is
converted to sRGB (clipped to gamut) and scored with the WCAG 2 formula.
Hue tokens used as tile text get the "Fix contrast" nudge the plan describes
(lightness moved 1% at a time until they pass); the nudges are listed in the
output so nothing changes silently.

Run:  python3 -I worlds-build.py   (from this folder)
"""
import json, math, os, re

HERE = os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------------------
# colour maths
def oklch_to_oklab(L, C, H):
    h = math.radians(H)
    return L, C * math.cos(h), C * math.sin(h)

def oklab_to_lin(L, a, b):
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)

def lin_to_srgb8(c):
    c = min(1.0, max(0.0, c))
    v = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return v

def parse(s):
    m = re.match(r'oklch\(([\d.]+)%\s+([\d.]+)\s+([\d.]+)\)', s)
    return float(m.group(1)) / 100, float(m.group(2)), float(m.group(3))

def lab(s):
    return oklch_to_oklab(*parse(s))

def lum_lab(L, a, b):
    r, g, bl = (lin_to_srgb8(x) for x in oklab_to_lin(L, a, b))
    # back to linear from the clipped sRGB value
    def lin(v): return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(bl)

def lum(s): return lum_lab(*lab(s))

def ratio_l(l1, l2):
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)

def ratio(a, b): return ratio_l(lum(a), lum(b))

def mix(a, b, t):
    """color-mix(in oklab, a t, b): t is a's share."""
    A, B = lab(a), lab(b)
    return tuple(A[i] * t + B[i] * (1 - t) for i in range(3))

def ratio_mix(fg, a, b, t):
    return ratio_l(lum(fg), lum_lab(*mix(a, b, t)))

def hexof(s):
    r, g, b = (round(lin_to_srgb8(x) * 255) for x in oklab_to_lin(*lab(s)))
    return '#%02x%02x%02x' % (r, g, b)

def o(L, C, H): return 'oklch(%g%% %g %g)' % (L, C, H)

# --------------------------------------------------------------------------
# hue sets (category colours: light, cover, presence, camera, climate, media)
HUES_LIGHT = dict(light=o(55, .12, 75), cover=o(52, .15, 290), pres=o(52, .09, 175), cam=o(52, .15, 30), cli=o(55, .14, 45), med=o(52, .14, 260))
HUES_DARK = dict(light=o(82, .13, 82), cover=o(76, .12, 290), pres=o(78, .11, 170), cam=o(74, .14, 28), cli=o(77, .13, 52), med=o(76, .11, 255))
HUES_NIGHT = dict(light=o(64, .08, 75), cover=o(62, .06, 290), pres=o(62, .06, 170), cam=o(62, .08, 30), cli=o(63, .07, 50), med=o(62, .06, 255))

def mono_hues(c):
    return {k: c for k in HUES_LIGHT}

def stage(p, c, i, d, a, ai, at=None, al=None, ok=None, hues=None, **extra):
    s = dict(p=p, c=c, i=i, d=d, a=a, ai=ai, at=at or a, hues=hues)
    s['al'] = al
    s['ok'] = ok
    s.update(extra)
    return s

# --------------------------------------------------------------------------
# the catalog
W = []

W.append(dict(
    id='artifact', name='Artifact',
    line='Cool paper, dark ink and the amber signal. Today’s house look.',
    signature='Amber is the signal: only the running scene, the open tab and the timer carry it; the rest of the board holds to paper and ink.',
    type=dict(body='Plus Jakarta Sans', display='Plus Jakarta Sans', dw=600, dt=-0.03, bundled=True),
    radius=16, density='comfortable', tint=7,
    v=dict(chrome='outlined', surface='solid', icons='line', iconw='regular', chip=True, face='numeric', viz='bars', spark=False,
           status='pill', motion='calm', night='dimmed', rest='clock', layout='grid'),
    tv='Spacious density, type ×1.25, clock 120 px; focus ring in amber.',
    phone='Two columns, 44 px targets, greeting header.',
    low='Nothing to change: solid surface, no glass, calm motion becomes minimal.',
    stages=dict(
        day=stage(o(94.6, .004, 260), o(99, .002, 250), o(19.5, .015, 250), o(50, .02, 250), o(64, .14, 68), o(19, .03, 68), at=o(50, .11, 65), al=o(50, .15, 32), ok=o(50, .1, 160), hues=HUES_LIGHT),
        evening=stage(o(92, .012, 78), o(96.5, .012, 78), o(20, .012, 70), o(48, .02, 70), o(62, .14, 66), o(19, .03, 66), at=o(48, .11, 62), al=o(48, .15, 32), ok=o(48, .1, 160), hues=HUES_LIGHT),
        night=stage(o(8, .004, 260), o(12.5, .006, 260), o(68, .025, 60), o(54, .02, 60), o(58, .11, 65), o(12, .02, 65), at=o(62, .1, 65), al=o(62, .11, 32), ok=o(62, .07, 160), hues=HUES_NIGHT),
        resting=stage(o(94.6, .004, 260), o(99, .002, 250), o(19.5, .015, 250), o(50, .02, 250), o(64, .14, 68), o(19, .03, 68), at=o(50, .11, 65), hues=HUES_LIGHT),
    )))

W.append(dict(
    id='bloom', name='Bloom',
    line='Plum-black all day with a rose accent. Today’s second look.',
    signature='Rose as a field: a thing that needs you fills with rose (an open gate, never a locked door); every other tile stays plum.',
    type=dict(body='Geist', display='Geist', dw=500, dt=-0.04, bundled=True),
    radius=20, density='comfortable', tint=0,
    v=dict(chrome='flat', surface='gradient', icons='duotone', iconw='regular', chip=True, face='minimal', viz='rings', spark=False,
           status='field', motion='calm', night='ambient', rest='ambient', layout='grid', art='bloom'),
    tv='Rings grow to 120 px; the field state is also the TV’s focus colour.',
    phone='Two columns; the rose field tile moves to the top.',
    low='Gradient field stays (one static paint); calm motion becomes minimal.',
    stages=dict(
        day=stage(o(14, .025, 330), o(20, .03, 330), o(95, .01, 330), o(74, .03, 330), o(78, .12, 350), o(20, .05, 350), al=o(74, .14, 22), ok=o(78, .1, 165), hues=HUES_DARK, g1=o(24, .06, 340), g2=o(14, .025, 330)),
        evening=stage(o(13, .03, 340), o(19, .035, 340), o(94, .012, 340), o(73, .03, 340), o(76, .12, 352), o(20, .05, 350), al=o(73, .14, 22), ok=o(77, .1, 165), hues=HUES_DARK, g1=o(23, .07, 350), g2=o(13, .03, 340)),
        night=stage(o(7.5, .015, 330), o(11.5, .02, 330), o(68, .04, 340), o(54, .03, 340), o(60, .09, 350), o(10, .02, 350), at=o(64, .08, 350), al=o(64, .1, 22), ok=o(64, .07, 165), hues=HUES_NIGHT, g1=o(13, .04, 345), g2=o(7.5, .015, 330), art1=o(22, .07, 350), art2=o(17, .05, 320)),
        resting=stage(o(11, .025, 330), o(16, .03, 330), o(92, .012, 340), o(72, .03, 340), o(76, .12, 350), o(20, .05, 350), hues=HUES_DARK, g1=o(22, .06, 345), g2=o(11, .025, 330), art1=o(30, .09, 350), art2=o(24, .07, 320)),
    )))

W.append(dict(
    id='paper', name='Paper',
    line='Calm and editorial: newsprint grey, a serif headline and a blue pencil.',
    signature='The day as a front page: the time and the day’s one line are set as a serif headline in a left column, and the tiles sit under ruled heads like columns.',
    type=dict(body='Plus Jakarta Sans', display='Newsreader', dw=400, dt=-0.02, bundled=False, new=['Newsreader (SIL OFL 1.1), latin, wght 300–600; 132 KB with the optical-size axis, about 55 KB without it']),
    radius=0, density='comfortable', tint=0,
    v=dict(chrome='borderless', surface='solid', icons='line', iconw='light', chip=False, face='editorial', viz='numeric', spark=False,
           status='underline', motion='calm', night='clock', rest='clock', layout='hero'),
    tv='The headline column takes 40% of the width; tiles become a 2 × 2 grid of columns.',
    phone='Headline on top in serif, tiles below as ruled rows.',
    low='Nothing to change.',
    stages=dict(
        day=stage(o(94, .006, 95), o(96.5, .005, 95), o(21, .01, 60), o(46, .012, 60), o(44, .11, 258), o(97, .005, 95), al=o(48, .16, 30), ok=o(46, .08, 160), hues={k: o(44, .05, h) for k, h in dict(light=75, cover=290, pres=175, cam=30, cli=45, med=258).items()}),
        evening=stage(o(90, .012, 75), o(93, .011, 75), o(20, .012, 60), o(44, .015, 60), o(42, .11, 258), o(95, .01, 75), al=o(46, .16, 30), ok=o(44, .08, 160), hues={k: o(42, .05, h) for k, h in dict(light=75, cover=290, pres=175, cam=30, cli=45, med=258).items()}),
        night=stage(o(13, .006, 75), o(13, .006, 75), o(68, .015, 80), o(54, .012, 80), o(62, .08, 258), o(13, .006, 75), al=o(64, .1, 30), ok=o(62, .06, 160), hues=HUES_NIGHT),
        resting=stage(o(94, .006, 95), o(96.5, .005, 95), o(21, .01, 60), o(46, .012, 60), o(44, .11, 258), o(97, .005, 95), hues=HUES_LIGHT),
    )))

W.append(dict(
    id='cinema', name='Cinema',
    line='Dark and TV-first: a photo or the cover art fills the screen, the house sits on one shelf.',
    signature='The shelf: what is playing (or a house photo) fills the screen and the house controls sit in one row along the bottom third, like a streaming app’s row.',
    type=dict(body='Geist', display='Geist', dw=300, dt=-0.05, bundled=True),
    radius=14, density='spacious', tint=0,
    v=dict(chrome='glass', surface='photo', icons='line', iconw='regular', chip=False, face='minimal', viz='bars', spark=False,
           status='pill', motion='calm', night='photo', rest='photo', layout='shelf'),
    tv='The native layout: the shelf is the D-pad row, focus lifts a tile 6% and draws a 3 px ring.',
    phone='Cover art on top, the shelf becomes two columns below it.',
    low='Glass becomes a solid card; the photo leaves the board and shows only when the screen rests; motion minimal.',
    stages=dict(
        day=stage(o(12, .01, 265), o(19, .012, 265), o(96, .005, 265), o(78, .01, 265), o(84, .13, 85), o(18, .02, 85), al=o(72, .15, 25), ok=o(78, .1, 160), hues=HUES_DARK, photo=o(48, .06, 45)),
        evening=stage(o(11, .012, 270), o(18, .014, 270), o(95, .006, 270), o(77, .01, 270), o(82, .13, 80), o(18, .02, 85), al=o(72, .15, 25), ok=o(78, .1, 160), hues=HUES_DARK, photo=o(42, .06, 40)),
        night=stage(o(6, .005, 265), o(10, .006, 265), o(66, .01, 265), o(52, .01, 265), o(60, .1, 85), o(8, .01, 85), at=o(64, .09, 85), al=o(62, .1, 25), ok=o(62, .07, 160), hues=HUES_NIGHT, photo=o(22, .03, 45)),
        resting=stage(o(8, .008, 265), o(14, .01, 265), o(94, .006, 265), o(76, .01, 265), o(82, .13, 85), o(18, .02, 85), hues=HUES_DARK, photo=o(48, .06, 45)),
    )))

W.append(dict(
    id='clear', name='Clear',
    line='High contrast and accessible: white, black, one strong blue, everything said in words.',
    signature='Nothing relies on colour: every state is a word with a shape (a filled black pill reads “Open”, a ring reads “Locked”), tiles are fewer and larger, targets are 1.5×.',
    type=dict(body='Atkinson Hyperlegible Next', display='Atkinson Hyperlegible Next', dw=700, dt=-0.02, bundled=False, scale=1.15, new=['Atkinson Hyperlegible Next (SIL OFL 1.1), latin, wght 200–800, about 34 KB']),
    radius=14, density='spacious', tint=0, bw=2.5,
    v=dict(chrome='outlined', surface='solid', icons='filled', iconw='bold', chip=True, face='numeric', viz='numeric', spark=False,
           status='pill', motion='minimal', night='dimmed', rest='clock', layout='roomy'),
    tv='Three tiles a row, type ×1.35, a 4 px focus ring that never relies on colour.',
    phone='One column, 64 px rows, every value as a word.',
    low='Nothing to change.',
    stages=dict(
        day=stage(o(99, 0, 0), o(100, 0, 0), o(14, 0, 0), o(34, 0, 0), o(44, .2, 264), o(100, 0, 0), al=o(44, .18, 27), ok=o(42, .11, 155), hues={k: o(38, .12, h) for k, h in dict(light=70, cover=290, pres=170, cam=27, cli=45, med=264).items()}, rule=o(14, 0, 0)),
        evening=stage(o(96, .008, 85), o(99, .004, 85), o(14, .005, 85), o(34, .008, 85), o(43, .2, 264), o(100, 0, 0), al=o(44, .18, 27), ok=o(42, .11, 155), hues={k: o(38, .12, h) for k, h in dict(light=70, cover=290, pres=170, cam=27, cli=45, med=264).items()}, rule=o(14, .005, 85)),
        night=stage(o(4, 0, 0), o(4, 0, 0), o(70, .03, 85), o(60, .02, 85), o(70, .12, 85), o(4, 0, 0), al=o(68, .12, 30), ok=o(68, .08, 155), hues={k: o(66, .06, h) for k, h in dict(light=80, cover=290, pres=170, cam=30, cli=50, med=255).items()}, rule=o(70, .03, 85)),
        resting=stage(o(99, 0, 0), o(100, 0, 0), o(14, 0, 0), o(34, 0, 0), o(44, .2, 264), o(100, 0, 0), hues=HUES_LIGHT, rule=o(14, 0, 0)),
    )))

W.append(dict(
    id='mono', name='Mono',
    line='Minimal monochrome, made to survive e-ink: greys only, weight does the work.',
    signature='No hue anywhere: an active or urgent thing inverts (ink field, paper type) and goes bold; the same board maps one-to-one onto four e-ink greys.',
    type=dict(body='Geist', display='Geist Mono', dw=500, dt=-0.04, bundled=True),
    radius=6, density='compact', tint=0, bw=1.5,
    v=dict(chrome='outlined', surface='solid', icons='line', iconw='regular', chip=False, face='minimal', viz='bars', spark=False,
           status='field', motion='minimal', night='clock', rest='clock', layout='dense'),
    tv='Dense becomes the regular grid; numerals in Geist Mono at 1.3×.',
    phone='Two columns, hairline tiles, inverted state tiles first.',
    low='Nothing to change. E-ink: greys map to 4 levels, no wash.',
    stages=dict(
        day=stage(o(93, 0, 0), o(97, 0, 0), o(16, 0, 0), o(42, 0, 0), o(16, 0, 0), o(97, 0, 0), al=o(16, 0, 0), ok=o(16, 0, 0), hues=mono_hues(o(30, 0, 0)), rule=o(16, 0, 0)),
        evening=stage(o(89, .004, 80), o(94, .003, 80), o(16, .003, 80), o(40, .004, 80), o(16, .003, 80), o(94, .003, 80), al=o(16, 0, 0), ok=o(16, 0, 0), hues=mono_hues(o(30, .003, 80)), rule=o(16, .003, 80)),
        night=stage(o(6, 0, 0), o(9, 0, 0), o(66, 0, 0), o(52, 0, 0), o(66, 0, 0), o(6, 0, 0), al=o(66, 0, 0), ok=o(66, 0, 0), hues=mono_hues(o(60, 0, 0)), rule=o(66, 0, 0)),
        resting=stage(o(93, 0, 0), o(97, 0, 0), o(16, 0, 0), o(42, 0, 0), o(16, 0, 0), o(97, 0, 0), hues=mono_hues(o(30, 0, 0)), rule=o(16, 0, 0)),
    )))

W.append(dict(
    id='linen', name='Linen',
    line='Warm Scandinavian: linen weave, oiled oak, walnut ink and a fjord blue.',
    signature='The oak shelf: the header sits on a band of flat oak colour, and the tiles rest below it like cards on linen.',
    type=dict(body='Plus Jakarta Sans', display='Plus Jakarta Sans', dw=300, dt=-0.04, bundled=True),
    radius=12, density='comfortable', tint=0,
    v=dict(chrome='paper', surface='texture', icons='line', iconw='light', chip=True, face='numeric', viz='bars', spark=False,
           status='dot', motion='calm', night='dimmed', rest='clock', layout='grid'),
    tv='The oak band runs full width with the clock; tiles three a row.',
    phone='The oak band is the greeting header.',
    low='The linen weave becomes solid linen colour; calm motion becomes minimal.',
    stages=dict(
        day=stage(o(91, .014, 82), o(97, .008, 85), o(25, .025, 55), o(46, .025, 55), o(47, .08, 235), o(97, .008, 85), al=o(48, .14, 28), ok=o(47, .08, 155), hues=HUES_LIGHT, band=o(76, .07, 72), bandi=o(24, .03, 55)),
        evening=stage(o(86, .022, 70), o(93, .016, 72), o(23, .025, 55), o(43, .025, 55), o(45, .08, 235), o(96, .01, 85), al=o(46, .14, 28), ok=o(45, .08, 155), hues=HUES_LIGHT, band=o(68, .08, 62), bandi=o(18, .03, 55)),
        night=stage(o(14, .014, 60), o(18, .016, 60), o(68, .03, 72), o(54, .025, 72), o(60, .06, 235), o(12, .01, 60), at=o(64, .06, 235), al=o(64, .1, 30), ok=o(62, .06, 155), hues=HUES_NIGHT, band=o(24, .03, 60), bandi=o(68, .03, 72)),
        resting=stage(o(91, .014, 82), o(97, .008, 85), o(25, .025, 55), o(46, .025, 55), o(47, .08, 235), o(97, .008, 85), hues=HUES_LIGHT, band=o(76, .07, 72), bandi=o(24, .03, 55)),
    )))

W.append(dict(
    id='playroom', name='Playroom',
    line='Playful, for the family and kids: sky paper, round type, each tile its own colour.',
    signature='A big friendly clock face that a child can read, with the next thing written in words under it (“School run in 33 minutes”); every tile wears its own colour.',
    type=dict(body='Fredoka', display='Fredoka', dw=600, dt=-0.01, bundled=False, new=['Fredoka (SIL OFL 1.1), latin, wght 300–700, about 30 KB']),
    radius=26, density='spacious', tint=30, valtext='dim',
    v=dict(chrome='flat', surface='solid', icons='filled', iconw='bold', chip=True, face='analog', viz='rings', spark=False,
           status='field', motion='snappy', night='clock', rest='clock', layout='hero'),
    tv='Clock face on the left at 380 px, four tiles on the right.',
    phone='Clock on top at 180 px with the next thing, tiles below.',
    low='Snappy motion becomes minimal; nothing else changes.',
    stages=dict(
        day=stage(o(94.5, .025, 235), o(99.5, .005, 235), o(25, .06, 275), o(44, .05, 275), o(70, .16, 50), o(25, .06, 275), at=o(50, .15, 40), al=o(50, .18, 25), ok=o(48, .1, 160), hues=dict(light=o(80, .15, 90), cover=o(68, .15, 300), pres=o(76, .14, 160), cam=o(68, .17, 25), cli=o(74, .15, 55), med=o(66, .14, 250))),
        evening=stage(o(90, .03, 60), o(97, .012, 70), o(24, .06, 275), o(42, .05, 275), o(68, .16, 50), o(24, .06, 275), at=o(48, .15, 40), al=o(48, .18, 25), ok=o(46, .1, 160), hues=dict(light=o(78, .15, 85), cover=o(66, .15, 300), pres=o(74, .14, 160), cam=o(66, .17, 25), cli=o(72, .15, 55), med=o(64, .14, 250))),
        night=stage(o(15, .04, 275), o(20, .045, 275), o(70, .04, 275), o(58, .04, 275), o(60, .09, 60), o(15, .04, 275), at=o(66, .08, 60), al=o(64, .1, 25), ok=o(64, .07, 160), hues=HUES_NIGHT),
        resting=stage(o(94.5, .025, 235), o(99.5, .005, 235), o(25, .06, 275), o(44, .05, 275), o(70, .16, 50), o(25, .06, 275), at=o(50, .15, 40), hues=HUES_LIGHT),
    )))

W.append(dict(
    id='seasons', name='Seasons',
    line='Nature, shifting with the year: a horizon at the foot of the wall that takes the season’s colours.',
    signature='The horizon: low hills drawn along the bottom of the board in this season’s colours (November: lichen, moss and bracken); the palette moves four times a year.',
    type=dict(body='Plus Jakarta Sans', display='Plus Jakarta Sans', dw=500, dt=-0.035, bundled=True),
    radius=18, density='comfortable', tint=0,
    v=dict(chrome='raised', surface='ambient', icons='line', iconw='regular', chip=True, face='numeric', viz='bars', spark=True,
           status='dot', motion='calm', night='ambient', rest='ambient', layout='grid', art='horizon'),
    tv='The horizon is taller (22% of height) and the clock sits on it.',
    phone='The horizon sits behind the greeting header.',
    low='The art is one static paint and stays; calm motion becomes minimal.',
    seasons_note='Winter: frost and slate, accent oklch(50% 0.08 240). Spring: new leaf, oklch(52% 0.12 145). Summer: hay, oklch(55% 0.12 85). Autumn (shown): bracken, oklch(52% 0.12 50).',
    stages=dict(
        day=stage(o(93, .012, 115), o(98, .006, 115), o(24, .02, 150), o(45, .02, 150), o(52, .12, 50), o(98, .006, 115), al=o(48, .15, 28), ok=o(46, .09, 155), hues=HUES_LIGHT, art1=o(84, .03, 125), art2=o(74, .05, 140), art3=o(62, .08, 55)),
        evening=stage(o(86, .025, 60), o(94, .015, 65), o(22, .02, 60), o(42, .02, 60), o(50, .12, 48), o(97, .01, 65), al=o(46, .15, 28), ok=o(44, .09, 155), hues=HUES_LIGHT, art1=o(76, .045, 55), art2=o(64, .06, 45), art3=o(48, .07, 30)),
        night=stage(o(12, .015, 240), o(16, .018, 240), o(68, .02, 120), o(54, .02, 120), o(58, .09, 55), o(12, .015, 240), at=o(62, .08, 55), al=o(64, .1, 28), ok=o(62, .07, 155), hues=HUES_NIGHT, art1=o(18, .02, 240), art2=o(22, .025, 200), art3=o(26, .03, 160)),
        resting=stage(o(93, .012, 115), o(98, .006, 115), o(24, .02, 150), o(45, .02, 150), o(52, .12, 50), o(98, .006, 115), hues=HUES_LIGHT, art1=o(84, .03, 125), art2=o(74, .05, 140), art3=o(62, .08, 55)),
    )))

W.append(dict(
    id='instrument', name='Instrument',
    line='Retro analog: a warm grey faceplate, black legends and one orange needle.',
    signature='Every level is a needle on a ticked scale: volume, the timer and the blinds read as dials, and the clock is an instrument face with a minute track and one orange needle.',
    type=dict(body='Geist', display='Geist Mono', dw=400, dt=-0.02, bundled=True),
    radius=10, density='comfortable', tint=0,
    v=dict(chrome='raised', surface='solid', icons='line', iconw='bold', chip=False, face='instrument', viz='dials', spark=False,
           status='dot', motion='calm', night='clock', rest='clock', layout='grid'),
    tv='Dials grow to 150 px; the clock dial sits left of the date.',
    phone='Two columns; each level tile is one dial.',
    low='Calm motion (the needle settles over 240 ms) becomes minimal: the needle jumps.',
    stages=dict(
        day=stage(o(86, .012, 85), o(93, .008, 85), o(19, .005, 85), o(40, .01, 85), o(66, .18, 45), o(17, .02, 45), at=o(50, .16, 40), al=o(48, .17, 28), ok=o(46, .1, 150), hues=mono_hues(o(36, .01, 85))),
        evening=stage(o(82, .02, 70), o(90, .014, 72), o(18, .008, 70), o(38, .012, 70), o(64, .18, 45), o(17, .02, 45), at=o(48, .16, 40), al=o(46, .17, 28), ok=o(44, .1, 150), hues=mono_hues(o(34, .012, 72))),
        night=stage(o(9, .005, 60), o(13, .006, 60), o(68, .09, 70), o(54, .06, 68), o(62, .15, 45), o(9, .005, 60), at=o(64, .14, 45), al=o(64, .12, 28), ok=o(62, .07, 150), hues=mono_hues(o(60, .07, 70))),
        resting=stage(o(86, .012, 85), o(93, .008, 85), o(19, .005, 85), o(40, .01, 85), o(66, .18, 45), o(17, .02, 45), at=o(50, .16, 40), hues=mono_hues(o(36, .01, 85))),
    )))

W.append(dict(
    id='night-hotel', name='Night Hotel',
    line='Luxe, at its best after dark: bone by day, deep navy from evening, brass hairlines.',
    signature='The turndown card: at night the board folds to one centred card in a brass hairline frame with the time in a display serif and three facts (doors locked, alarm, blinds).',
    type=dict(body='Geist', display='Cormorant Garamond', dw=400, dt=-0.02, bundled=False, new=['Cormorant Garamond (SIL OFL 1.1), latin, wght 300–600, about 38 KB; display sizes only (clock, rest card)']),
    radius=4, density='comfortable', tint=0, bw=1,
    v=dict(chrome='outlined', surface='solid', icons='line', iconw='light', chip=False, face='numeric', viz='numeric', spark=False,
           status='underline', motion='calm', night='clock', rest='clock', layout='grid', frame=True),
    tv='Navy from evening; the turndown card is the TV’s night face too.',
    phone='Turndown card full width at night.',
    low='Nothing to change.',
    stages=dict(
        day=stage(o(93, .008, 60), o(97, .006, 60), o(20, .02, 255), o(44, .02, 255), o(72, .1, 80), o(18, .02, 255), at=o(48, .08, 75), al=o(48, .15, 28), ok=o(46, .08, 160), hues={k: o(44, .06, h) for k, h in dict(light=78, cover=290, pres=175, cam=30, cli=50, med=255).items()}, rule=o(62, .08, 78)),
        evening=stage(o(22, .03, 255), o(26, .035, 255), o(93, .01, 80), o(76, .02, 80), o(78, .1, 82), o(18, .02, 255), al=o(74, .12, 28), ok=o(76, .08, 160), hues={k: o(80, .06, h) for k, h in dict(light=82, cover=290, pres=175, cam=30, cli=50, med=255).items()}, rule=o(66, .08, 80)),
        night=stage(o(8, .015, 255), o(11, .02, 255), o(68, .05, 82), o(56, .04, 82), o(62, .09, 80), o(8, .015, 255), al=o(64, .1, 28), ok=o(62, .06, 160), hues={k: o(62, .05, h) for k, h in dict(light=82, cover=290, pres=175, cam=30, cli=50, med=255).items()}, rule=o(50, .07, 80)),
        resting=stage(o(14, .025, 255), o(18, .03, 255), o(90, .012, 80), o(72, .02, 80), o(76, .1, 82), o(18, .02, 255), hues=HUES_DARK, rule=o(60, .08, 80)),
    )))

# --------------------------------------------------------------------------
NUDGES = []

def is_dark(s): return parse(s['p'])[0] < 0.5

def fix(name, fg, bgs, need, dark, cap=None):
    """Nudge lightness until fg passes `need` against every bg in bgs."""
    L, C, H = parse(fg)
    L *= 100
    orig = fg
    for _ in range(80):
        cur = o(round(L, 1), C, H)
        if min(ratio(cur, b) for b in bgs) >= need:
            if cur != orig: NUDGES.append((name, orig, cur))
            return cur
        L = L + 1 if dark else L - 1
        if cap and L > cap: L = cap; C = max(0, C - .01)
    return cur

def measure(w):
    out = {}
    tint = w.get('tint', 0) / 100
    for st, s in w['stages'].items():
        dark = is_dark(s)
        night = st == 'night'
        need_ink = 4.5 if night else 7.0
        s.setdefault('rule', None)
        # hue tokens are tile text (values) and icon colours: nudge to pass on the card,
        # and on the tinted card where the theme tints tiles
        hues = dict(s['hues'])
        dimval = w.get('valtext') == 'dim'
        for k, v in hues.items():
            if dimval: continue  # values are set in dim ink; hues are fields and glyph discs only
            hues[k] = fix('%s/%s/%s' % (w['id'], st, k), v, [s['c']], 4.5, dark, cap=70 if night else None)
        s['hues'] = hues
        # secondary text and accent-as-text get the same "Fix contrast" nudge
        s['d'] = fix('%s/%s/dim' % (w['id'], st), s['d'], [s['c'], s['p']], 4.5, dark, cap=66 if night else None)
        s['at'] = fix('%s/%s/accent-text' % (w['id'], st), s['at'], [s['c'], s['p']], 4.5, dark, cap=70 if night else None)
        for key in ('al', 'ok'):
            if s.get(key): s[key] = fix('%s/%s/%s' % (w['id'], st, key), s[key], [s['c']], 4.5, dark, cap=70 if night else None)
        c2 = mix(s['i'], s['c'], .06)
        # filled icons: the glyph is ink or card, whichever reads better on the hue discs
        gi = min(ratio(s['i'], v) for v in hues.values()); gc = min(ratio(s['c'], v) for v in hues.values())
        s['glyph'] = s['i'] if gi >= gc else s['c']
        def r(fg, bg): return round(ratio(fg, bg), 2)
        m = dict(
            ink_paper=r(s['i'], s['p']), ink_card=r(s['i'], s['c']),
            ink_row=round(ratio_l(lum(s['i']), lum_lab(*c2)), 2),
            dim_card=r(s['d'], s['c']), dim_paper=r(s['d'], s['p']),
            accent_text=round(min(ratio(s['at'], s['p']), ratio(s['at'], s['c'])), 2),
            on_accent=r(s['ai'], s['a']),
            hue_text_min=round(min(ratio(v, s['c']) for v in hues.values()), 2),
            ink_L=round(parse(s['i'])[0] * 100, 1),
        )
        if tint and st != 'night':
            m['ink_on_tint_min'] = round(min(ratio_mix(s['i'], v, s['c'], tint) for v in hues.values()), 2)
            m['dim_on_tint_min'] = round(min(ratio_mix(s['d'], v, s['c'], tint) for v in hues.values()), 2)
        if s.get('band'):
            m['band_ink'] = r(s['bandi'], s['band'])
        if w['v']['chrome'] == 'glass':
            # worst case: the glass card at 78% over the brightest part of the photo
            wc = mix(s['c'], s['photo'], .78)
            m['ink_glass_worst'] = round(ratio_l(lum(s['i']), lum_lab(*wc)), 2)
            m['dim_glass_worst'] = round(ratio_l(lum(s['d']), lum_lab(*wc)), 2)
        m['glyph_min'] = round(max(gi, gc), 2)
        if s.get('al'):
            m['alert_text'] = r(s['al'], s['c'])
            m['alert_field'] = round(max(ratio(s['p'], s['al']), ratio(s['i'], s['al'])), 2)
            s['alink'] = s['p'] if ratio(s['p'], s['al']) >= ratio(s['i'], s['al']) else s['i']
        checks = [m['ink_paper'] >= need_ink, m['ink_card'] >= need_ink, m['dim_card'] >= 4.5, m['accent_text'] >= 4.5, m['on_accent'] >= 4.5]
        if night: checks.append(m['ink_L'] <= 70)
        if 'ink_glass_worst' in m: checks.append(m['ink_glass_worst'] >= need_ink)
        if 'ink_on_tint_min' in m: checks.append(m['ink_on_tint_min'] >= need_ink)
        if 'dim_on_tint_min' in m: checks.append(m['dim_on_tint_min'] >= 4.5)
        if not dimval: checks.append(m['hue_text_min'] >= 4.5)
        m['pass'] = all(checks)
        m['need_ink'] = need_ink
        out[st] = m
    return out

CSS_KEYS = [('p', '--p'), ('c', '--c'), ('i', '--i'), ('d', '--d'), ('a', '--a'), ('ai', '--ai'), ('at', '--at'), ('al', '--al'), ('ok', '--ok'),
            ('band', '--band'), ('bandi', '--bandi'), ('g1', '--g1'), ('g2', '--g2'), ('art1', '--art1'), ('art2', '--art2'), ('art3', '--art3'), ('photo', '--photo'), ('rule', '--rule')]

def css_for(w):
    t = w['type']
    fam = lambda f: "'%s', system-ui, sans-serif" % f if 'Mono' not in f and f not in ('Newsreader', 'Cormorant Garamond') else (
        "'%s', ui-monospace, monospace" % f if 'Mono' in f else "'%s', Georgia, serif" % f)
    sel = ".bd[data-theme='w-%s']" % w['id']
    base = ["--f: %s" % fam(t['body']), "--fd: %s" % fam(t['display']), "--fdw: %d" % t['dw'], "--fdt: %gem" % t['dt'],
            "--rad: %dpx" % w['radius'], "--tint: %d%%" % w.get('tint', 0), "--bw: %gpx" % w.get('bw', 1), "--ts: %g" % t.get('scale', 1)]
    lines = []
    for st, s in w['stages'].items():
        decl = []
        for k, var in CSS_KEYS:
            if s.get(k): decl.append('%s: %s' % (var, s[k]))
        for hk, hv in s['hues'].items():
            decl.append('--h-%s: %s' % (hk, hv))
        decl.append('--glyph: %s' % s['glyph'])
        if s.get('alink'): decl.append('--alink: %s' % s['alink'])
        if st == 'day':
            lines.append('%s { %s; }' % (sel, '; '.join(base + decl)))
        else:
            lines.append("%s[data-stage='%s'] { %s; }" % (sel, st, '; '.join(decl)))
    return '\n'.join(lines)

def main():
    data = []
    for w in W:
        w['measured'] = measure(w)
        w['hex'] = {st: {k: hexof(s[k]) for k in ('p', 'c', 'i', 'd', 'a', 'at')} for st, s in w['stages'].items()}
        data.append(w)
    css = '\n'.join(css_for(w) for w in W)
    path = os.path.join(HERE, 'device.css')
    src = open(path).read()
    start, end = '/* worlds:tokens:start (generated by worlds-build.py, do not edit by hand) */', '/* worlds:tokens:end */'
    block = start + '\n' + css + '\n' + end
    if start in src:
        src = re.sub(re.escape(start) + r'.*?' + re.escape(end), lambda _: block, src, flags=re.S)
    else:
        src = src.rstrip('\n') + '\n\n' + block + '\n'
    open(path, 'w').write(src)
    js = '/* Generated by worlds-build.py. The eleven launch themes (§16.4) as data: variants, type, palettes, measured contrast. */\nwindow.HF_WORLDS = ' + json.dumps({w['id']: w for w in data}, indent=1, ensure_ascii=False) + ';\nwindow.HF_WORLD_NUDGES = ' + json.dumps(NUDGES) + ';\n'
    open(os.path.join(HERE, 'worlds.js'), 'w').write(js)
    for w in data:
        for st, m in w['measured'].items():
            flag = 'ok ' if m['pass'] else 'FAIL'
            print('%-11s %-8s %s ink/paper %5.2f ink/card %5.2f dim %5.2f accent-text %5.2f on-accent %5.2f hue %5.2f L %4.1f %s' % (
                w['id'], st, flag, m['ink_paper'], m['ink_card'], m['dim_card'], m['accent_text'], m['on_accent'], m['hue_text_min'], m['ink_L'],
                ' '.join('%s %s' % (k, m[k]) for k in ('ink_on_tint_min', 'dim_on_tint_min', 'band_ink', 'ink_glass_worst', 'alert_text') if k in m)))
    print('nudged %d hue/state tokens' % len(NUDGES))

if __name__ == '__main__':
    main()
