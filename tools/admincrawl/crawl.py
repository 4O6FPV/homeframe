"""The admin crawl (ADMIN-UX-PLAN §14.1): every admin route, at phone and desk
widths, light and dark, checked against the plan's craft rules.

    python3 crawl.py <state> <out_dir> [--update-baseline]

`state` is the house the runner set up (tools/admincrawl/house.py): `fresh`
(an account and nothing else), `seeded` (Home Assistant, a board, three
screens), `seeded-rtl` (the seeded house speaking Arabic, the admin's own Arabic
words: a few key pages at the desk and the phone, each checked for `dir="rtl"`
on the document, for anything pushed off the page, and for text that reads in
the wrong order (a sentence the page says in pieces around a value, English
whose number or full stop would move), and `rtl-*.png` screenshots) or `firstrun` (a newcomer: Home Assistant with a realistic house, no
screens, the guide at "What do you have?"; its routes are the guide's steps,
and its gates walk the first ten minutes: the checklist, a room's starter
board, and a screen paired into a room). Run against http://127.0.0.1:8080 (scripts/admin-crawl.sh). The
seeded house also crawls what a screen shows outside a board (SCREEN_STATES:
the no-board page).

Two kinds of check:

- **Gates** fail at once and are never baselined: an uncaught page error, a
  screen whose verdict is wrong for its kind (a browser that checked in must be
  Working), counts that disagree between the band, Home and /api/status, a
  feature problem on the seeded (healthy) house, a fresh Home without its
  "Add your first screen" action, and the board editor's bar at a laptop's
  widths (1280 and 1366) cutting off the board name or the theme.
- **Ratchet rules** (§10.4's [auto] items) are compared with baseline.json: the
  admin as it was when the crawl arrived has debts the phases pay off, so a
  known violation is listed, a NEW one fails, and one that is gone is reported
  so the baseline can shrink (`--update-baseline` rewrites it).

Accessibility is ratchet findings too (tools/uiqa/crawl/a11y.py): axe-core's
WCAG 2.0/2.1 A and AA violations on every route at every view (`a11y-<rule>`,
keyed by axe's target; why each one failed is in `<state>-a11y-why.json`), and
at the desk the keyboard walk (`focus-escape`, `focus-invisible`,
`focus-unreachable`). axe-core missing is a gate failure, never a silent pass.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time
from pathlib import Path

for extra in ("/pylib", "/a11y"):  # the runner may mount playwright here (and the a11y audit)
    if os.path.isdir(extra):
        sys.path.insert(0, extra)

from playwright.sync_api import Page, sync_playwright

# The screens' accessibility audit (tools/uiqa/crawl/a11y.py: axe-core's WCAG A
# and AA rules, and the keyboard walk), mounted beside this file by
# scripts/admin-crawl.sh, or found in the checkout.
try:
    import uiqa_a11y as A11Y
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tools.uiqa.crawl import a11y as A11Y

BASE = "http://127.0.0.1:8080"
HERE = Path(__file__).resolve().parent
BASELINE = HERE / "baseline.json"
USER, PASSWORD = "alex", "demo-password-long-enough"

#: The routes photographed at 1440 and 390 wide, for the report to the lead.
SHOTS = (
    "/home", "/screens", "/screens/panel/hall", "/features", "/rooms", "/household/music",
    "/household/brief", "/household/brief/alex-s-mornings", "/screens/add", "/screens/add/pi",
    "/settings/system", "/screens/panel/kitchen/device",
    "/design/themes", "/design/themes/edit/linen-custom",
    "/design/templates", "/design/templates/import", "/design/templates/share/board/kitchen",
    "/design/gallery", "/design/gallery/harbor", "/people/permissions", "/household/inbox",
    "/household/records",
)

ROUTES = [
    "/home", "/screens", "/screens/add", "/screens/add/pi", "/screens/add/tablet", "/screens/add/tv",
    "/screens/add/browser", "/screens/add/adopt", "/screens/eink", "/screens/health", "/screens/panel/hall",
    "/screens/panel/kitchen/device", "/rooms",
    "/people", "/people/where", "/people/accounts", "/people/permissions",
    "/design", "/design/themes", "/design/themes/edit/linen", "/design/themes/edit/linen-custom",
    "/design/templates", "/design/templates/import", "/design/templates/share/board/kitchen",
    "/design/templates/share/template/calm-evenings", "/design/templates/share/theme/linen-custom",
    "/design/gallery", "/design/gallery/kitchen-counter", "/design/gallery/harbor",
    "/design/look", "/design/pictures", "/design/screensavers",
    "/household", "/household/brief", "/household/brief/alex-s-mornings", "/household/music", "/household/alarms", "/household/chores", "/household/seasons", "/household/inbox",
    "/features", "/automations", "/automations/rules",
    "/settings", "/settings/network", "/settings/backup", "/settings/system", "/settings/activity", "/settings/advanced",
    "/settings/integrations", "/settings/services",
    "/settings/guide", "/settings/sources", "/household/countdowns", "/household/records", "/account",
]
#: The first-run crawl: the guide at each of its steps (`<route>@<step>` puts the
#: guide there first), then the pages a newcomer goes to next.
FIRSTRUN_ROUTES = [
    "/settings/guide@have", "/settings/guide@frigate", "/settings/guide@screen", "/settings/guide@done",
    "/home", "/rooms", "/screens/add", "/features",
]
#: The first run with no Home Assistant (docs/STANDALONE.md): the guide's own
#: steps for it, then the pages that house uses.
SOLO_ROUTES = [
    "/settings/guide@ha", "/settings/guide@have", "/settings/guide@sources", "/settings/guide@screen",
    "/settings/guide@done", "/home", "/features", "/settings/sources", "/household/countdowns", "/people",
    "/design/pictures",
]
#: The right-to-left crawl's screenshots (`rtl-<name>-<width>-<scheme>.png`):
#: Home, Design → Look with its language section, the Boards list, Screens.
RTL_SHOTS = {"/home": "home", "/design/look": "design-look", "/design": "boards", "/screens": "screens"}
#: The states crawled right to left (house.py `rtl` sets the house's language to Arabic).
RTL_STATES = {"seeded-rtl"}
#: What the right-to-left crawl opens, in the admin's real Arabic: a few pages that
#: between them hold the shell, a list, a form, a board editor's list and the
#: language picker, and only at the desk and the phone (its run time stays small:
#: the seeded crawl already covers every route and every view).
RTL_ROUTES = ["/home", "/screens", "/design", "/design/look", "/people", "/household/brief", "/settings/sources"]
RTL_VIEWS = [(1440, 900, "light"), (390, 844, "light")]
SOLO_SHOTS = {"/settings/guide@ha", "/settings/guide@sources", "/home", "/features", "/settings/sources"}
FIRSTRUN_SHOTS = {"/settings/guide@have", "/settings/guide@screen", "/settings/guide@done", "/home", "/rooms"}

# (width, height, scheme): the phone and the desk in each theme, and the narrowest phone.
VIEWS = [(1440, 900, "light"), (390, 844, "light"), (768, 1024, "dark"), (320, 640, "dark")]

# Runs in the page. Returns [rule, detail] pairs. Text under [data-advanced] or
# [data-diagnostics] is exempt from the words and internals rules: that is where
# internals are meant to live (§2.4).
CHECKS_JS = r"""
(phone) => {
  const out = [];
  const exempt = (el) => !!el.closest('[data-advanced], [data-diagnostics], .dev, svg');
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity !== 0;
  };
  // Visible text, node by node.
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const texts = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const t = n.textContent.replace(/\s+/g, ' ').trim();
    if (!t || !n.parentElement || !visible(n.parentElement)) continue;
    if (n.parentElement.closest('script, style, noscript')) continue;
    texts.push([t, n.parentElement]);
  }
  const words = [
    [/\b(seamless(ly)?|powerful|effortless(ly)?|unlock|simply|just)\b/i, 'banned-word'],
    [/!(?!=)/, 'exclamation'],
    [/\bpanels?\b|\bdashboards?\b/i, 'glossary-panel-dashboard'],
    [/\bkiosk\b(?<!fully kiosk)/i, 'glossary-kiosk'],
    [/\bHA\b/, 'glossary-HA'],
  ];
  const internals = [
    [/\b(GET|POST|PUT|PATCH|DELETE) \/api\//, 'internal-http'],
    [/\bHOMEFRAME_[A-Z_]{3,}\b/, 'internal-env'],
    [/\b(binary_sensor|sensor|light|switch|calendar|media_player|person|camera|input_boolean|input_select|script|automation)\.[a-z0-9_]+\b/, 'internal-entity-id'],
  ];
  for (const [t, el] of texts) {
    if (exempt(el)) continue;
    const short = t.slice(0, 60);
    // Product names (Fully Kiosk, Kiosk Satellite) are not the word "kiosk".
    const named = t.replace(/kiosk satellite/gi, '');
    for (const [re, rule] of words) {
      const said = rule === 'glossary-kiosk' ? named : t;
      if (re.test(said) && !(rule === 'glossary-kiosk' && /fully kiosk/i.test(t))) out.push([rule, short]);
    }
    for (const [re, rule] of internals) if (re.test(t)) out.push([rule, short]);
    // An id shown raw. Not the server's own address where the page tells the
    // person to type it on a new screen (ServerAddress.tsx): that is the content.
    if (el.closest('code, .hda-id') && !el.closest('[data-server-address]') && /^[a-z0-9][a-z0-9_.:-]{2,}$/.test(t)) out.push(['raw-id', short]);
  }
  // Placeholders that look like data.
  document.querySelectorAll('input[placeholder], textarea[placeholder]').forEach((el) => {
    if (exempt(el)) return;
    const p = el.getAttribute('placeholder');
    if (/\b[a-z_]+\.[a-z0-9_]+\b/.test(p) || /\b\d{1,3}(\.\d{1,3}){3}\b/.test(p)) out.push(['data-like-placeholder', p.slice(0, 60)]);
  });
  // Controls: a name, a real verb, a target.
  const controls = document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=checkbox], [role=radio], [role=tab]');
  controls.forEach((el) => {
    if (!visible(el) || el.closest('.dev')) return;
    const label = (el.getAttribute('aria-label') || el.textContent || el.getAttribute('title') || '').trim();
    const labelled = label || el.labels?.length || el.getAttribute('aria-labelledby') || el.getAttribute('placeholder');
    if (!labelled) out.push(['no-accessible-name', el.outerHTML.slice(0, 60)]);
    if ((el.tagName === 'BUTTON' || el.getAttribute('role') === 'button') && /^(submit|ok|yes|no)$/i.test(label)) out.push(['vague-button', label]);
    if (phone) {
      const r = el.getBoundingClientRect();
      const inline = el.tagName === 'A' && getComputedStyle(el).display === 'inline';
      if (!inline && r.height < 44 && el.type !== 'checkbox' && el.type !== 'radio') out.push(['small-target', `${el.tagName.toLowerCase()} "${label.slice(0, 30)}"`]);
    }
  });
  // Lists that are empty and say so with no way forward (P0-8).
  // `data-nothing-to-do` marks a sentence that reports, not a list to fill
  // ("Nothing needs attention"): the component had to say so on purpose.
  document.querySelectorAll('.hda-empty:not([data-nothing-to-do])').forEach((el) => {
    if (visible(el) && !el.closest('[data-empty-state]')) out.push(['empty-without-action', el.textContent.trim().slice(0, 60)]);
  });
  document.querySelectorAll('[data-empty-state]').forEach((el) => {
    if (visible(el) && !el.querySelector('a[href], button')) out.push(['empty-state-no-action', el.textContent.trim().slice(0, 60)]);
  });
  // Headings: no level skipped.
  let last = 0;
  document.querySelectorAll('h1, h2, h3, h4').forEach((h) => {
    if (!visible(h)) return;
    const level = +h.tagName[1];
    if (last && level > last + 1) out.push(['heading-skip', `h${last}→h${level} "${h.textContent.trim().slice(0, 40)}"`]);
    last = level;
  });
  if (document.documentElement.scrollWidth > innerWidth + 1) out.push(['horizontal-overflow', `${document.documentElement.scrollWidth}>${innerWidth}`]);
  return out;
}
"""


# Runs in the page, right to left only. Returns [rule, detail] pairs (ratchet
# findings like CHECKS_JS's): the body wider than its box, and anything pushed
# past either edge of the page. Right to left, what spills off the start side
# (the left) cannot be scrolled to at all, so the document-wide scrollWidth
# check above never sees it. Inside a box that clips or scrolls (a table's
# wrap, a device frame) is that box's business, not the page's.
RTL_JS = r"""
() => {
  const out = [];
  const html = document.documentElement;
  const body = document.body;
  if (body.scrollWidth > body.clientWidth + 1) out.push(['rtl-body-overflow', `${body.scrollWidth}>${body.clientWidth}`]);
  const W = html.clientWidth;
  const clipped = (el) => {
    for (let p = el.parentElement; p && p !== body && p !== html; p = p.parentElement) {
      if (getComputedStyle(p).overflowX !== 'visible') return true;
    }
    return false;
  };
  const reported = new Set();
  for (const el of body.querySelectorAll('*')) {
    if (el.parentElement && reported.has(el.parentElement)) { reported.add(el); continue; }
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;
    if (r.left >= -1 && r.right <= W + 1) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    if (clipped(el)) continue;
    reported.add(el);
    const cls = typeof el.className === 'string' ? el.className.trim().split(/\s+/).filter((c) => c.startsWith('hda-')).slice(0, 2) : [];
    const side = r.left < -1 ? 'start' : 'end';
    out.push(['rtl-off-page', `${el.tagName.toLowerCase()}${cls.map((c) => '.' + c).join('')} past the ${side} edge`]);
  }
  return out;
}
"""

# Runs in the page, right to left only. Text that reads in the wrong order:
#
# - `rtl-split-sentence`: an element whose sentence is said in pieces around a
#   value (two or more text pieces with words in one element), so
#   the translator cannot order them and the bidi algorithm puts the pieces
#   where the language does not. A sentence is one translated message with a
#   placeholder (`t('key', { name })`).
# - `rtl-english-edge`: English with no Arabic in it that starts or ends with a
#   number, a sign or a full stop and carries no direction marks: on a right to
#   left line its number or its full stop lands at the wrong end. (An isolated
#   one, a name a person typed, a token and code are fine.)
RTL_TEXT_JS = r"""
() => {
  const out = [];
  const SKIP = 'script,style,textarea,title,noscript,code,pre,kbd,samp,svg,bdi,[dir=auto],[dir=ltr],[contenteditable]:not([contenteditable="false"]),[data-advanced],[data-diagnostics],.dev';
  const ARABIC = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]/;
  const LATIN = /[A-Za-z]/;
  const MARKS = /[\u200E\u200F\u202A-\u202E\u2066-\u2069]/;
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const words = (text) => /[\p{L}]{2,}/u.test(text);
  const clip = (text) => text.replace(/\s+/g, ' ').trim().slice(0, 40);
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest(SKIP) || !shown(el)) continue;
    const kids = [...el.childNodes];
    const pieces = kids.filter((n) => n.nodeType === 3 && n.nodeValue.trim());
    // Words in two or more pieces of text: "Pick a board for ", "Kitchen", " to see it here."
    const wordy = pieces.filter((n) => words(n.nodeValue));
    const split = wordy.length >= 2;
    if (split) {
      const text = pieces.map((n) => n.nodeValue).join('|');
      if (ARABIC.test(text) || LATIN.test(text)) out.push(['rtl-split-sentence', `${el.tagName.toLowerCase()} "${clip(text)}"`]);
      continue;
    }
    if (pieces.length === 1 && kids.length === 1) {
      const text = pieces[0].nodeValue.trim();
      if (!LATIN.test(text) || ARABIC.test(text) || MARKS.test(text)) continue;
      if (!/^[^A-Za-z]|[^A-Za-z]$/.test(text)) continue;
      out.push(['rtl-english-edge', `${el.tagName.toLowerCase()} "${clip(text)}"`]);
    }
  }
  return out;
}
"""

#: Arabic-Indic digits (and the Persian ones) as ASCII: a house speaking Arabic
#: writes its counts in its own digits, and the gates compare numbers.
LATIN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def latin(text: str) -> str:
    """Western digits, and no direction marks (the right-to-left pseudo-locale wraps every sentence in them)."""
    return re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text.translate(LATIN_DIGITS))


#: Each a11y finding's reason as axe gave it (written to <state>-a11y-why.json).
A11Y_WHY: dict[str, str] = {}

#: What the admin's audit judges: the whole page (no top layer to pick).
A11Y_ROOT = "document.querySelector('[role=dialog][aria-modal=true]') || document.body"


def inject_over_devtools(page: Page, src: str) -> None:
    """axe-core into the page as DevTools evaluates it: outside the page's CSP."""
    cdp = page.context.new_cdp_session(page)
    try:
        cdp.send("Runtime.evaluate", {"expression": src})
    finally:
        cdp.detach()


def a11y_findings(page: Page, axe: str | None, keyboard: bool) -> list[tuple[str, str]]:
    """axe's WCAG A/AA violations ([a11y-<rule>, target]) and, with `keyboard`,
    the Tab walk's (focus-invisible, focus-unreachable): ratchet findings."""
    # Every node (no cap): a fixed one must not let an unseen one into the list.
    # Past fields: a desk has a real keyboard, so a field is a stop like any
    # other (on a screen it brings up the on-screen keys, which is why the
    # screens' walk stops there).
    res = A11Y.audit(page.evaluate, lambda: page.keyboard.press("Tab"), axe,
                     lambda src: inject_over_devtools(page, src), root=f"({A11Y_ROOT})", keyboard=keyboard, cap=1000,
                     past_fields=True)
    out: list[tuple[str, str]] = []
    for rule, _impact, _n, nodes in res.get("axe") or []:
        # Keyed by what the node is (tag, class, role, name), not axe's selector,
        # which moves when an unrelated node with its class appears.
        for _target, why, key in nodes:
            out.append((f"a11y-{rule}", key))
            # The why (a contrast's two colors and its ratio), for the report beside the findings.
            A11Y_WHY.setdefault(f"a11y-{rule}|{normalise(key)}", why)
    focus = res.get("focus") or {}
    for stop in focus.get("stops") or []:
        if not stop["inside"]:
            out.append(("focus-escape", f"{stop['cls']} {stop['label']}"))
        elif not stop["shown"]:
            out.append(("focus-invisible", f"{stop['cls']} {stop['label']}"))
    for cls, label in focus.get("unreachable") or []:
        out.append(("focus-unreachable", f"{cls} {label}"))
    if focus.get("unreachable"):
        A11Y_WHY.setdefault(f"focus-walk|{page.url.split('#')[-1]}",
                            f"ended {focus['end']} after {len(focus['stops'])} stops, the last "
                            f"{[(x['cls'], x['label'], x['field']) for x in focus['stops'][-6:]]}"[:600])
    return out


def normalise(detail: str) -> str:
    """A finding's key must not move with the clock or a count: digits fold to
    '#', so "Last seen 9:40" and "3 of 4" stay one finding across runs; and
    React's generated ids (`#_r_1f_`) in an axe target fold to `#id`."""
    # Direction marks (the right-to-left pseudo-locale's, an isolated name's)
    # are not part of what a finding says.
    detail = re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", detail)
    return re.sub(r"\d+", "#", re.sub(r"#_r_[\w#]*_", "#id", detail))


CSRF: dict[str, str] = {}


def login(page: Page) -> None:
    r = page.request.post(f"{BASE}/api/auth/login", data={"username": USER, "password": PASSWORD})
    if not r.ok:
        raise SystemExit(f"admincrawl: could not sign in ({r.status})")
    CSRF["X-CSRF-Token"] = r.json()["csrf_token"]


#: How long a route may take to read what it shows (open_route), and how long
#: the network must have been quiet before its words are read.
LOADED_S = 15
QUIET_S = 0.3
_INFLIGHT: dict[int, dict] = {}
#: A page still reading: a placeholder that says so, or a region marked busy.
STILL_LOADING_JS = r"""(() => {
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  if ([...document.querySelectorAll('[aria-busy="true"]')].some(shown)) return true;
  return [...document.querySelectorAll('.hda-empty')].some((el) => shown(el)
    && /^\W*(Loading|Reading|Checking|Looking|Working out)\b/.test(el.textContent.trim()));
})()"""


def open_route(page: Page, route: str, query: str = "") -> None:
    route, _, step = route.partition("@")
    if step:
        page.request.put(f"{BASE}/api/setup/progress", data={"current_step": step}, headers=CSRF)
    inflight = _requests(page)
    page.goto(f"{BASE}/admin{query}#{route}")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)
    wait_loaded(page, inflight)


def _requests(page: Page) -> dict:
    """The page's requests still out (counted once per page, from its first route)."""
    if id(page) not in _INFLIGHT:
        inflight = _INFLIGHT[id(page)] = {"n": 0, "quiet": time.monotonic()}

        # A socket stays open by design: not a request still out.
        def counted(request) -> bool:
            return request.resource_type not in ("websocket", "eventsource")

        def start(request) -> None:
            if counted(request):
                inflight["n"] += 1

        def done(request) -> None:
            if counted(request):
                inflight["n"] = max(0, inflight["n"] - 1)
                inflight["quiet"] = time.monotonic()
        page.on("request", start)
        page.on("requestfinished", done)
        page.on("requestfailed", done)
    return _INFLIGHT[id(page)]


def wait_loaded(page: Page, inflight: dict) -> None:
    """Until the route has loaded what it shows, LOADED_S at most: no request out
    for QUIET_S and no placeholder saying it is still reading.

    The admin is one page: a route after the first is a change of the hash, so
    the network-idle state is the first route's and returns at once, and a page
    still reading was judged as it loaded: "/design/look: Loading…" (seeded-rtl)
    and "/people/accounts: Loading…" (standalone) as empty lists with no action,
    on a busy runner (issue 94). Any route, not a list of them. One still loading
    after LOADED_S is judged as it is (a page that never loads is a finding)."""
    deadline = time.monotonic() + LOADED_S
    while time.monotonic() < deadline:
        quiet = inflight["n"] == 0 and time.monotonic() - inflight["quiet"] >= QUIET_S
        if quiet and not page.evaluate(STILL_LOADING_JS):
            return
        page.wait_for_timeout(100)


def gates(page: Page, state: str) -> list[str]:
    """The checks that are never baselined."""
    failures: list[str] = []
    status = page.request.get(f"{BASE}/api/status").json()
    counts = status["counts"]
    open_route(page, "/home")
    body = latin(page.inner_text("body"))
    if state == "firstrun-solo":
        try:
            return solo_gates(page)
        except Exception as error:  # noqa: BLE001 - a step that could not be done is a failure
            page.screenshot(path=str(OUT_DIR[0] / "firstrun-solo-gate-error-1440-light.png"), full_page=True)
            return [f"firstrun-solo: the walk stopped: {str(error).splitlines()[0][:200]}"]
    if state == "firstrun":
        try:
            return firstrun_gates(page)
        except Exception as error:  # noqa: BLE001 - a step that could not be done is a failure
            page.screenshot(path=str(OUT_DIR[0] / "firstrun-gate-error-1440-light.png"), full_page=True)
            return [f"firstrun: the walk stopped: {str(error).splitlines()[0][:200]}"]
    if state == "fresh":
        empty = page.locator("[data-empty-state]")
        if empty.count() == 0 or empty.first.locator("a[href], button").count() == 0:
            failures.append("health: a fresh Home has no 'Add your first screen' action")
        return failures
    if state == "standalone":
        # A house without Home Assistant: what needs it is hidden, and listed
        # once, on the "More with Home Assistant" card (docs/STANDALONE.md).
        if "More with Home Assistant" not in body:
            failures.append("standalone: Home has no 'More with Home Assistant' card")
        catalog = page.request.get(f"{BASE}/api/features").json()
        if catalog.get("mode") != "standalone":
            failures.append(f"standalone: /api/features says mode {catalog.get('mode')!r}")
        open_route(page, "/features")
        listed = page.locator("li.hda-feature").all_inner_texts()
        hidden = [f["name"] for f in catalog["features"] if f.get("standalone") == "no"]
        for name in hidden:
            if any(text.startswith(name + "\n") or text == name for text in listed):
                failures.append(f"standalone: Features lists {name!r}, which needs Home Assistant")
        if "Home Assistant isn" in page.inner_text("body"):
            failures.append("standalone: the admin says Home Assistant is down in a house without it")
        return failures
    # Health truth: a browser screen that checked in is Working, everywhere.
    hall = next((s for s in status["screens"] if s["id"] == "hall"), None)
    if not hall or hall["status"]["word"] != "Working":
        failures.append(f"health: the browser screen reads {hall and hall['status']['word']!r} in /api/status, not Working")
    main_text = latin(page.inner_text("main")) if page.locator("main").count() else body
    if "Hall screen" in main_text:
        failures.append("health: the working browser screen is listed on Home as needing attention")
    # Feature truth: a healthy house (every screen answering, nothing broken)
    # has no feature problems. A dependency that cannot be checked from inside
    # the server (a proxy, HTTPS) or an older agent must never read as one.
    attention = page.request.get(f"{BASE}/api/features").json()["attention"]
    for item in attention:
        failures.append(f"features: the healthy house shows a problem: {item['text']} ({item.get('dependency')})")
    if "can’t work right now" in main_text or "can't work right now" in main_text or "has stopped:" in main_text:
        failures.append("features: Home lists a feature problem on the healthy house")
    # Integrations truth (#132): nothing the screens rely on is broken here.
    broken = page.request.get(f"{BASE}/api/integrations").json()["broken_on_screens"]
    if broken:
        failures.append(f"integrations: the healthy house has broken integrations: {broken}")
    # Counts agree: Home's facts and the band say what /api/status says.
    want = f"{counts['working']} of {counts['total']} screen"
    if want not in body:
        failures.append(f"counts: Home does not say '{want}…' (status says {counts})")
    if counts["attention"]:
        band = f"{counts['attention']} of {counts['total']} screen"
        if band not in body:
            failures.append(f"counts: the band does not say '{band}…'")
    open_route(page, "/screens")
    row = page.locator("tr", has_text="Hall screen").first
    if row.count() == 0 or "Working" not in row.inner_text():
        failures.append("health: the Screens list does not say the browser screen is Working")
    if state == "seeded":
        try:
            failures += editor_bar_gates(page)
        except Exception as error:  # noqa: BLE001 - a step that could not be done is a failure
            failures.append(f"editor-bar: the walk stopped: {str(error).splitlines()[0][:200]}")
        try:
            failures += arrange_gates(page)
        except Exception as error:  # noqa: BLE001 - a step that could not be done is a failure
            failures.append(f"arrange: the walk stopped: {str(error).splitlines()[0][:200]}")
    return failures


#: A laptop's widths (#149): the board editor's bar is one row, and at these its
#: board name and its theme were cut off.
LAPTOP_WIDTHS = ((1280, 800), (1366, 768))

# Runs in the board editor. Returns what is wrong with its bar, as sentences:
# the board name and the theme are on the page, inside every box that clips
# them and clear of a fading edge; each shows its words whole, or ends them in
# an ellipsis and says them in its title; no two controls of the bar overlap.
EDITOR_BAR_JS = r"""
() => {
  const out = [];
  const name = document.querySelector('input[aria-label="Board name"]');
  const theme = document.querySelector('select[aria-label="Theme"]');
  const bar = name?.closest('header');
  if (!bar || !name || !theme) return ['the bar, its board name or its theme is not there'];
  const W = document.documentElement.clientWidth;
  const measure = document.createElement('canvas').getContext('2d');
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const [what, el, words] of [['the board name', name, name.value], ['the theme', theme, theme.selectedOptions[0]?.textContent ?? '']]) {
    const r = el.getBoundingClientRect();
    if (!shown(el)) { out.push(`${what} is not shown`); continue; }
    if (r.left < -0.5 || r.right > W + 0.5) out.push(`${what} is past the edge of the page`);
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const cs = getComputedStyle(p);
      const box = p.getBoundingClientRect();
      if (cs.overflowX !== 'visible' && (r.left < box.left - 0.5 || r.right > box.right + 0.5)) out.push(`${what} is cut off by the box it is in`);
      const mask = cs.maskImage || cs.webkitMaskImage;
      if (mask && mask !== 'none' && r.right > box.right - 22) out.push(`${what} is under a fading edge`);
    }
    const cs = getComputedStyle(el);
    measure.font = cs.font;
    const room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    if (measure.measureText(words).width > room + 1) {
      if (cs.textOverflow !== 'ellipsis') out.push(`${what} is cut off with no ellipsis`);
      if (!(el.getAttribute('title') || '').includes(words.trim())) out.push(`${what} is shortened and its title does not say it whole`);
    }
  }
  const controls = [...bar.querySelectorAll('button, input, select')].filter(shown);
  for (let i = 0; i < controls.length; i += 1) {
    for (let j = i + 1; j < controls.length; j += 1) {
      const a = controls[i].getBoundingClientRect();
      const b = controls[j].getBoundingClientRect();
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) {
        const said = (el) => (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 24);
        out.push(`"${said(controls[i])}" and "${said(controls[j])}" overlap`);
      }
    }
  }
  if (document.documentElement.scrollWidth > innerWidth + 1) out.push('the page is wider than the window');
  return out;
}
"""


def editor_bar_gates(page: Page) -> list[str]:
    """The board editor's bar at a laptop's widths: the board name and the theme
    are whole, or shortened with an ellipsis and a title; nothing overlaps."""
    failures: list[str] = []
    before = page.viewport_size
    # Boards → the kitchen's board: its name is the way in (its Open button too).
    open_route(page, "/design")
    way_in = page.get_by_role("button", name="Kitchen board", exact=True)
    if way_in.count() == 0:
        way_in = page.get_by_role("button", name="Open", exact=True)
    way_in.first.click(timeout=10000)
    page.locator('input[aria-label="Board name"]').wait_for(timeout=10000)
    for width, height in LAPTOP_WIDTHS:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(400)
        for said in page.evaluate(EDITOR_BAR_JS):
            failures.append(f"editor-bar: at {width} wide, {said}")
        page.screenshot(path=str(OUT_DIR[0] / f"seeded-board-editor-{width}-light.png"))
    if before:
        page.set_viewport_size(before)
    return failures


#: Arrange mode (#182) is crawled at a laptop's widths and a phone's.
ARRANGE_WIDTHS = ((1366, 768), (1280, 800), (390, 844))

# Runs in Arrange mode. Returns what is wrong with its list, as sentences: the page
# is no wider than the window, the list is there with a row for each tile, and each
# row's controls are on the page and do not overlap one another.
ARRANGE_JS = r"""
() => {
  const out = [];
  const list = document.querySelector('ol[aria-label="Tiles, in the order the screens show them"]');
  if (!list) return ['the tile list is not there'];
  const W = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > W + 1) out.push('the page is wider than the window');
  const rows = [...list.children];
  if (!rows.length) out.push('the tile list has no rows');
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const said = (el) => (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 24);
  rows.forEach((row, n) => {
    const controls = [...row.querySelectorAll('button, input, select')].filter(shown);
    for (const c of controls) {
      const r = c.getBoundingClientRect();
      if (r.left < -0.5 || r.right > W + 0.5) out.push(`row ${n + 1}: "${said(c)}" is past the edge of the page`);
    }
    for (let i = 0; i < controls.length; i += 1) {
      for (let j = i + 1; j < controls.length; j += 1) {
        const a = controls[i].getBoundingClientRect();
        const b = controls[j].getBoundingClientRect();
        if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) {
          out.push(`row ${n + 1}: "${said(controls[i])}" and "${said(controls[j])}" overlap`);
        }
      }
    }
  });
  return out;
}
"""


def arrange_gates(page: Page) -> list[str]:
    """Arrange mode of the board editor the page is in, at laptop and phone widths (#182): it
    opens, lists the tiles, and lays them out inside the window."""
    failures: list[str] = []
    before = page.viewport_size
    # Already in the board editor (editor_bar_gates opened it).
    page.locator('input[aria-label="Board name"]').wait_for(timeout=10000)
    mode = page.get_by_role("button", name="Arrange tiles", exact=True)
    if mode.count() == 0:
        return ["arrange: the editor has no Arrange tiles choice"]
    mode.first.scroll_into_view_if_needed(timeout=10000)
    mode.first.click(timeout=10000)
    page.locator('ol[aria-label="Tiles, in the order the screens show them"]').wait_for(timeout=10000)
    for width, height in ARRANGE_WIDTHS:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(400)
        for said in page.evaluate(ARRANGE_JS):
            failures.append(f"arrange: at {width} wide, {said}")
        page.screenshot(path=str(OUT_DIR[0] / f"seeded-board-arrange-{width}-light.png"))
    if before:
        page.set_viewport_size(before)
    return failures


def firstrun_gates(page: Page) -> list[str]:
    """A stranger's first ten minutes, walked: what Home Assistant has is found
    and ticked, a room's starter board is shown before it is made and then
    used, and a screen paired by its code into a room comes up on that room's
    starter board. Screenshots of each step go beside the findings."""
    failures: list[str] = []
    out = OUT_DIR[0]
    have = page.request.get(f"{BASE}/api/setup/have").json()
    found = {i["id"] for i in have["items"] if i["detected"]}
    for want in ("cameras", "plex", "music", "calendars", "tvs"):
        if want not in found:
            failures.append(f"firstrun: 'What do you have?' did not find {want} in Home Assistant")
    open_route(page, "/settings/guide@have")
    box = page.get_by_role("checkbox", name=re.compile("Cameras with Frigate"))
    if box.count() == 0 or not box.first.is_checked():
        failures.append("firstrun: the cameras Home Assistant has are not ticked on 'What do you have?'")
    # Next saves the answers and goes to the first connection asked (Frigate).
    page.get_by_role("button", name="Next").click()
    page.wait_for_timeout(1200)
    if "Frigate" not in page.inner_text("h3[tabindex]"):
        failures.append(f"firstrun: Next on 'What do you have?' went to {page.inner_text('h3[tabindex]')!r}, not Frigate")
    on = {f["id"] for f in page.request.get(f"{BASE}/api/features").json()["features"] if f["enabled"]}
    for want in ("cameras", "watch_on_tv", "music", "calendar", "weather", "tv_app"):
        if want not in on:
            failures.append(f"firstrun: the starter set did not turn on {want}")
    # Rooms: the kitchen's starter board, previewed, then used.
    open_route(page, "/rooms")
    with contextlib.suppress(Exception):  # said below when it never comes
        page.get_by_role("button", name="Starter board").first.wait_for(timeout=10000)
    # A room's name is an input (renamed in place): its row is the nearest
    # ancestor of a "Starter board" button that holds the input saying Kitchen.
    opened = page.evaluate("""() => {
      for (const button of document.querySelectorAll('button')) {
        if (button.textContent.trim() !== 'Starter board') continue;
        for (let el = button.parentElement; el; el = el.parentElement) {
          const named = [...el.querySelectorAll('input')].some((i) => i.value === 'Kitchen');
          if (!named) continue;
          if (el.querySelectorAll('input').length > 3) break;
          button.click();
          return true;
        }
      }
      return false;
    }""")
    if not opened:
        failures.append("firstrun: Rooms offers no starter board for the kitchen")
    else:
        use = page.get_by_role("button", name="Use this board")
        try:
            use.first.wait_for(timeout=8000)
        except Exception:  # noqa: BLE001 - said as a gate failure
            failures.append("firstrun: the kitchen's starter board never showed")
        else:
            page.screenshot(path=str(out / "firstrun-rooms-starter-1440-light.png"), full_page=True)
            use.first.click()
            page.wait_for_timeout(1500)
            if "screens now show this board" not in page.inner_text("body"):
                failures.append("firstrun: Use this board did not say the kitchen's screens show it")
    rooms = {r["id"]: r for r in page.request.get(f"{BASE}/api/rooms").json()["rooms"]}
    if not (rooms.get("kitchen") or {}).get("board_id"):
        failures.append("firstrun: the kitchen has no board after Use this board")
    # A screen paired by its code into the living room: the starter shown, then made.
    device = page.context.browser.new_context()
    try:
        code = device.request.post(f"{BASE}/api/pair/start", data={"kind": "browser", "label": "Living room tablet"}).json().get("code", "")
    finally:
        device.close()
    if not code:
        failures.append("firstrun: no pairing code to type")
        return failures
    open_route(page, "/screens/add")
    page.get_by_placeholder("ACD-3FG").fill(code)
    page.get_by_role("button", name="Find the screen").click()
    page.get_by_placeholder("Hall screen").wait_for(timeout=8000)
    page.get_by_placeholder("Hall screen").fill("Living room screen")
    page.get_by_role("combobox", name=re.compile("Room")).select_option(label="Living Room")
    try:
        page.get_by_role("button", name="Use this board").first.wait_for(timeout=8000)
    except Exception:  # noqa: BLE001
        failures.append("firstrun: pairing into the living room showed no starter board")
        return failures
    page.screenshot(path=str(out / "firstrun-pair-starter-1440-light.png"), full_page=True)
    page.get_by_role("button", name="Pair").click()
    page.wait_for_timeout(2500)
    panels = page.request.get(f"{BASE}/api/panels").json()["panels"]
    paired = next((p for p in panels if p["name"] == "Living room screen"), None)
    if paired is None:
        failures.append("firstrun: the screen was not paired")
    elif (paired.get("board") or {}).get("board_id") != "livingroom-window":
        failures.append(f"firstrun: the paired screen shows {paired.get('board')}, not the living room's starter")
    return failures


def solo_gates(page: Page) -> list[str]:
    """A newcomer with no Home Assistant, walked: the guide asks, No says what
    is lost and needs no connection, Rooms and People (Home Assistant's) are
    passed over for Calendars & weather, the admin hides what needs Home
    Assistant behind one card, and a screen paired with no room comes up on the
    house board built from Homeframe's own weather, calendars and list."""
    failures: list[str] = []
    out = OUT_DIR[0]
    page.request.put(f"{BASE}/api/standalone/mode", data={"mode": "full"}, headers=CSRF)
    open_route(page, "/settings/guide@ha")
    next_button = page.get_by_role("button", name="Next")
    if next_button.is_enabled():
        failures.append("firstrun-solo: Next was open at Home Assistant before anything was answered")
    page.get_by_role("button", name="No, not yet").click()
    page.wait_for_timeout(800)
    body = page.inner_text("main") if page.locator("main").count() else page.inner_text("body")
    if "does a lot less" not in body:
        failures.append("firstrun-solo: No did not say what is lost without Home Assistant")
    page.screenshot(path=str(out / "firstrun-solo-ha-no-1440-light.png"), full_page=True)
    if not next_button.is_enabled():
        failures.append("firstrun-solo: Next stayed shut after No")
        return failures
    next_button.click()
    page.wait_for_timeout(1000)
    step = page.inner_text("h3[tabindex]")
    if "What do you have" not in step:
        failures.append(f"firstrun-solo: Next after No went to {step!r}, not 'What do you have?'")
    page.get_by_role("button", name="Next").click()
    page.wait_for_timeout(1500)
    step = page.inner_text("h3[tabindex]")
    if "Calendars & weather" not in step:
        failures.append(f"firstrun-solo: 'What do you have?' went to {step!r}, not Calendars & weather")
    if page.request.get(f"{BASE}/api/features").json().get("mode") != "standalone":
        failures.append("firstrun-solo: the house is not standalone after No")
    open_route(page, "/home")
    if "More with Home Assistant" not in page.inner_text("body"):
        failures.append("firstrun-solo: Home has no 'More with Home Assistant' card")
    # A screen paired by its code with no room: the house board, from the house's own sources.
    device = page.context.browser.new_context()
    try:
        code = device.request.post(f"{BASE}/api/pair/start",
                                   data={"kind": "browser", "label": "Kitchen tablet"}).json().get("code", "")
    finally:
        device.close()
    if not code:
        return [*failures, "firstrun-solo: no pairing code to type"]
    open_route(page, "/screens/add")
    page.get_by_placeholder("ACD-3FG").fill(code)
    page.get_by_role("button", name="Find the screen").click()
    page.get_by_placeholder("Hall screen").wait_for(timeout=8000)
    page.get_by_placeholder("Hall screen").fill("Kitchen tablet")
    page.screenshot(path=str(out / "firstrun-solo-pair-1440-light.png"), full_page=True)
    page.get_by_role("button", name="Pair").click()
    page.wait_for_timeout(2500)
    panels = page.request.get(f"{BASE}/api/panels").json()["panels"]
    paired = next((p for p in panels if p["name"] == "Kitchen tablet"), None)
    if paired is None:
        failures.append("firstrun-solo: the screen was not paired")
    elif (paired.get("board") or {}).get("board_id") != "house-window":
        failures.append(f"firstrun-solo: the paired screen shows {paired.get('board')}, not the house board")
    return failures


OUT_DIR: list[Path] = []


#: Pages a screen shows outside a board, crawled on the seeded house with the
#: same checks as the admin's routes: each is a screen made for it (and deleted
#: after) and what its glass must say.
SCREEN_STATES = {
    # A screen with no board of its own and no room (api/runtime.py `/panel`).
    "screen:/panel (no board)": ({"id": "crawl-spare", "name": "Spare screen"},
                                 "This screen doesn’t have a board yet."),
}


def screen_states(browser, state: str, out: Path, seen: set[str]) -> list[str]:
    """Crawl SCREEN_STATES at every view; the gate failures (the page did not say
    what it must)."""
    if state != "seeded":
        return []
    failures: list[str] = []
    admin = browser.new_context()
    api = admin.new_page().request
    r = api.post(f"{BASE}/api/auth/login", data={"username": USER, "password": PASSWORD})
    csrf = {"X-CSRF-Token": r.json()["csrf_token"]}
    try:
        for key, (panel, says) in SCREEN_STATES.items():
            made = api.post(f"{BASE}/api/panels", data=panel, headers=csrf)
            if not made.ok:
                failures.append(f"{key}: could not make its screen ({made.status})")
                continue
            token = made.json()["token"]
            try:
                for width, height, scheme in VIEWS:
                    ctx = browser.new_context(viewport={"width": width, "height": height},
                                              color_scheme=scheme, reduced_motion="reduce")
                    page = ctx.new_page()
                    page.goto(f"{BASE}/panel?token={token}")
                    page.wait_for_load_state("networkidle")
                    for rule, detail in page.evaluate(CHECKS_JS, width < 768):
                        seen.add(f"{state}|{rule}|{key}|{normalise(detail)}")
                    if says not in page.inner_text("body"):
                        failures.append(f"{key}: the screen does not say {says!r} at {width}")
                    if width in (1440, 390):
                        name = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")
                        page.screenshot(path=str(out / f"{state}-{name}-{width}-{scheme}.png"))
                    ctx.close()
            finally:
                api.delete(f"{BASE}/api/panels/{panel['id']}", headers=csrf)
    finally:
        admin.close()
    return failures


def main() -> int:
    state, out = sys.argv[1], Path(sys.argv[2])
    update = "--update-baseline" in sys.argv
    out.mkdir(parents=True, exist_ok=True)
    OUT_DIR.append(out)
    routes = {"firstrun": FIRSTRUN_ROUTES, "firstrun-solo": SOLO_ROUTES}.get(state, ROUTES)
    shots = {"firstrun": FIRSTRUN_SHOTS, "firstrun-solo": SOLO_SHOTS}.get(state, SHOTS)
    rtl = state in RTL_STATES
    views = VIEWS
    if rtl:
        routes, shots, views = RTL_ROUTES, set(RTL_SHOTS), RTL_VIEWS
    seen: set[str] = set()
    page_errors: list[str] = []
    gate_failures: list[str] = []
    axe = A11Y.axe_source()
    if axe is None:
        gate_failures.append("a11y: axe-core not found (UIQA_AXE, /axe/axe.min.js or frontend/node_modules)")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height, scheme in views:
            # axe-core goes in over DevTools (page.evaluate), which the page's CSP
            # does not govern: the admin is crawled under the CSP it ships with.
            ctx = browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme,
                                      reduced_motion="reduce")
            page = ctx.new_page()
            login(page)
            page.on("pageerror", lambda e, w=width: page_errors.append(f"{w}: {e}"))
            for route in routes:
                # Right to left: the house speaks Arabic, so the admin shows its own
                # Arabic words (English where it has none yet) and mirrors.
                open_route(page, route)
                for rule, detail in page.evaluate(CHECKS_JS, width < 768):
                    seen.add(f"{state}|{rule}|{route}|{normalise(detail)}")
                if rtl:
                    direction = page.evaluate("[document.documentElement.dir, document.documentElement.lang]")
                    if direction[0] != "rtl" or not direction[1].startswith("ar"):
                        gate_failures.append(f"rtl: {route} at {width} is dir={direction[0]!r} lang={direction[1]!r}, not Arabic right to left")
                    for rule, detail in page.evaluate(RTL_JS) + page.evaluate(RTL_TEXT_JS):
                        seen.add(f"{state}|{rule}|{route}|{normalise(detail)}")
                    if route in shots and width in (1440, 390):
                        shot = f"rtl-{RTL_SHOTS[route]}"
                        page.screenshot(path=str(out / f"{shot}-{width}-{scheme}.png"), full_page=True)
                    continue
                # Every view runs axe (contrast differs light and dark); the desk
                # walks the keyboard too (a keyboard is a desk's).
                for rule, detail in a11y_findings(page, axe, keyboard=width == 1440):
                    seen.add(f"{state}|{rule}|{route}|{normalise(detail)}")
                if route in shots and width in (1440, 390):
                    name = route.strip("/").replace("/", "-").replace("@", "-")
                    shot = f"{state}-{name}"
                    page.screenshot(path=str(out / f"{shot}-{width}-{scheme}.png"), full_page=True)
                if route == "/features" and width == 1440:
                    # The help sheet, opened from a feature's "What it needs".
                    needs = page.get_by_role("button", name="What it needs")
                    if needs.count():
                        needs.first.click()
                        link = page.get_by_role("link", name=re.compile("^How to set up"))
                        if link.count():
                            link.first.click()
                            page.wait_for_timeout(600)
                            page.screenshot(path=str(out / f"{state}-help-sheet-{width}-{scheme}.png"))
                            page.keyboard.press("Escape")
            if (width, scheme) == (1440, "light") and not rtl:
                gate_failures += gates(page, state)
            ctx.close()
        gate_failures += screen_states(browser, state, out, seen)
        browser.close()

    baseline = set(json.loads(BASELINE.read_text())) if BASELINE.exists() else set()
    mine = {k for k in baseline if k.startswith(f"{state}|")}
    new, gone = sorted(seen - mine), sorted(mine - seen)
    (out / f"{state}-violations.json").write_text(json.dumps(sorted(seen), indent=1))
    (out / f"{state}-a11y-why.json").write_text(json.dumps(A11Y_WHY, indent=1, sort_keys=True))
    if update:
        BASELINE.write_text(json.dumps(sorted((baseline - mine) | seen), indent=1) + "\n")
        print(f"admincrawl: baseline rewritten for {state}: {len(seen)} known")
        new = []
    print(f"admincrawl {state}: {len(routes)} routes x {len(views)} views; "
          f"{len(seen)} ratchet findings ({len(new)} new, {len(gone)} fixed)")
    for key in gone:
        print(f"  fixed (shrink the baseline): {key}")
    for key in new:
        print(f"  NEW: {key}")
    for err in page_errors:
        print(f"  PAGE ERROR: {err}")
    for failure in gate_failures:
        print(f"  GATE: {failure}")
    return 1 if (new or page_errors or gate_failures) else 0


if __name__ == "__main__":
    sys.exit(main())
