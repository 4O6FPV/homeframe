/**
 * Screens → Device health (#123): every screen's health on one page, the way
 * an appliance's settings page shows its devices.
 *
 * A summary line first ("8 screens, 1 needs attention."), then the screens as
 * cards, trouble first unless another order is chosen, and a filter to show
 * only those that need attention. Each card (HealthCard.tsx) has its facts and
 * its Diagnose button. Read from GET /api/device-health (backend
 * api/device_health.py) every 15 seconds: a "last seen" read once goes stale.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type DeviceHealthFleet, type RoomInfo } from '../../api';
import { filterScreens, sortScreens, summaryLine, type HealthFilter, type HealthSort } from '../../lib/deviceHealth';
import { t } from '../../../src/core/i18n.js';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Empty, EmptyState, Field, Segmented, Select, Status } from '../ui/ad';
import { HealthCard } from './HealthCard';

const POLL_MS = 15_000;

export function DeviceHealthPage() {
  const [fleet, setFleet] = useState<DeviceHealthFleet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [filter, setFilter] = useState<HealthFilter>('all');
  const [sort, setSort] = useState<HealthSort>('trouble');

  const load = useCallback(() => {
    api.deviceHealth()
      .then((found) => { setFleet(found); setError(null); })
      .catch((cause: Error) => setError(t('admin.health.error', { message: cause.message })));
  }, []);
  useEffect(() => {
    load();
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const roomName = (id: string | null) => (id ? rooms.find((room) => room.id === id)?.name ?? null : null);
  const screens = fleet ? sortScreens(filterScreens(fleet.screens, filter), sort) : [];
  const summary = fleet ? summaryLine(fleet.screens) : null;

  return (
    <Section
      id="device-health"
      title={t('admin.health.title')}
      hint={<>{t('admin.health.hint')} <HelpLink article="device-health">{t('admin.health.help')}</HelpLink></>}
    >
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      {!fleet ? (
        error ? null : <Empty nothingToDo>{t('admin.health.loading')}</Empty>
      ) : fleet.screens.length === 0 ? (
        <EmptyState
          title={t('admin.health.empty.title')}
          action={<a className="hda-btn hda-btn--primary" href="#/screens/add">{t('admin.health.empty.action')}</a>}
        >
          {t('admin.health.empty.why')}
        </EmptyState>
      ) : (
        <div className="grid gap-md">
          <div className="hda-row flex-wrap items-end gap-md">
            <p className="m-0 grid gap-3xs" data-health-summary="">
              <strong className="text-md">{summary?.line}</strong>
              {summary?.setup ? <span className="text-sm text-ink-2">{summary.setup}</span> : null}
            </p>
            <span className="hda-grow" />
            <Segmented
              label={t('admin.health.filter.label')}
              value={filter}
              onChange={setFilter}
              options={[
                { value: 'all', label: t('admin.health.filter.all') },
                { value: 'trouble', label: t('admin.health.filter.trouble') },
                { value: 'fine', label: t('admin.health.filter.fine') },
              ]}
            />
            <Field label={t('admin.health.sort.label')}>
              <Select value={sort} onChange={(event) => setSort(event.target.value as HealthSort)}>
                <option value="trouble">{t('admin.health.sort.trouble')}</option>
                <option value="name">{t('admin.health.sort.name')}</option>
                <option value="seen">{t('admin.health.sort.seen')}</option>
              </Select>
            </Field>
          </div>
          {screens.length === 0 ? (
            <Empty nothingToDo>
              {filter === 'trouble' ? t('admin.health.none.trouble') : t('admin.health.none.fine')}
            </Empty>
          ) : (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,22rem),1fr))] items-start gap-md">
              {screens.map((screen) => (
                <HealthCard
                  key={`${screen.source}:${screen.id}`}
                  screen={screen}
                  roomName={roomName(screen.room_id)}
                  onChanged={load}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </Section>
  );
}
