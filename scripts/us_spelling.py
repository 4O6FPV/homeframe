#!/usr/bin/env python3
"""US English spelling: the word map, the sweep, and the en-GB variant.

Homeframe is written in US English (docs/TRANSLATING.md "Spelling"). This
script holds the one word map between British and US spelling and uses it
three ways:

  python3 scripts/us_spelling.py map
      writes frontend/src/i18n/spelling-en-GB.json, the US -> British rules the
      screens and the admin use to say a catalog in en-GB (core/spelling.js).

  python3 scripts/us_spelling.py sweep [--write] PATH...
      finds British spellings in what people read and (with --write) changes
      them: Markdown prose (not code, inline code or link targets), catalog
      values (never ids), Android <string> text (never names), YAML values
      (never keys), and, in source files, sentence-like string literals (never
      identifiers, keys, class names or paths), comments and docstrings (not
      their `inline code`). Prints every change. A line that says
      "us-spelling: ignore" is left as it is (a British word quoted on purpose).

  python3 scripts/us_spelling.py check PATH...
      the sweep, writing nothing: prints `path:line: old -> new` for each
      British spelling and exits 1 if there is one. scripts/ci.sh runs it on
      every changed file (step `us-spelling`); the files that hold British
      English on purpose (EXEMPT) are passed over.

  python3 scripts/us_spelling.py android [--check]
      writes (or checks) each app's values-en-rGB/strings.xml from its US
      values/strings.xml.

Only words whose spelling differs go in the map. Words with two meanings in
US English (program/programme, meter/metre, check/cheque, licensed) are
swept toward US but never mapped back, so en-GB never guesses. "license" is
mapped back to "licence": in what people read it is the noun.
"""

from __future__ import annotations

import io
import json
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP_FILE = ROOT / "frontend/src/i18n/spelling-en-GB.json"
ANDROID_APPS = [ROOT / "tv-app/app/src/main/res", ROOT / "tv-app/tablet/src/main/res"]

# --- the map ------------------------------------------------------------------

# -ise -> -ize stems (organis-e, recognis-ed ...). British -isation, -iser too.
IZE_STEMS = """
accessor amort anonym apolog atom author bastard brutal cannibal canonical capital carbon categor
central character civil colon commercial compartmental computer conceptual contain containeris
contextual critic crystall custom decentral demon desensit deserial desynchron digit dramat econom
emphas energ equal familiar fantas fertil final formal fossil galvan general global harmon hospital
human hypothes ideal immun individual industrial initial internal international item jeopard
legal legitim liberal local magnet margin material maxim mechan memor mesmer metabol militar minim
mobil modern moistur monet motor national natural neutral normal optim organ ostrac oxid parameter
parametr pasteur patron penal personal plagiar plural polar popular pressur prioritis privat public
quant random raster rational real recogn regular reorgan resynchron revital sanit scrutin sensit
serial social special stabil standard steril stigmat subsid summar symbol sympath synchron synthes
terror theor token trivial unauthor uncategor unrecogn util vandal vector verbal victim virtual
visual weather winter
"""
IZE_ENDINGS = {
    "ise": "ize", "ised": "ized", "ises": "izes", "ising": "izing", "iser": "izer", "isers": "izers",
    "isable": "izable", "isation": "ization", "isations": "izations",
}

# -yse -> -yze (not "analyses": the plural of analysis is the same in both).
YZE_STEMS = "anal paral catal dial"
YZE_ENDINGS = {"yse": "yze", "ysed": "yzed", "ysing": "yzing", "yser": "yzer", "ysers": "yzers"}

# -our -> -or, and what is made from them.
OUR_STEMS = """
arbo ardo armo behavio cando clamo colo demeano endeavo favo fervo flavo harbo hono humo labo
neighbo odo parlo rigo rumo savio savo splendo tumo valo vapo vigo
"""
OUR_ENDINGS = [
    "", "s", "ed", "ing", "ful", "fully", "less", "able", "ably", "al", "ally", "er", "ers", "ite",
    "ites", "itism", "hood", "hoods", "ism", "ist", "ists", "ise", "ised", "ises", "ising", "isation",
    "ize", "ized", "izes", "izing", "ization", "way", "ways", "ings", "y",
]

# Single words (and their forms), British: US.
WORDS = {
    # -re -> -er
    "centre": "center", "centres": "centers", "centred": "centered", "centring": "centering",
    "centrepiece": "centerpiece", "epicentre": "epicenter",
    "metre": "meter", "metres": "meters", "kilometre": "kilometer", "kilometres": "kilometers",
    "centimetre": "centimeter", "centimetres": "centimeters", "millimetre": "millimeter",
    "millimetres": "millimeters", "litre": "liter", "litres": "liters", "fibre": "fiber",
    "fibres": "fibers", "theatre": "theater", "theatres": "theaters", "calibre": "caliber",
    "sombre": "somber", "spectre": "specter", "sabre": "saber", "lustre": "luster",
    "meagre": "meager", "manoeuvre": "maneuver", "manoeuvres": "maneuvers",
    # -ence -> -ense
    "defence": "defense", "defences": "defenses", "offence": "offense", "offences": "offenses",
    "pretence": "pretense",
    # doubled l
    "cancelled": "canceled", "cancelling": "canceling", "travelled": "traveled",
    "travelling": "traveling", "traveller": "traveler", "travellers": "travelers",
    "labelled": "labeled", "labelling": "labeling", "modelled": "modeled", "modelling": "modeling",
    "modeller": "modeler", "levelled": "leveled", "levelling": "leveling", "signalled": "signaled",
    "signalling": "signaling", "fuelled": "fueled", "fuelling": "fueling",
    "marshalled": "marshaled", "marshalling": "marshaling", "totalled": "totaled",
    "totalling": "totaling", "channelled": "channeled", "channelling": "channeling",
    "counselled": "counseled", "counselling": "counseling", "counsellor": "counselor",
    "tunnelled": "tunneled", "funnelled": "funneled", "dialled": "dialed", "dialling": "dialing",
    "panelled": "paneled", "panelling": "paneling", "pencilled": "penciled",
    "swivelled": "swiveled", "unravelled": "unraveled", "equalled": "equaled",
    "rivalled": "rivaled", "quarrelled": "quarreled", "shovelled": "shoveled",
    "initialled": "initialed", "jewellery": "jewelry", "woollen": "woolen",
    "enrol": "enroll", "enrols": "enrolls", "enrolment": "enrollment", "enrolments": "enrollments",
    "fulfil": "fulfill", "fulfils": "fulfills", "fulfilment": "fulfillment",
    "instalment": "installment", "instalments": "installments", "skilful": "skillful",
    "skilfully": "skillfully", "wilful": "willful", "distil": "distill",
    # one-off spellings
    "grey": "gray", "greys": "grays", "greyed": "grayed", "greying": "graying", "greyish": "grayish",
    "greyscale": "grayscale", "catalogue": "catalog", "catalogues": "catalogs",
    "catalogued": "cataloged", "dialogue": "dialog", "dialogues": "dialogs",
    "analogue": "analog", "judgement": "judgment", "judgements": "judgments",
    "acknowledgement": "acknowledgment", "acknowledgements": "acknowledgments",
    "ageing": "aging", "practise": "practice", "practised": "practiced", "practising": "practicing",
    "tyre": "tire", "tyres": "tires", "aluminium": "aluminum", "mould": "mold", "mouldy": "moldy",
    "sceptical": "skeptical", "speciality": "specialty", "pyjamas": "pajamas",
    "cosy": "cozy", "draught": "draft", "draughts": "drafts", "artefact": "artifact",
    "artefacts": "artifacts", "enquiry": "inquiry", "enquiries": "inquiries", "enquire": "inquire",
    "focussed": "focused", "focussing": "focusing", "benefitted": "benefited",
    "benefitting": "benefiting", "plough": "plow", "moustache": "mustache",
    "paediatric": "pediatric", "encyclopaedia": "encyclopedia", "anaesthetic": "anesthetic",
    "oestrogen": "estrogen", "sulphur": "sulfur", "matt": "matte", "maths": "math",
    "storey": "story", "storeys": "stories", "kerb": "curb", "towards": "toward",
    "amongst": "among", "whilst": "while", "learnt": "learned",
    "spelt": "spelled", "dreamt": "dreamed", "programme": "program", "programmes": "programs",
    "licence": "license", "licences": "licenses", "licenced": "licensed",
    "cheque": "check", "cheques": "checks",
}

# Swept toward US but never said back in en-GB: the US word has other meanings
# ("program" is software in both; "check" is a verb; "dialog" is a UI word in
# both), or the US form is fine British too.
US_ONLY = {
    "meter", "meters", "program", "programs", "licensed", "check", "checks",
    "dialog", "dialogs", "while", "learned", "spelled", "dreamed", "toward", "among",
    "practice", "practiced", "practicing", "story", "stories", "draft", "drafts", "focused",
    "focusing", "benefited", "benefiting", "matte", "inquire", "inquiry", "inquiries", "mold",
    "curb", "tire", "tires", "aging", "judgment", "judgments", "analog", "plow", "artifact",
    "artifacts", "cataloged",
}


def _words(text: str) -> list[str]:
    return text.split()


def gb_to_us() -> dict[str, str]:
    """Every British form we know, lower case, to its US form."""
    out: dict[str, str] = {}
    for stem in _words(IZE_STEMS):
        for gb, us in IZE_ENDINGS.items():
            out[stem + gb] = stem + us
    for stem in _words(YZE_STEMS):
        for gb, us in YZE_ENDINGS.items():
            out[stem + gb] = stem + us
    for stem in _words(OUR_STEMS):
        for ending in OUR_ENDINGS:
            us_ending = re.sub(r"is(e|ed|es|ing|ation)$", r"iz\1", ending)
            out[stem + "ur" + ending] = stem + "r" + us_ending
            if us_ending != ending:  # colorise: half-British
                out[stem + "r" + ending] = stem + "r" + us_ending
    # "colours" etc. with the British -ise: covered above. Prefixed forms.
    for prefix in PREFIXES:
        for base in ("colour", "coloured", "colours", "honoured", "favourable", "favourably",
                     "organised", "recognised", "recognisable", "authorised", "initialised",
                     "synchronised", "labelled", "cancelled", "serialised", "localised"):
            if base in out:
                out[prefix + base] = prefix + out[base]
    out.update(WORDS)
    # Never a word that is already US (the -our list makes "armor" from "armour", fine;
    # make sure no entry maps a word to itself).
    return {gb: us for gb, us in out.items() if gb != us}


PREFIXES = ("un", "dis", "multi", "water", "off", "tri", "bi", "re", "mis", "de", "non", "self")


def gb_rules() -> dict:
    """The en-GB map as rules, for the browser (frontend/src/core/spelling.js):
    stems and endings rather than every form, so it stays a few kilobytes."""
    our_endings = sorted(sorted({re.sub(r"is(e|ed|es|ing|ation)$", r"iz\1", e) for e in OUR_ENDINGS}), key=len, reverse=True)
    words = {us: gb for gb, us in WORDS.items() if us not in US_ONLY}
    return {
        "about": "US -> British spelling for en-GB. Generated by scripts/us_spelling.py map: edit that, not this.",
        "prefixes": list(PREFIXES),
        "ize": {"stems": IZE_STEMS.split(), "endings": {us: gb for gb, us in IZE_ENDINGS.items()}},
        "yze": {"stems": YZE_STEMS.split(), "endings": {us: gb for gb, us in YZE_ENDINGS.items()}},
        "our": {"stems": OUR_STEMS.split(), "endings": our_endings},
        "words": dict(sorted(words.items())),
    }


def us_to_gb() -> dict[str, str]:
    """The en-GB map: US form to British, only where the US form has one meaning."""
    out: dict[str, str] = {}
    for gb, us in gb_to_us().items():
        if us in US_ONLY:
            continue
        # -ize is fine British (Oxford), but most British readers expect -ise.
        out.setdefault(us, gb)
    return dict(sorted(out.items()))


# --- saying a word the other way ---------------------------------------------

def _case_like(model: str, word: str) -> str:
    if model.isupper() and len(model) > 1:
        return word.upper()
    if model[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def _pattern(before: str = r"\w/.@#$-") -> re.Pattern[str]:
    """A whole word, not part of a name or a path; the map is looked up for it.

    Every word in the map is letters only, so a run of letters standing alone
    is the same match a list of the words would make, at a fraction of the cost
    (one alternation of 2,700 words was a second per 100 KB of source)."""
    return re.compile(r"(?<![" + before + r"])([A-Za-z]+)(?![\w/@=_]|\.\w)")


_TO_US = gb_to_us()
_TO_US_RE = _pattern()  # in code: never after "-" ("hd-grey" is a class)
_TO_US_PROSE_RE = _pattern(r"\w/.@#$")  # in prose: "dark-grey" is words

# Names and titles that keep their own spelling.
KEEP = re.compile(
    r"Open Font Licen[cs]e|SIL Open|Apache Licen[cs]e|Mozilla Public Licen[cs]e|GNU \w+ Public Licen[cs]e"
    r"|Creative Commons|LICENCE|Colour Blind|Licence-Ref"
    r"|Libra Colour|Clara Colour"  # Kobo's product names
)


def to_us(text: str, changes: list[tuple[str, str]] | None = None, prose: bool = False) -> str:
    """`text` with British spellings in US, keeping case. Records (old, new)."""
    keep_spans = [m.span() for m in KEEP.finditer(text)]

    def swap(m: re.Match[str]) -> str:
        word = m.group(0)
        if word.lower() not in _TO_US or any(a <= m.start() < b for a, b in keep_spans):
            return word
        new = _case_like(word, _TO_US[word.lower()])
        if changes is not None:
            changes.append((word, new))
        return new

    return (_TO_US_PROSE_RE if prose else _TO_US_RE).sub(swap, text)


# --- sweeping files -----------------------------------------------------------

FENCE = re.compile(r"^(\s*)(```|~~~)")
INLINE_CODE = re.compile(r"(`+)[^`]*?\1")
LINK_TARGET = re.compile(r"\]\([^)]*\)|<https?://[^>]*>|https?://\S+|\{#[\w-]+\}")
# An indented code block that is a command: its words are the program's.
INDENTED_COMMAND = re.compile(r"^(?: {4,}|\t)(?:\$ |python3? |node |npm |npx |bash |sudo |docker |git |curl |adb |\./|scripts/|tools/)")
HTML_ATTR = re.compile(r"\b(?:href|src|id|class|name)=\"[^\"]*\"")


def sweep_markdown(text: str, changes: list) -> str:
    out = []
    fenced = False
    for line in text.splitlines(keepends=True):
        if FENCE.match(line):
            fenced = not fenced
            out.append(line)
            continue
        if fenced or INDENTED_COMMAND.match(line):
            out.append(line)
            continue
        out.append(_sweep_protected(line, changes, [INLINE_CODE, LINK_TARGET, HTML_ATTR]))
    return "".join(out)


def _sweep_protected(text: str, changes: list, protect: list[re.Pattern[str]], prose: bool = True) -> str:
    spans = sorted(span for p in protect for span in (m.span() for m in p.finditer(text)))
    out, at = [], 0
    for a, b in spans:
        if a < at:
            a = at
            if b <= a:
                continue
        out.append(to_us(text[at:a], changes, prose=prose))
        out.append(text[a:b])
        at = b
    out.append(to_us(text[at:], changes, prose=prose))
    return "".join(out)


def sweep_json_values(text: str, changes: list, path: Path = Path()) -> str:
    """A catalog: values only, never ids. Edits the text in place to keep its layout."""
    data = json.loads(text)

    catalog = "/i18n/" in str(path)

    def value_line(m: re.Match[str]) -> str:
        value = m.group(2)
        # A catalog is all words; any other JSON (fixtures, scripts) only its sentences.
        new = to_us(value, changes, prose=True) if catalog else _prose_literal(value, changes)
        return m.group(1) + new + m.group(3)

    # One `"id": "value"` per line in our catalogs.
    new = re.sub(r'^(\s*"(?:[^"\\]|\\.)*"\s*:\s*")((?:[^"\\]|\\.)*)(",?\s*)$', value_line, text, flags=re.M)
    after = json.loads(new)
    assert type(after) is type(data) and (not isinstance(data, dict) or after.keys() == data.keys())
    return new


def sweep_strings_xml(text: str, changes: list) -> str:
    """Android resources: the text of <string>/<item>, never a name."""
    def body(m: re.Match[str]) -> str:
        return m.group(1) + to_us(m.group(2), changes, prose=True) + m.group(3)

    return re.sub(r"(<(?:string|item)\b[^>]*>)(.*?)(</(?:string|item)>)", body, text, flags=re.S)


# A string literal people read: words with a space, not code.
_PROSE = re.compile(r"[A-Za-z]{2,}[,.]?\s+[A-Za-z]{2,}")
_CODEISH = re.compile(r"^\s*(https?:|/|[.#][\w-]|--)|[{};<>]=|=>|\bvar\(|^[\w.-]+$")


def _prose_literal(body: str, changes: list) -> str:
    if not _PROSE.search(body) or _CODEISH.search(body):
        return body
    # A CSS class list ("hd-card hd-grey") or a selector: every word joined by - or _.
    if all(re.fullmatch(r"[\w-]+", w) and ("-" in w or "_" in w) for w in body.split()):
        return body
    return to_us(body, changes)


# In a comment or a docstring: the words, not `inline code`, a link or a quoted name.
_QUOTED_NAME = re.compile(r"'[\w.-]+'|\"[\w.-]+\"")


# A usage line in a docstring or comment: its words are the program's ("analyse" is a command).
_COMMAND_LINE = re.compile(r"^[\s#/*]*(?:\$ |python3? |node |npm |npx |bash |sudo |docker |git |curl |adb |\./|scripts/|tools/)")


def _comment(text: str, changes: list) -> str:
    return "".join(
        line if _COMMAND_LINE.match(line)
        else _sweep_protected(line, changes, [INLINE_CODE, LINK_TARGET, _QUOTED_NAME], prose=False)
        for line in text.splitlines(keepends=True)
    )


_JS_LITERAL = re.compile(r"""(?P<q>['"])(?P<b>(?:(?!(?P=q))[^\\\n]|\\.)*)(?P=q)|`(?P<t>(?:[^`\\]|\\.)*)`""", re.S)
_JS_COMMENT = re.compile(r"/\*[\s\S]*?\*/|(?<![:'\"`\\])//[^\n]*")
_JSX_TEXT = re.compile(r">([^<>{}\n]*[A-Za-z][^<>{}\n]*)<")


def sweep_js(text: str, changes: list, jsx: bool = False) -> str:
    # Walk the source so comments and literals are told apart.
    out, i = [], 0
    token = re.compile(_JS_COMMENT.pattern + "|" + _JS_LITERAL.pattern, re.S)
    for m in token.finditer(text):
        out.append(_jsx(text[i:m.start()], changes) if jsx else text[i:m.start()])
        whole = m.group(0)
        if whole.startswith(("/*", "//")):
            out.append(_comment(whole, changes))
        elif m.group("t") is not None:
            # Template text between ${…} parts.
            parts = re.split(r"(\$\{(?:[^{}]|\{[^{}]*\})*\})", m.group("t"))
            out.append("`" + "".join(p if p.startswith("${") else _prose_literal(p, changes) for p in parts) + "`")
        else:
            out.append(m.group("q") + _prose_literal(m.group("b"), changes) + m.group("q"))
        i = m.end()
    out.append(_jsx(text[i:], changes) if jsx else text[i:])
    return "".join(out)


def _jsx(code: str, changes: list) -> str:
    return _JSX_TEXT.sub(lambda m: ">" + _prose_literal(m.group(1), changes) + "<", code)


def sweep_python(text: str, changes: list) -> str:
    """Sentence-like string literals; comments and docstrings as words (not their `code`)."""
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    edits = []
    prev = None
    for tok in tokens:
        fstring_start = getattr(tokenize, "FSTRING_START", None)
        if tok.type == tokenize.STRING or (fstring_start and tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1)):
            docstring = tok.type == tokenize.STRING and (prev is None or prev.type in (
                tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.NL, tokenize.ENCODING))
            start = offsets[tok.start[0] - 1] + tok.start[1]
            end = offsets[tok.end[0] - 1] + tok.end[1]
            if docstring:
                src = text[start:end]
                new = _comment(src, changes)
                if new != src:
                    edits.append((start, end, new))
            else:
                src = text[start:end]
                if tok.type == tokenize.STRING:
                    m = re.match(r"(?is)([rbuf]*)('''|\"\"\"|'|\")(.*)\2$", src)
                    if m and "b" not in m.group(1).lower():
                        new = m.group(1) + m.group(2) + _prose_literal(m.group(3), changes) + m.group(2)
                        if new != src:
                            edits.append((start, end, new))
                else:
                    new = _prose_literal(src, changes)
                    if new != src:
                        edits.append((start, end, new))
        if tok.type == tokenize.COMMENT:
            start = offsets[tok.start[0] - 1] + tok.start[1]
            end = offsets[tok.end[0] - 1] + tok.end[1]
            new = _comment(text[start:end], changes)
            if new != text[start:end]:
                edits.append((start, end, new))
        if tok.type not in (tokenize.COMMENT, tokenize.NL):
            prev = tok
    for start, end, new in reversed(edits):
        text = text[:start] + new + text[end:]
    return text


_KT_LITERAL = re.compile(r'"""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"|/\*[\s\S]*?\*/|//[^\n]*')


def sweep_kotlin(text: str, changes: list) -> str:
    def one(m: re.Match[str]) -> str:
        s = m.group(0)
        if s.startswith(("/*", "//")):
            return _comment(s, changes)
        q = '"""' if s.startswith('"""') else '"'
        body = s[len(q):-len(q)]
        parts = re.split(r"(\$\{[^}]*\}|\$\w+)", body)
        return q + "".join(p if p.startswith("$") else _prose_literal(p, changes) for p in parts) + q

    return _KT_LITERAL.sub(one, text)


_YAML_COMMENT = re.compile(r"""(?:^|\s)#.*$""")
_YAML_KEY = re.compile(r"""^(\s*(?:-\s+)?(?:[\w.-]+|"[^"]*"|'[^']*')\s*:)(\s*)(.*)$""")
_YAML_ITEM = re.compile(r"^(\s*-\s+)(.*)$")


#: YAML keys whose values are commands, not words (a workflow's `run:`), and the
#: values that are never words: a flow list or map (`needs: [build, licences]`).
_YAML_CODE_KEYS = re.compile(r"^\s*(?:-\s+)?(?:run|script|command|commands|args|entrypoint|shell|if|with|env)\s*:")


def _yaml_value(value: str, changes: list) -> str:
    """A scalar's words: a quoted one inside its quotes, a plain one whole."""
    if value.lstrip().startswith(("[", "{", "$", "&", "*", "!")):
        return value
    m = re.fullmatch(r"""(["'])(.*)\1(\s*)""", value)
    if m:
        return m.group(1) + _prose_literal(m.group(2), changes) + m.group(1) + m.group(3)
    return _prose_literal(value, changes)


def sweep_yaml(text: str, changes: list) -> str:
    """YAML (the feature registry, the add-on's config): values and comments, never
    keys. A block scalar (`|`, `>`) is words line by line."""
    out = []
    block = None  # the indent a block scalar's lines are deeper than
    code = None  # the indent a command's (or an env map's) lines are deeper than
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        end = line[len(body):]
        indent = len(body) - len(body.lstrip())
        if code is not None:
            if not body.strip() or indent > code:
                out.append(line)
                continue
            code = None
        if block is not None:
            if not body.strip() or indent > block:
                out.append(_prose_literal(body, changes) if _PROSE.search(body) else body)
                out.append(end)
                continue
            block = None
        if _YAML_CODE_KEYS.match(body):
            # Its value, its block and (for env:) its map are commands and names.
            code = indent if not body.lstrip().startswith("-") else indent + 2
            out.append(line)
            continue
        if re.match(r"^\s*[A-Z][A-Z0-9_]*\s*:", body):
            out.append(line)  # an environment variable's value
            continue
        comment = ""
        quoted = re.search(r"""(["']).*\1""", body)
        hit = _YAML_COMMENT.search(body)
        if hit and not (quoted and quoted.start() < hit.start() < quoted.end()):
            body, comment = body[:hit.start()], _comment(body[hit.start():], changes)
        m = _YAML_KEY.match(body) or None
        if m:
            value = m.group(3)
            if value.strip() in ("|", ">", "|-", ">-", "|+", ">+"):
                block = indent if not m.group(1).lstrip().startswith("-") else indent + 2
                body = m.group(1) + m.group(2) + value
            else:
                body = m.group(1) + m.group(2) + _yaml_value(value, changes)
        else:
            item = _YAML_ITEM.match(body)
            if item:
                body = item.group(1) + _yaml_value(item.group(2), changes)
        out.append(body + comment + end)
    return "".join(out)


# A test's own title is for whoever reads the test; leaving it keeps merges small.
_TEST_TITLE = re.compile(r"^(\s*(?:it|describe|test)(?:\.\w+)*\(\s*(['\"`]).*?\2)", re.M)


def sweep_file(path: Path, write: bool) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8")
    titles: list[str] = []
    if re.search(r"\.(test|spec)\.", path.name):
        # Hold test titles aside while the rest is swept.
        def hold(m: re.Match[str]) -> str:
            titles.append(m.group(1))
            return f"\x00{len(titles) - 1}\x00"
        text_in = _TEST_TITLE.sub(hold, text)
    else:
        text_in = text
    changes, new = _sweep_text(path, text_in)
    if titles:
        new = re.sub(r"\x00(\d+)\x00", lambda m: titles[int(m.group(1))], new)
    new = _keep_ignored(text, new, changes)
    if write and new != text:
        path.write_text(new, encoding="utf-8")
    return changes


IGNORE = "us-spelling: ignore"


def _keep_ignored(old: str, new: str, changes: list) -> str:
    """Lines marked IGNORE as they were (the sweep keeps every line where it was)."""
    if IGNORE not in old:
        return new
    before, after = old.splitlines(keepends=True), new.splitlines(keepends=True)
    if len(before) != len(after):
        return new
    for i, line in enumerate(before):
        if IGNORE in line and after[i] != line:
            for pair in zip(re.findall(r"[A-Za-z]+", line), re.findall(r"[A-Za-z]+", after[i]), strict=False):
                if pair[0] != pair[1] and pair in changes:
                    changes.remove(pair)
            after[i] = line
    return "".join(after)


def check_file(path: Path) -> list[str]:
    """`path:line: old -> new` for each line the sweep would change."""
    text = path.read_text(encoding="utf-8")
    new = text
    titles: list[str] = []
    if re.search(r"\.(test|spec)\.", path.name):
        def hold(m: re.Match[str]) -> str:
            titles.append(m.group(1))
            return f"\x00{len(titles) - 1}\x00"
        new = _TEST_TITLE.sub(hold, text)
    _, new = _sweep_text(path, new)
    if titles:
        new = re.sub(r"\x00(\d+)\x00", lambda m: titles[int(m.group(1))], new)
    new = _keep_ignored(text, new, [])
    out = []
    for no, (a, b) in enumerate(zip(text.splitlines(), new.splitlines(), strict=False), 1):
        if a != b:
            words = [f"{x} -> {y}" for x, y in zip(re.findall(r"[A-Za-z]+", a), re.findall(r"[A-Za-z]+", b),
                                                    strict=False) if x != y]
            out.append(f"{path}:{no}: {', '.join(words) or b.strip()[:80]}")
    return out


#: Files that hold British English on purpose: the map itself, what tests it, the
#: en-GB the screens and apps are made to say, and third-party license texts.
EXEMPT = (
    "scripts/us_spelling.py",
    "frontend/src/i18n/spelling-en-GB.json",
    "frontend/src/core/spelling.js",
    "frontend/src/core/spelling.test.js",
    "frontend/src/core/locale.test.js",
    "*/values-en-rGB/*",
    "*/licences.json",
    "THIRD_PARTY_NOTICES.md",
    "LICENSE",
    "NOTICE",
    "licensing/*",
    "CHANGELOG.md",
    "changelog.d/*",
    "*OFL.txt",
    # The license tooling reads and writes `licence` fields (licences.json) and makes
    # THIRD_PARTY_NOTICES.md, which keeps its own words.
    "scripts/third-party-notices.py",
    "tools/licences/*",
    # Recorded MeteoAlarm feeds: the weather services' own words (standalone/eu_alerts.py).
    "backend/tests/fixtures/standalone/meteoalarm_*.json",
)


def exempt(path: Path) -> bool:
    """EXEMPT, and code ported from another project (a "Ported from" header): it keeps
    its upstream's words, so it stays close to what its license notice says it is."""
    from fnmatch import fnmatch  # noqa: PLC0415

    rel = path.resolve().relative_to(ROOT).as_posix() if path.resolve().is_relative_to(ROOT) else path.as_posix()
    if any(fnmatch(rel, pat) for pat in EXEMPT):
        return True
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            return "Ported from " in f.read(2048)
    except OSError:
        return False


def _sweep_text(path: Path, text: str) -> tuple[list[tuple[str, str]], str]:
    changes: list[tuple[str, str]] = []
    name = path.name
    if name.endswith((".md", ".txt")) or path.suffix in (".html",) and "docs" in path.parts:
        new = sweep_markdown(text, changes)
    elif path.suffix == ".json":
        new = sweep_json_values(text, changes, path)
    elif path.suffix == ".xml":
        new = sweep_strings_xml(text, changes)
    elif path.suffix in (".js", ".mjs", ".ts"):
        new = sweep_js(text, changes)
    elif path.suffix in (".tsx", ".jsx", ".html"):
        new = sweep_js(text, changes, jsx=True)
    elif path.suffix == ".py":
        new = sweep_python(text, changes)
    elif path.suffix in (".yaml", ".yml"):
        new = sweep_yaml(text, changes)
    elif path.suffix in (".kt", ".kts"):
        new = sweep_kotlin(text, changes)
    elif path.suffix in (".srt", ".vtt"):
        new = sweep_markdown(text, changes)
    else:
        return [], text
    return changes, new


# --- en-GB from en-US ---------------------------------------------------------

_TO_GB = us_to_gb()
_TO_GB_RE = _pattern()


def to_gb(text: str) -> str:
    def swap(m: re.Match[str]) -> str:
        word = m.group(0)
        return _case_like(word, _TO_GB[word.lower()]) if word.lower() in _TO_GB else word

    return _TO_GB_RE.sub(swap, text)


GB_HEADER = (
    "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
    "<!-- Generated from values/strings.xml by scripts/us_spelling.py android. Do not edit:\n"
    "     change the US English and run it again. -->\n"
)


def android_gb(us_xml: str) -> str:
    """values-en-rGB/strings.xml: every translatable string, in British spelling.

    All of them, not only those that differ: Android lint counts en-GB as a
    translation and fails on a missing string (MissingTranslation). Empty when
    no string differs, so an app with nothing to change has no file at all.
    """
    body = re.sub(r"^<\?xml[^>]*\?>\s*", "", us_xml)
    entries, differs = [], False
    for m in re.finditer(r"(<(string|plurals)\b[^>]*>)(.*?)(</\2>)", body, flags=re.S):
        tag, inner, close = m.group(1), m.group(3), m.group(4)
        if 'translatable="false"' in tag:
            continue
        gb = re.sub(r"(<item\b[^>]*>)(.*?)(</item>)", lambda i: i.group(1) + to_gb(i.group(2)) + i.group(3),
                    inner, flags=re.S) if m.group(2) == "plurals" else to_gb(inner)
        differs = differs or gb != inner
        entries.append(f"    {tag}{gb}{close}\n")
    if not differs:
        return ""  # nothing differs: no en-GB file at all
    return GB_HEADER + "<resources>\n" + "".join(entries) + "</resources>\n"


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "map":
        MAP_FILE.write_text(json.dumps(gb_rules(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{MAP_FILE.relative_to(ROOT)}: {MAP_FILE.stat().st_size} bytes")
        return 0
    if cmd == "android":
        stale = 0
        for res in ANDROID_APPS:
            us = res / "values/strings.xml"
            gb = res / "values-en-rGB/strings.xml"
            want = android_gb(us.read_text(encoding="utf-8"))
            if "--check" in rest:
                have = gb.read_text(encoding="utf-8") if gb.exists() else ""
                if have != want:
                    print(f"stale: {gb.relative_to(ROOT)} (run scripts/us_spelling.py android)")
                    stale += 1
            elif want:
                gb.parent.mkdir(exist_ok=True)
                gb.write_text(want, encoding="utf-8")
                print(gb.relative_to(ROOT))
            elif gb.exists():
                gb.unlink()
        return 1 if stale else 0
    if cmd == "sweep":
        write = "--write" in rest
        paths = [Path(p) for p in rest if not p.startswith("--")]
        total = 0
        for path in paths:
            try:
                changes = sweep_file(path, write)
            except (UnicodeDecodeError, ValueError, SyntaxError, tokenize.TokenError, AssertionError) as exc:
                print(f"skipped {path}: {exc.__class__.__name__}", file=sys.stderr)
                continue
            for old, new in changes:
                print(f"{path}\t{old}\t{new}")
            total += len(changes)
        print(f"{total} changes", file=sys.stderr)
        return 0
    if cmd == "check":
        found = []
        for path in (Path(p) for p in rest if not p.startswith("--")):
            if not path.is_file() or exempt(path):
                continue
            try:
                found += check_file(path)
            except (UnicodeDecodeError, ValueError, SyntaxError, tokenize.TokenError, AssertionError):
                continue
        for line in found:
            print(line)
        if found:
            print(f"{len(found)} line(s) in British spelling: Homeframe is written in US English "
                  "(docs/TRANSLATING.md). Fix them with: python3 scripts/us_spelling.py sweep --write PATH...",
                  file=sys.stderr)
        return 1 if found else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
