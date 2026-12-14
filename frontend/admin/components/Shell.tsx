/**
 * The admin's shape.
 *
 * There wasn't one. The builder was the application, and everything else — the
 * Home Assistant connection, the panels, the people, the alerts, the pictures —
 * lived behind a "Settings" mode you entered and left. Nine screens' worth of
 * configuration reached through one door, with no way to link to any of it and no
 * way to see, while editing a board, that a panel had gone quiet.
 *
 * So: every screen is a place rather than a mode, and the section lives in the URL
 * so it can be bookmarked and survives a reload — which matters most for the screen
 * you visit when something is wrong.
 *
 * The shape itself is the wall's own chrome at desk density (design.md). A side
 * rail with a group-headed link list was what this used to be, and it is the first
 * thing anybody generates; it also looked nothing like the product it configures.
 * Now: a **band** carrying the house's vitals — is Home Assistant up, how many
 * panels, how many need somebody — a **jump pill** (⌘K) for getting anywhere by
 * name, and the panel's own **pill tab row** for the sections, the selected one
 * the accent-filled pill the glass draws. Underneath, one left-aligned column.
 * Which build this is lives in Setup → Backup → About (components/About.tsx).
 *
 * The one thing that is *not* a section is the board editor. That is a drill-down
 * from Dashboards, it needs the full width for its canvas, and while it is open the
 * tabs stand aside — the same reasoning as the panel's chrome standing down for a
 * full-screen camera.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Blocks, DoorOpen, Ellipsis, House, Monitor, Palette, Search, Settings as SettingsIcon, Sofa, Users, Zap, type LucideIcon } from 'lucide-react';
import { isOn, useFeatures } from './features/useFeatures';
import { isolate } from '../../src/core/format.js';
import { registerCatalog, registerCatalogLoaders, setSurface, t } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';

// The admin's words (docs/TRANSLATING.md); the screens' are bundled with core/i18n.js.
registerCatalog('en', adminWords);
// The admin's own catalog decides its direction: a right-to-left language with
// no admin words yet leaves the admin in English, left to right (core/i18n.js).
setSurface('admin');
// Other languages' admin words, one file per locale, fetched when first said.
registerCatalogLoaders(import.meta.glob(['../../src/i18n/*/admin.json', '!../../src/i18n/en/**'], { import: 'default' }));

/** A tab inside a section; `value` is its segment in the hash ('' for the first). */
export interface SectionTab {
  value: string;
  label: string;
  /** The feature (registry id) this page belongs to: off, the tab is not shown. */
  feature?: string;
  /** An address with no tab of its own (the guided setup, reached from Home). */
  hidden?: boolean;
}

/** A section: one kind of thing, for every screen type. */
export interface Section {
  id: string;
  label: string;
  hint: string;
  /** Its pages, when it has more than one. The first is the section's own address. */
  tabs?: SectionTab[];
  /** False for a place reached from elsewhere (Account, from the rail's foot). */
  rail?: boolean;
  icon?: LucideIcon;
  /** The feature the whole area is about: hidden from the rail when it is (Automations, without Home Assistant). */
  feature?: string;
}

/**
 * The areas (ADMIN-UX-PLAN §6.3), by what you manage: Home first, because the
 * errand that brings somebody here is usually "something is wrong", then the
 * house's own nouns (screens, rooms, people), then design, the household's
 * features, the catalog of features, automations and settings.
 */
// A non-empty tuple, so `SECTIONS[0]` is a `Section` rather than a maybe.
export const SECTIONS: [Section, ...Section[]] = [
  { id: 'home', get label() { return t('admin.nav.home.label'); }, icon: House, get hint() { return t('admin.nav.home.hint'); } },
  { id: 'screens', get label() { return t('admin.nav.screens.label'); }, icon: Monitor,
    get hint() { return t('admin.nav.screens.hint'); },
    tabs: [
      { value: '', get label() { return t('admin.nav.screens.tab.main.label'); } },
      { value: 'add', get label() { return t('admin.nav.screens.tab.add.label'); } },
      { value: 'eink', get label() { return t('admin.nav.screens.tab.eink.label'); }, feature: 'eink_displays' },
      { value: 'esp', get label() { return t('admin.nav.screens.tab.esp.label'); }, feature: 'esp_touchscreens' },
      { value: 'health', get label() { return t('admin.nav.screens.tab.health.label'); } },
    ] },
  { id: 'rooms', get label() { return t('admin.nav.rooms.label'); }, icon: DoorOpen,
    get hint() { return t('admin.nav.rooms.hint'); } },
  { id: 'people', get label() { return t('admin.nav.people.label'); }, icon: Users,
    get hint() { return t('admin.nav.people.hint'); },
    tabs: [
      { value: '', get label() { return t('admin.nav.people.tab.main.label'); } },
      { value: 'where', get label() { return t('admin.nav.people.tab.where.label'); }, feature: 'room_presence' },
      { value: 'accounts', get label() { return t('admin.nav.people.tab.accounts.label'); } },
      { value: 'permissions', get label() { return t('admin.nav.people.tab.permissions.label'); } },
    ] },
  { id: 'design', get label() { return t('admin.nav.design.label'); }, icon: Palette,
    get hint() { return t('admin.nav.design.hint'); },
    tabs: [
      { value: '', get label() { return t('admin.nav.design.tab.main.label'); } },
      { value: 'themes', get label() { return t('admin.nav.design.tab.themes.label'); } },
      { value: 'templates', get label() { return t('admin.nav.design.tab.templates.label'); } },
      { value: 'gallery', get label() { return t('admin.nav.design.tab.gallery.label'); }, feature: 'community_gallery' },
      { value: 'tiles', get label() { return t('admin.nav.design.tab.customTiles.label'); }, feature: 'custom_tiles' },
      { value: 'look', get label() { return t('admin.nav.design.tab.look.label'); } },
      { value: 'pictures', get label() { return t('admin.nav.design.tab.pictures.label'); } },
      { value: 'screensavers', get label() { return t('admin.nav.design.tab.screensavers.label'); } },
    ] },
  { id: 'household', get label() { return t('admin.nav.household.label'); }, icon: Sofa,
    get hint() { return t('admin.nav.household.hint'); },
    tabs: [
      { value: '', get label() { return t('admin.nav.household.tab.main.label'); } },
      { value: 'inbox', get label() { return t('admin.nav.household.tab.inbox.label'); } },
      { value: 'brief', get label() { return t('admin.nav.household.tab.brief.label'); }, feature: 'morning_brief' },
      { value: 'music', get label() { return t('admin.nav.household.tab.music.label'); }, feature: 'music_mode' },
      { value: 'alarms', get label() { return t('admin.nav.household.tab.alarms.label'); }, feature: 'alarms' },
      { value: 'chores', get label() { return t('admin.nav.household.tab.chores.label'); }, feature: 'chores' },
      { value: 'seasons', get label() { return t('admin.nav.household.tab.seasons.label'); }, feature: 'seasons' },
      { value: 'countdowns', get label() { return t('admin.nav.household.tab.countdowns.label'); }, feature: 'countdowns' },
      { value: 'records', get label() { return t('admin.nav.household.tab.records.label'); } },
    ] },
  { id: 'features', get label() { return t('admin.nav.features.label'); }, icon: Blocks,
    get hint() { return t('admin.nav.features.hint'); } },
  { id: 'automations', get label() { return t('admin.nav.automations.label'); }, icon: Zap, feature: 'alerts',
    get hint() { return t('admin.nav.automations.hint'); },
    tabs: [
      { value: '', get label() { return t('admin.nav.automations.tab.main.label'); } },
      { value: 'rules', get label() { return t('admin.nav.automations.tab.rules.label'); }, feature: 'rules' },
    ] },
  { id: 'settings', get label() { return t('admin.nav.settings.label'); }, icon: SettingsIcon,
    get hint() { return t('admin.nav.settings.hint'); },
    tabs: [
      { value: '', get label() { return t('admin.nav.settings.tab.main.label'); } },
      { value: 'services', get label() { return t('admin.nav.settings.tab.services.label'); } },
      { value: 'network', get label() { return t('admin.nav.settings.tab.network.label'); } },
      { value: 'backup', get label() { return t('admin.nav.settings.tab.backup.label'); } },
      { value: 'system', get label() { return t('admin.nav.settings.tab.system.label'); } },
      { value: 'activity', get label() { return t('admin.nav.settings.tab.activity.label'); } },
      { value: 'sources', get label() { return t('admin.nav.settings.tab.sources.label'); } },
      { value: 'moments', get label() { return t('admin.nav.settings.tab.moments.label'); } },
      { value: 'integrations', get label() { return t('admin.nav.settings.tab.integrations.label'); } },
      { value: 'advanced', get label() { return t('admin.nav.settings.tab.advanced.label'); } },
      // Reached from Home and System's "Run setup again", not a tab of its own.
      { value: 'guide', get label() { return t('admin.nav.settings.tab.guide.label'); }, hidden: true },
    ] },
  { id: 'account', get label() { return t('admin.nav.account.label'); }, get hint() { return t('admin.nav.account.hint'); }, rail: false },
];

/** The phone's bottom bar: the four most visited, then More for the rest. */
export const BOTTOM_BAR = ['home', 'screens', 'rooms', 'people'];

const DEFAULT_SECTION = 'home';

/**
 * Where an old address lives now, so a bookmark from before an area moved
 * lands on its new home. A `section/tab` key wins over a `section` key:
 * `#/setup/look` → `#/design/look`, `#/setup` → `#/settings`.
 */
export const MOVED: Record<string, string> = {
  // Before the areas (2026-11-29).
  'setup/network': 'settings/network', 'setup/look': 'design/look', 'setup/hidden': 'settings/advanced',
  'setup/backup': 'settings/backup', 'setup/guide': 'settings/guide', setup: 'settings',
  'screens/messages': 'household', 'screens/tv-app': 'settings/system', 'screens/seasons': 'household/seasons',
  'screens/profiles': 'settings/advanced',
  boards: 'design', 'pictures/screensavers': 'design/screensavers', pictures: 'design/pictures',
  'people/rooms': 'rooms', 'people/chores': 'household/chores', 'people/alarms': 'household/alarms',
  'people/music': 'household/music',
  automation: 'automations',
  // Older still.
  photos: 'design/pictures', screensavers: 'design/screensavers',
  panels: 'screens', tvs: 'screens',
  dashboards: 'design',
  house: 'people',
  alerts: 'automations', rules: 'automations/rules',
  connections: 'settings', appearance: 'design/look', ignored: 'settings/advanced', backup: 'settings/backup',
};

/** The current address for a hash's segments, following MOVED until it
 *  settles (an address can have moved twice: `#/house/rooms` → `#/people/rooms`
 *  → `#/rooms`). */
export function resolveMoved(segments: string[]): string[] | null {
  let now: string[] | null = null;
  for (let hop = 0; hop < 4; hop += 1) {
    const next = movedOnce(now ?? segments);
    if (!next) break;
    now = next;
  }
  return now;
}

function movedOnce(segments: string[]): string[] | null {
  const [head = '', second, ...rest] = segments;
  const pair = second !== undefined ? MOVED[`${head}/${second}`] : undefined;
  if (pair) return [...pair.split('/'), ...rest];
  const one = MOVED[head];
  if (one) return [...one.split('/'), ...(second !== undefined ? [second] : []), ...rest];
  return null;
}

function hashSegments(): string[] {
  return window.location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
}

function sectionFromHash(): string {
  const segments = hashSegments();
  const moved = resolveMoved(segments);
  if (moved) {
    // Rewritten in place (no history entry), so the section's own tabs read
    // the new address and the old one is not a back-button stop.
    window.history.replaceState(null, '', `#/${moved.join('/')}`);
    return moved[0]!;
  }
  const raw = segments[0] ?? '';
  return SECTIONS.some((section) => section.id === raw) ? raw : DEFAULT_SECTION;
}

/**
 * The part of the hash after the section, as segments, and a way to move
 * within it: `#/settings/backup` is the Settings area's Backups tab,
 * `#/screens/tv/office` the office TV's page.
 */
export function useSubRoute(section: string): [string[], (path: string) => void] {
  const read = () => hashSegments().slice(1);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onHash = () => setRoute(read());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const go = useCallback((path: string) => {
    window.location.hash = `#/${section}${path ? `/${path}` : ''}`;
    setRoute(path.split('/').filter(Boolean));
  }, [section]);
  return [route, go];
}

/**
 * Which section is showing, kept in the URL.
 *
 * The hash rather than a path, because the admin is served as a single static
 * document from `/admin` — a real path would 404 on reload, which is exactly when
 * somebody most wants the page they were on.
 */
export function useSection(): [string, (id: string) => void] {
  const [section, setSectionState] = useState(sectionFromHash);

  useEffect(() => {
    // Back and forward have to work. Without this the browser's own buttons move
    // the URL and leave the screen behind, which is worse than having no routing.
    const onHash = () => setSectionState(sectionFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const setSection = useCallback((id: string) => {
    window.location.hash = `#/${id}`;
    setSectionState(id);
  }, []);

  return [section, setSection];
}

/** What the band says about the house. Anything unknown is simply not shown. */
export interface Vitals {
  /** Home Assistant's socket: up, down, or not yet asked. */
  haConnected?: boolean | null;
  /** How many screens exist: walls, tablets, phone views and installed TVs. */
  screens?: number;
  /** How many of them want somebody — the same count the Screens tab carries. */
  attention?: number;
  /** Who is signed in, for the corner. */
  account?: { name: string } | null;
}

/** Somewhere the jump palette can take you that is not a section. */
export interface JumpTarget {
  /** A group label: "Dashboards", "Panels". */
  group: string;
  /** What the row says. */
  label: string;
  /** A quieter second line — an id, a profile, a room. */
  detail?: string;
  /** Where it goes. */
  onPick: () => void;
}

export interface ShellProps {
  section: string;
  onSection: (id: string) => void;
  /** Per-section badge counts — a number worth interrupting for, nothing else. */
  badges?: Record<string, number>;
  vitals?: Vitals;
  /** Extra destinations for ⌘K beyond the sections themselves. */
  jumpTargets?: JumpTarget[];
  children: React.ReactNode;
}

export function Shell({
  section,
  onSection,
  badges = {},
  vitals = {},
  jumpTargets = [],
  children,
}: ShellProps) {
  const current = SECTIONS.find((candidate) => candidate.id === section) ?? SECTIONS[0];
  const [jumping, setJumping] = useState(false);
  const catalog = useFeatures();

  // ⌘K / Ctrl+K opens the palette from anywhere; Escape inside it closes it.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setJumping((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const attention = vitals.attention ?? 0;
  const [more, setMore] = useState(false);
  const go = (id: string) => (event: React.MouseEvent) => {
    // A real anchor, so middle-click and copy-link work; the in-page move is
    // handled here rather than left to the hash listener, a frame behind.
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    setMore(false);
    onSection(id);
  };
  const areas = SECTIONS.filter((entry) => entry.rail !== false && (!entry.feature || isOn(catalog, entry.feature) || entry.id === section));
  const inMore = !BOTTOM_BAR.includes(section);
  const count = (id: string, small = false) => (badges[id] ? (
    <b className={small ? 'hda-count hda-count--small' : 'hda-count'} aria-label={`${badges[id]} need attention`}>{badges[id]}</b>
  ) : null);
  const icon = (entry: Section) => (entry.icon ? <entry.icon aria-hidden="true" /> : null);

  return (
    <div className="hda-shell">
      <a className="hda-skip" href="#hda-main">Skip to the page</a>
      <nav className="hda-rail" aria-label="Areas">
        <a className="hda-wordmark" href="#/home" onClick={go('home')}>
          <Mark />
          <span>Homeframe</span>
        </a>
        <button
          type="button"
          className="hda-jump"
          onClick={() => setJumping(true)}
          aria-haspopup="dialog"
          aria-expanded={jumping}
          aria-label="Jump to a page, a board or a screen"
          aria-keyshortcuts="Meta+K Control+K"
        >
          <Search aria-hidden="true" />
          <span>Jump to…</span>
          {/* The key is drawn, not written (data-keys, primitives.css): its letter would be
              visible text the name lacks (WCAG 2.5.3, axe label-content-name-mismatch);
              aria-keyshortcuts says it instead. */}
          <kbd className="hda-kbd hda-kbd--drawn" data-keys="⌘K" aria-hidden="true" />
        </button>
        <ul className="hda-rail__list">
          {areas.map((entry) => (
            <li key={entry.id}>
              <a
                className="hda-rail__item"
                href={`#/${entry.id}`}
                title={entry.label}
                // `aria-current` rather than a class alone: the styling and the
                // announcement come from the same fact, so they cannot drift.
                aria-current={entry.id === section ? 'page' : undefined}
                onClick={go(entry.id)}
              >
                {icon(entry)}
                <span>{entry.label}</span>
                {count(entry.id)}
              </a>
            </li>
          ))}
        </ul>
        <div className="hda-rail__foot">
          {vitals.haConnected === undefined || vitals.haConnected === null ? null : (
            <span className={`hda-depstate ${vitals.haConnected ? 'hda-depstate--ok' : 'hda-depstate--alert'}`}>
              <span>{vitals.haConnected ? 'Home Assistant connected' : 'Home Assistant: not connected'}</span>
            </span>
          )}
          {vitals.screens === undefined ? null : attention > 0 ? (
            <a className="hda-depstate hda-depstate--alert" href="#/screens" onClick={go('screens')}>
              <span>{t('admin.nav.screensAttention', { attention, total: vitals.screens })}</span>
            </a>
          ) : (
            <span className="hda-depstate hda-depstate--ok">
              <span>{t('admin.nav.screensAllWorking', { total: vitals.screens })}</span>
            </span>
          )}
          {vitals.account ? (
            <a className="hda-rail__me" href="#/account" onClick={go('account')} aria-current={section === 'account' ? 'page' : undefined}>
              <span className="hda-avatar" aria-hidden="true">{vitals.account.name.slice(0, 1).toUpperCase()}</span>
              <span dir="auto">{vitals.account.name}</span>
            </a>
          ) : null}
        </div>
      </nav>

      <header className="hda-topbar">
        <a className="hda-wordmark" href="#/home" onClick={go('home')}>
          <Mark />
          <span>Homeframe</span>
        </a>
        <div className="hda-topbar__end">
          <button type="button" className="hda-btn hda-btn--quiet hda-btn--icon" aria-label="Jump to a page, a board or a screen" onClick={() => setJumping(true)}>
            <Search aria-hidden="true" />
          </button>
          {vitals.account ? (
            <a className="hda-btn hda-btn--quiet hda-btn--icon" href="#/account" onClick={go('account')} aria-label={`Your account (${isolate(vitals.account.name)})`}>
              <span className="hda-avatar" aria-hidden="true">{vitals.account.name.slice(0, 1).toUpperCase()}</span>
            </a>
          ) : null}
        </div>
      </header>

      <main className="hda-main" id="hda-main" aria-label={current.label} tabIndex={-1}>
        {children}
      </main>

      <nav className="hda-bottombar" aria-label="Areas on a phone">
        {SECTIONS.filter((entry) => BOTTOM_BAR.includes(entry.id)).map((entry) => (
          <a key={entry.id} href={`#/${entry.id}`} aria-current={entry.id === section ? 'page' : undefined} onClick={go(entry.id)}>
            {icon(entry)}
            <span>{entry.label}</span>
            {count(entry.id, true)}
          </a>
        ))}
        <button type="button" aria-expanded={more} aria-controls="hda-more" aria-current={inMore ? 'page' : undefined} onClick={() => setMore((open) => !open)}>
          <Ellipsis aria-hidden="true" />
          <span>More</span>
        </button>
      </nav>
      {more ? (
        <div className="hda-more__scrim" onMouseDown={(event) => { if (event.target === event.currentTarget) setMore(false); }}>
          <ul className="hda-more" id="hda-more" aria-label="More areas" onKeyDown={(event) => { if (event.key === 'Escape') setMore(false); }}>
            {[...areas.filter((entry) => !BOTTOM_BAR.includes(entry.id)), ...SECTIONS.filter((entry) => entry.rail === false)].map((entry) => (
              <li key={entry.id}>
                <a href={`#/${entry.id}`} aria-current={entry.id === section ? 'page' : undefined} onClick={go(entry.id)}>
                  {icon(entry)}
                  <span>{entry.label}</span>
                  {count(entry.id)}
                </a>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {jumping ? (
        <JumpPalette
          targets={[
            ...SECTIONS.map((entry) => ({
              group: 'Sections',
              label: entry.label,
              detail: entry.hint,
              onPick: () => onSection(entry.id),
            })),
            // Each section's other pages by name, so "Backup" or "Hidden
            // entities" is still one search away now that it is a tab.
            // A feature that is off is not offered (the same gate as the tabs).
            ...SECTIONS.flatMap((entry) => (entry.tabs ?? []).filter((tab) => tab.value && !tab.hidden && (!tab.feature || isOn(catalog, tab.feature))).map((tab) => ({
              group: entry.label,
              label: tab.label,
              onPick: () => { window.location.hash = `#/${entry.id}/${tab.value}`; onSection(entry.id); },
            }))),
            ...jumpTargets,
          ]}
          onClose={() => setJumping(false)}
        />
      ) : null}
    </div>
  );
}

/**
 * The jump palette behind ⌘K.
 *
 * Grouped, filtered as you type, walked with the arrow keys, picked with Enter.
 * It is a dialog and it says so; focus goes to the input on open and back to the
 * pill on close. Nothing in it animates except its own arrival.
 */
export function JumpPalette({
  targets,
  onClose,
}: {
  targets: JumpTarget[];
  onClose: () => void;
}) {
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return targets;
    return targets.filter((target) =>
      `${target.group} ${target.label} ${target.detail ?? ''}`.toLowerCase().includes(needle),
    );
  }, [targets, query]);

  // The cursor has to stay on a real row as the list shrinks.
  const selected = Math.min(cursor, Math.max(matches.length - 1, 0));

  const pick = (target: JumpTarget | undefined) => {
    if (!target) return;
    onClose();
    target.onPick();
  };

  const onKey = (event: React.KeyboardEvent) => {
    if (event.key === 'Escape') { event.preventDefault(); onClose(); }
    if (event.key === 'ArrowDown') { event.preventDefault(); setCursor(Math.min(selected + 1, matches.length - 1)); }
    if (event.key === 'ArrowUp') { event.preventDefault(); setCursor(Math.max(selected - 1, 0)); }
    if (event.key === 'Enter') { event.preventDefault(); pick(matches[selected]); }
  };

  // Rows, with a group label wherever the group changes.
  const rows: Array<{ kind: 'group'; label: string } | { kind: 'item'; index: number; target: JumpTarget }> = [];
  let lastGroup: string | null = null;
  matches.forEach((target, index) => {
    if (target.group !== lastGroup) {
      rows.push({ kind: 'group', label: target.group });
      lastGroup = target.group;
    }
    rows.push({ kind: 'item', index, target });
  });

  return (
    <div className="hda-palette__scrim" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="hda-palette" role="dialog" aria-modal="true" aria-label="Jump to" onKeyDown={onKey}>
        <input
          ref={inputRef}
          className="hda-palette__input"
          type="text"
          placeholder="Jump to a page, a board or a screen"
          value={query}
          onChange={(event) => { setQuery(event.target.value); setCursor(0); }}
          role="combobox"
          aria-expanded="true"
          aria-controls="hda-palette-list"
          aria-activedescendant={matches[selected] ? `hda-palette-item-${selected}` : undefined}
          aria-autocomplete="list"
        />
        <ul className="hda-palette__list" id="hda-palette-list" role="listbox">
          {rows.length === 0 ? (
            <li className="hda-palette__empty" role="presentation">{t('admin.nav.paletteNone', { query })}</li>
          ) : null}
          {rows.map((row) =>
            row.kind === 'group' ? (
              <li key={`g-${row.label}`} className="hda-palette__group" role="presentation">{row.label}</li>
            ) : (
              <li
                key={`i-${row.index}`}
                id={`hda-palette-item-${row.index}`}
                className="hda-palette__item"
                role="option"
                aria-selected={row.index === selected}
                onMouseEnter={() => setCursor(row.index)}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => pick(row.target)}
              >
                <span dir="auto">{row.target.label}</span>
                {row.target.detail ? <small className={row.target.group === 'Sections' ? '' : 'hda-id'}>{row.target.detail}</small> : null}
              </li>
            ),
          )}
        </ul>
        <div className="hda-palette__foot" aria-hidden="true">
          <span><kbd className="hda-kbd">↑↓</kbd> move</span>
          <span><kbd className="hda-kbd">↵</kbd> open</span>
          <span><kbd className="hda-kbd">esc</kbd> close</span>
        </div>
      </div>
    </div>
  );
}

/**
 * A page's header: what this is, and the one thing you most likely came to do.
 *
 * One primary action, on the right. Screens that offer four equal buttons at the
 * top make the reader choose before they have read anything.
 */
/**
 * A section's pages, as the strip under its heading. Reads and writes the
 * hash, so a tab is an address: a reload or a pasted link lands on it.
 */
export function SectionTabs({ section, value, onChange }: {
  section: Section;
  value: string;
  onChange: (value: string) => void;
}) {
  const catalog = useFeatures();
  if (!section.tabs) return null;
  // A feature that is off leaves the nav (ADMIN-UX-PLAN §16.2); its page, if
  // somebody still has the link, says it is off and offers to turn it on.
  const tabs = section.tabs.filter((tab) => !tab.hidden && (!tab.feature || isOn(catalog, tab.feature) || tab.value === value));
  if (tabs.length < 2) return null;
  // Links with an underline (§10.3), not buttons: each page is an address.
  return (
    <nav className="hda-pagetabs" aria-label={`${section.label} pages`}>
      {tabs.map((tab) => (
        <a
          key={tab.value || 'first'}
          href={`#/${section.id}${tab.value ? `/${tab.value}` : ''}`}
          aria-current={tab.value === value ? 'page' : undefined}
          onClick={(event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey) return;
            event.preventDefault();
            onChange(tab.value);
          }}
        >
          {tab.label}
        </a>
      ))}
    </nav>
  );
}

/** The house's mark: a screen with its tiles, the accent on the first. */
function Mark() {
  return (
    <svg className="hda-mark" viewBox="0 0 30 24" aria-hidden="true">
      <rect x="1.5" y="1.5" width="27" height="17" rx="3" fill="none" stroke="currentColor" strokeWidth="2.2" />
      <rect x="5.5" y="5.5" width="8" height="9" rx="1.5" fill="var(--color-accent)" />
      <rect x="15.5" y="5.5" width="9" height="4" rx="1.5" fill="currentColor" opacity=".35" />
      <rect x="15.5" y="10.5" width="9" height="4" rx="1.5" fill="currentColor" opacity=".35" />
      <path d="M11 22.5h8" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

export function PageHead({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children?: React.ReactNode;
}) {
  return (
    <header className="hda-pagehead">
      <div>
        <h1 className="hda-h1">{title}</h1>
        {hint ? <p className="hda-pagehead__hint">{hint}</p> : null}
      </div>
      {children ? <div className="hda-pagehead__actions">{children}</div> : null}
    </header>
  );
}

/**
 * A section of a page: a heading, a one-line hint, its controls. Not a card.
 *
 * The settings screens used to nest a bordered card inside a bordered page inside
 * a bordered main — card-in-card, three times. A section is a heading and a
 * hairline above it; the controls carry their own boxes where they need them.
 */
export function Section({
  title,
  hint,
  actions,
  children,
  id,
  className,
}: {
  title: string;
  hint?: React.ReactNode;
  actions?: React.ReactNode;
  children?: React.ReactNode;
  id?: string;
  className?: string;
}) {
  return (
    <section className={`hda-section${className ? ` ${className}` : ''}`} id={id} aria-labelledby={id ? `${id}-title` : undefined}>
      <div className="hda-section__head">
        <div>
          <h2 className="hda-h2" id={id ? `${id}-title` : undefined}>{title}</h2>
          {hint ? <p className="hda-section__hint">{hint}</p> : null}
        </div>
        {actions ? <div className="hda-section__actions">{actions}</div> : null}
      </div>
      {children ? <div className="hda-section__body">{children}</div> : null}
    </section>
  );
}
