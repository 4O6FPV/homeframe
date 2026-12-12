/**
 * A screen's Device tab: which device it is, and its own controls (#148).
 *
 * For a screen that is a device somebody already owned (a Sonoff NSPanel Pro,
 * a Shelly Wall Display, a Frameo frame): choosing it here draws the screen
 * at the device's tier, and keeps its known limits beside it.
 *
 * "Its own controls" are the relays, buttons and sensors built into the
 * device, as the Home Assistant entities its own integration made. Homeframe
 * never drives them itself: linking them here offers the relays and readings
 * as tiles on the room's board (Rooms → the room → Window), through Home
 * Assistant. A button's presses are for Home Assistant's automations.
 *
 * They are picked from Home Assistant's entities (EntityListPicker), never
 * typed. A house without Home Assistant has none to pick: the field says so.
 */

import { useEffect, useState } from 'react';

import { api, type PanelInfo } from '../../api';
import type { OwnedDevice } from '../../api/panels';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { EntityListPicker } from '../EntityPicker';
import { Button, Select, Status } from '../ui/ad';

/** The kinds of entity a screen can have of its own (models/panel.py OWN_ENTITY_DOMAINS). */
export const OWN_DOMAINS = ['switch', 'light', 'cover', 'fan', 'climate', 'button', 'event', 'sensor', 'binary_sensor'];
const MAX = 12;

export function OwnDevice({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const [devices, setDevices] = useState(null as OwnedDevice[] | null);
  const [ids, setIds] = useState(panel.own_entities ?? []);
  // null until known; a house without Home Assistant has no entities to pick.
  const [hasHa, setHasHa] = useState(null as boolean | null);
  const model = useAction();
  const own = useAction();
  useEffect(() => {
    let live = true;
    // Screens that can be one: the ones a page or the app can be put on.
    Promise.resolve()
      .then(() => api.ownedDevices())
      .then((body) => { if (live) setDevices((body?.devices ?? []).filter((one) => one.way !== 'none')); })
      .catch(() => { if (live) setDevices([]); });
    Promise.resolve()
      .then(() => api.standalone())
      .then((state) => { if (live) setHasHa(state?.ha_configured !== false); })
      .catch(() => { if (live) setHasHa(true); });
    return () => { live = false; };
  }, []);

  const device = devices?.find((one) => one.id === panel.device_model) ?? null;
  const problem = ids.length > MAX ? t('admin.owned.own.tooMany', { max: MAX }) : null;
  const changed = ids.join('\n') !== (panel.own_entities ?? []).join('\n');

  const choose = (next: string) => {
    void model.run(t('admin.owned.saving'), async () => {
      const saved = await api.updatePanel(panel.id, { device_model: next || null }, panel.revision);
      onChanged();
      return t(saved.device_model ? 'admin.owned.device.saved' : 'admin.owned.device.cleared', { name: isolate(saved.name) });
    });
  };

  const save = () => {
    void own.run(t('admin.owned.saving'), async () => {
      const saved = await api.updatePanel(panel.id, { own_entities: ids }, panel.revision);
      setIds(saved.own_entities ?? []);
      onChanged();
      return t('admin.owned.own.saved', { count: (saved.own_entities ?? []).length });
    });
  };

  return (
    <div className="hda-stack" data-own-device={panel.device_model ?? ''}>
      <div className="hda-frow">
        <label className="hda-frow__label" htmlFor={`own-device-${panel.id}`}>{t('admin.owned.device.label')}</label>
        <div className="hda-frow__control">
          <Select
            id={`own-device-${panel.id}`}
            value={panel.device_model ?? ''}
            disabled={model.busy || devices === null}
            onChange={(event) => choose(event.target.value)}
          >
            <option value="">{t('admin.owned.device.none')}</option>
            {(devices ?? []).map((one) => <option key={one.id} value={one.id}>{one.name}</option>)}
          </Select>
          <p className="hda-frow__from">{t('admin.owned.device.hint')}</p>
          {device ? (
            <ul className="m-0 grid gap-2xs max-w-(--measure)" data-own-limits="">
              <li className="hda-frow__from">{t('admin.owned.untested')}</li>
              {device.limits.map((limit) => <li key={limit} className="hda-frow__from">{limit}</li>)}
            </ul>
          ) : null}
          <Status status={model.status} />
        </div>
      </div>
      <div className="hda-frow" data-own-entities="">
        <span className="hda-frow__label">{t('admin.owned.own.label')}</span>
        <div className="hda-frow__control">
          {hasHa === false ? (
            <p className="hda-frow__from" data-own-no-ha="">{t('admin.owned.own.noHa')}</p>
          ) : (
            <>
              <EntityListPicker
                label={t('admin.owned.own.pick')}
                domains={OWN_DOMAINS}
                value={ids}
                onChange={setIds}
              />
              <p className="hda-frow__from">{t('admin.owned.own.hint')}</p>
              {device ? <p className="hda-frow__from" data-own-entities-of="">{device.entities}</p> : null}
              {problem ? <p className="hda-frow__from" role="alert">{problem}</p> : null}
              <div className="hda-row">
                <Button size="sm" variant="primary" disabled={!changed || Boolean(problem) || own.busy}
                  state={own.busy ? 'loading' : 'idle'} onClick={save}>
                  {t('admin.owned.own.save')}
                </Button>
              </div>
              <Status status={own.status} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
