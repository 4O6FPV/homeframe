"""Screenshots for the theme catalog (09-theme-catalog.html).

Run inside the Playwright container with the repo mounted at /repo:
  python3 /repo/docs/admin-ux/comps/worlds-shots.py [id ...] [--quick]
"""
import sys
from playwright.sync_api import sync_playwright

BASE = 'file:///repo/docs/admin-ux/comps/09-theme-catalog.html'
OUT = '/repo/docs/admin-ux/comps/shots/'
ORDER = ['artifact', 'bloom', 'paper', 'cinema', 'clear', 'mono', 'linen', 'playroom', 'seasons', 'instrument', 'night-hotel']
args = [a for a in sys.argv[1:] if not a.startswith('--')]
ids = args or ORDER
quick = '--quick' in sys.argv
errors = []

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={'width': 1440, 'height': 1000}, device_scale_factor=1)
    pg = ctx.new_page()
    pg.on('console', lambda m: m.type == 'error' and errors.append(m.text))
    pg.on('pageerror', lambda e: errors.append(str(e)))
    shots = [('wall', 'wall', 'day', None), ('wall-night', 'wall', 'night', None), ('tv', 'tv', 'day', None), ('phone', 'phone', 'day', None), ('pi3b', 'wall', 'day', 'low')]
    if quick: shots = shots[:1]
    for i in ids:
        for name, dev, st, tier in shots:
            url = BASE + '?solo=%s&dev=%s&stage=%s' % (i, dev, st) + ('&tier=' + tier if tier else '')
            pg.goto(url)
            pg.evaluate('document.fonts.ready')
            pg.wait_for_timeout(150)
            pg.locator('#frame .dev').screenshot(path=OUT + '09-theme-%s--%s.png' % (i, name))
    if not quick:
        pg.goto(BASE)
        pg.evaluate('document.fonts.ready')
        pg.wait_for_timeout(300)
        for i in ids:
            pg.locator('#' + i).screenshot(path=OUT + '09-theme-%s--sheet.png' % i)
        if not args:
            pg.screenshot(path=OUT + '09-theme-catalog--desktop.png')
            m = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2)
            mp = m.new_page()
            mp.goto(BASE + '#artifact')
            mp.evaluate('document.fonts.ready')
            mp.wait_for_timeout(300)
            mp.screenshot(path=OUT + '09-theme-catalog--phone.png')
            sw = mp.evaluate('document.documentElement.scrollWidth')
            print('phone scrollWidth', sw)
    b.close()
print('errors:', errors)
