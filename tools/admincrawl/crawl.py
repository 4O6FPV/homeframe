"""The admin crawl (ADMIN-UX-PLAN §14.1): every admin route, at phone and desk
widths, light and dark, checked against the plan's craft rules.

    python3 crawl.py <state> <out_dir> [--update-baseline]

`state` is the house the runner set up (tools/admincrawl/house.py): `fresh`
(an account and nothing else) or `seeded` (Home Assistant, a board, three
screens). Run against http://127.0.0.1:8080 (scripts/admin-crawl.sh). The
seeded house also crawls what a screen shows outside a board (SCREEN_STATES:
the no-board page).

Two kinds of check:

- **Gates** fail at once and are never baselined: an uncaught page error, a
  screen whose verdict is wrong for its kind (a browser that checked in must be
  Working), counts that disagree between the band, Home and /api/status, a
  feature problem on the seeded (healthy) house, and a fresh Home without its
  "Add your first screen" action.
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

import json
import os
import re
import sys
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
)

ROUTES = [
    "/home", "/screens", "/screens/add", "/screens/add/pi", "/screens/add/tablet", "/screens/add/tv",
    "/screens/add/browser", "/screens/add/adopt", "/screens/eink", "/screens/health", "/screens/panel/hall",
    "/screens/panel/kitchen/device", "/rooms",
    "/people", "/people/where", "/people/accounts",
    "/design", "/design/themes", "/design/themes/edit/linen", "/design/themes/edit/linen-custom",
    "/design/templates", "/design/templates/import", "/design/templates/share/board/kitchen",
    "/design/templates/share/template/calm-evenings", "/design/look", "/design/pictures", "/design/screensavers",
    "/household", "/household/brief", "/household/brief/alex-s-mornings", "/household/music", "/household/alarms", "/household/chores", "/household/seasons",
    "/features", "/automations", "/automations/rules",
    "/settings", "/settings/network", "/settings/backup", "/settings/system", "/settings/activity", "/settings/advanced",
    "/settings/guide", "/account",
]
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
    for (const [re, rule] of words) if (re.test(t) && !(rule === 'glossary-kiosk' && /fully kiosk/i.test(t))) out.push([rule, short]);
    for (const [re, rule] of internals) if (re.test(t)) out.push([rule, short]);
    if (el.closest('code, .hda-id') && /^[a-z0-9][a-z0-9_.:-]{2,}$/.test(t)) out.push(['raw-id', short]);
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
            # The why (a contrast's two colours and its ratio), for the report beside the findings.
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
    return re.sub(r"\d+", "#", re.sub(r"#_r_[\w#]*_", "#id", detail))


def login(page: Page) -> None:
    r = page.request.post(f"{BASE}/api/auth/login", data={"username": USER, "password": PASSWORD})
    if not r.ok:
        raise SystemExit(f"admincrawl: could not sign in ({r.status})")


def open_route(page: Page, route: str) -> None:
    page.goto(f"{BASE}/admin#{route}")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)


def gates(page: Page, state: str) -> list[str]:
    """The checks that are never baselined."""
    failures: list[str] = []
    status = page.request.get(f"{BASE}/api/status").json()
    counts = status["counts"]
    open_route(page, "/home")
    body = page.inner_text("body")
    if state == "fresh":
        empty = page.locator("[data-empty-state]")
        if empty.count() == 0 or empty.first.locator("a[href], button").count() == 0:
            failures.append("health: a fresh Home has no 'Add your first screen' action")
        return failures
    # Health truth: a browser screen that checked in is Working, everywhere.
    hall = next((s for s in status["screens"] if s["id"] == "hall"), None)
    if not hall or hall["status"]["word"] != "Working":
        failures.append(f"health: the browser screen reads {hall and hall['status']['word']!r} in /api/status, not Working")
    main_text = page.inner_text("main") if page.locator("main").count() else body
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
    return failures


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
    seen: set[str] = set()
    page_errors: list[str] = []
    gate_failures: list[str] = []
    axe = A11Y.axe_source()
    if axe is None:
        gate_failures.append("a11y: axe-core not found (UIQA_AXE, /axe/axe.min.js or frontend/node_modules)")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height, scheme in VIEWS:
            # axe-core goes in over DevTools (page.evaluate), which the page's CSP
            # does not govern: the admin is crawled under the CSP it ships with.
            ctx = browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme,
                                      reduced_motion="reduce")
            page = ctx.new_page()
            login(page)
            page.on("pageerror", lambda e, w=width: page_errors.append(f"{w}: {e}"))
            for route in ROUTES:
                open_route(page, route)
                for rule, detail in page.evaluate(CHECKS_JS, width < 768):
                    seen.add(f"{state}|{rule}|{route}|{normalise(detail)}")
                # Every view runs axe (contrast differs light and dark); the desk
                # walks the keyboard too (a keyboard is a desk's).
                for rule, detail in a11y_findings(page, axe, keyboard=width == 1440):
                    seen.add(f"{state}|{rule}|{route}|{normalise(detail)}")
                if route in SHOTS and width in (1440, 390):
                    name = route.strip("/").replace("/", "-")
                    page.screenshot(path=str(out / f"{state}-{name}-{width}-{scheme}.png"), full_page=True)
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
            if (width, scheme) == (1440, "light"):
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
    print(f"admincrawl {state}: {len(ROUTES)} routes x {len(VIEWS)} views; "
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
