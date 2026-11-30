/**
 * The Alarms sheet (window-bedside.js opens it): every alarm with its time,
 * its days and label, a switch to turn each on or off, Skip next on a
 * repeating one, and the form to add or change one (window-alarm-form.js).
 *
 * Only what a bedside needs: the rest of an alarm (sound, rise, volume,
 * snooze, wake lights, whose it is, where it rings) is set in the admin, and
 * a quiet line under the list says where.
 *
 * The list follows the server's state (core/alarms.js): an alarm set on the
 * phone appears here as it is saved. The form does not: a push while somebody
 * is half-way through choosing a time must not throw their choice away, so it
 * keeps its draft until Save or Cancel and the list catches up after.
 */

import { alarmById, getAlarms, onAlarms, setAlarms } from '../core/alarms.js';
import { el } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { alarmForm, daysSummary, draftOf, newDraft, timeText } from './window-alarm-form.js';
import { chip, chips, switchButton } from './window-parts.js';

export const ADMIN_HINT = 'Sounds, wake lights and more are in the admin under Alarms';

/**
 * The sheet, as window-open.js `openBuilt` takes it. `w` is the window face's
 * shared state; its live context carries the api and this panel's id.
 */
export function alarmsSheet(w) {
  const live = w.live;
  const panelId = live.panelId ?? null;
  const body = el('div', { class: 'hd-alarms' });
  let form = null;

  const said = (error) => w.showNote?.(error?.message || 'That did not go through', 'warning');

  async function send(request) {
    try {
      const reply = await request();
      if (reply) setAlarms(reply);
      return true;
    } catch (error) {
      said(error);
      return false;
    }
  }

  function alarmRow(alarm) {
    const voice = alarm.source === 'voice';
    const toggle = switchButton(`${isolate(alarm.label) || 'Alarm'} on or off`, () => {
      const enabled = alarm.enabled === false;
      toggle.classList.toggle('is-on', enabled);
      send(() => live.api.alarmUpdate(alarm.id, { enabled }));
    });
    toggle.classList.toggle('is-on', alarm.enabled !== false);
    const details = [daysSummary(alarm.days), isolate(alarm.label), voice ? 'Set by voice' : null].filter(Boolean).join(' · ');
    // A voice alarm follows Home Assistant's helper: snooze, dismiss or delete only.
    const skip = !voice && alarm.enabled !== false && alarm.days?.length
      ? chip(alarm.skip_next ? 'Skipping next' : 'Skip next', () => send(() => live.api.alarmAction(alarm.id, 'skip-next')))
      : null;
    if (skip) {
      skip.classList.add('hd-alarms__skip');
      skip.classList.toggle('is-solid', Boolean(alarm.skip_next));
      skip.setAttribute('aria-pressed', String(Boolean(alarm.skip_next)));
      skip.dataset.skip = alarm.id;
    }
    return el('div', {
      class: ['hd-alarms__row', alarm.enabled === false ? 'is-off' : null],
      attrs: { 'data-alarm': alarm.id },
      children: [
        el('button', {
          class: 'hd-alarms__open',
          attrs: { type: 'button', 'data-control': '', 'aria-label': `Change the ${timeText(alarm.time)} alarm` },
          children: [
            el('b', { class: 'hd-alarms__time', text: timeText(alarm.time) }),
            el('span', { class: 'hd-alarms__details', text: details }),
          ],
          on: { click: () => openForm(draftOf(alarm), alarm) },
        }),
        skip,
        voice ? null : toggle,
      ].filter(Boolean),
    });
  }

  function paintList() {
    form?.stop();
    form = null;
    const alarms = getAlarms().alarms.slice().sort((a, b) => String(a.time).localeCompare(String(b.time)));
    const add = chip('Add alarm', () => openForm(newDraft()), { solid: true });
    add.dataset.add = '';
    body.replaceChildren(
      alarms.length
        ? el('div', { class: 'hd-alarms__list', children: alarms.map(alarmRow) })
        : el('div', { class: 'hd-alarms__empty', text: 'No alarms yet' }),
      chips([add], 'hd-alarms__actions'),
      el('div', { class: 'hd-alarms__hint', text: ADMIN_HINT }),
    );
  }

  function openForm(draft, before = null) {
    form = alarmForm({
      draft,
      before,
      onSave: async (request) => {
        // Nothing changed: nothing to send.
        if (draft.id && !Object.keys(request).length) {
          paintList();
          return;
        }
        // A new alarm rings here: the server would say so for a panel anyway,
        // and says whose it is by this screen (the admin's person_by_panel).
        if (!draft.id && panelId) request.panels = [String(panelId)];
        const ok = await send(() => (draft.id ? live.api.alarmUpdate(draft.id, request) : live.api.alarmCreate(request)));
        if (ok) paintList();
      },
      onDelete: async () => {
        if (await send(() => live.api.alarmDelete(draft.id))) paintList();
      },
      onCancel: paintList,
    });
    form.alarmId = draft.id;
    body.replaceChildren(form.root);
  }

  // The list keeps up with every screen; an open form keeps its draft —
  // unless its alarm was deleted elsewhere, when there is nothing left to edit.
  const stop = onAlarms(() => {
    if (!form) paintList();
    else if (form.alarmId && !alarmById(form.alarmId)) paintList();
  });
  paintList();

  const built = {
    title: 'Alarms',
    icon: 'clockOutline',
    sections: [body],
    // The form's time and days sit side by side on a landscape tablet.
    wide: true,
    paint: () => {},
    destroy: () => {
      stop();
      form?.stop();
    },
    // For the tests and the face: the list again, and a form for a new alarm.
    showList: paintList,
    addAlarm: () => openForm(newDraft()),
    body,
  };
  return built;
}
