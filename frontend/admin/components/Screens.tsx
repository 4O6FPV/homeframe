/**
 * Screens: every wall, tablet and TV in one place.
 *
 * One list with the same columns for every kind of screen (room, status, what
 * it shows, its screensaver) and each kind's own actions on its row, then the
 * errands around them as tabs: adding a screen, the TV app's updates and
 * icons, messages to the screens, device health (Diagnose, the TVs'
 * check-in) and device profiles. A tab lives
 * after the section in the hash — `#/screens/health`, `#/screens/tv/office`
 * for one TV's page — so a reload or a bookmark lands back where it was.
 */

import { useCallback, useEffect, useState } from 'react';

import type { DashboardSummary } from '../api';
import { tvHub, type TvInfo } from '../tvhub';
import { isOn, useFeatures } from './features/useFeatures';
import { DeviceHealthPage } from './health/DeviceHealthPage';
import { ScreenList } from './Panels';
import { AddScreen } from './screen/AddScreen';
import { Announce, Updates } from './Tvs';
import { TvHealth } from './TvHealth';
import { TvIcons } from './TvIcons';
import { TvNotes } from './TvNotes';
import { lazyPage } from '../lib/lazyPage';

// One screen's own page, one TV's, and the e-ink displays: pages a person goes
// to from the list, loaded on demand (lib/lazyPage.tsx).
const Eink = lazyPage(() => import('./Eink').then((m) => m.Eink));
const Esp = lazyPage(() => import('./Esp').then((m) => m.Esp));
const ScreenPage = lazyPage(() => import('./screen/ScreenPage').then((m) => m.ScreenPage));
const TvEditor = lazyPage(() => import('./TvEditor').then((m) => m.TvEditor));

/** The TVs, for the tabs that act on all of them. */
function useTvs(): [TvInfo[], () => void] {
  const [tvs, setTvs] = useState<TvInfo[]>([]);
  const load = useCallback(() => { tvHub.listTvs().then(setTvs).catch(() => undefined); }, []);
  useEffect(load, [load]);
  return [tvs, load];
}

export function Messages() {
  const [tvs] = useTvs();
  return (
    <>
      <Announce tvs={tvs} />
      <TvNotes tvs={tvs} />
    </>
  );
}

export function TvApp() {
  const [tvs, load] = useTvs();
  return (
    <>
      <Updates tvs={tvs} onChanged={load} />
      <TvIcons />
    </>
  );
}

/**
 * Device health (#123): every screen's health and Diagnose, then the TVs'
 * morning check-in and their last day, where the TV app is on.
 */
function Health() {
  const catalog = useFeatures();
  return (
    <>
      <DeviceHealthPage />
      {isOn(catalog, 'tv_app') ? <TvHealth /> : null}
    </>
  );
}

/** The Screens section's pages; the tab strip above is the shell's. */
export function Screens({ dashboards, tab, route, go, onProfilesChanged }: {
  dashboards: DashboardSummary[];
  tab: string;
  route: string[];
  go: (path: string) => void;
  onProfilesChanged?: () => void;
}) {
  const [page, arg] = route;
  // A TV's page is a drill-down from the list; its own "← back" returns.
  if (page === 'tv' && arg) return <TvEditor id={arg} onBack={() => go('')} />;
  if (page === 'panel' && arg) return <ScreenPage id={arg} tab={route[2]} dashboards={dashboards} go={go} />;
  // Small ESP32 touchscreens (#58): reached from Add a screen and from the list's rows.
  if (page === 'esp') return <Esp focus={arg} />;
  return tab === 'add' ? <AddScreen arg={arg} />
    : tab === 'health' ? <Health />
    : tab === 'eink' ? <Eink dashboards={dashboards} focus={arg} />
    : <ScreenList dashboards={dashboards} />;
}
