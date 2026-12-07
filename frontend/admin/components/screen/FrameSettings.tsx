/**
 * A screen's Frame section (backend api/frames.py, docs/help/frames.md).
 *
 * A Frame is a screen that is a photo frame and nothing else: photos full
 * screen, a few quiet extras in a corner if the household wants them, dark at
 * night like any other screen. Nobody touches it, so what other screens set
 * with their board, their screensaver and their night form, a Frame sets here
 * (the server writes it onto the screen's policy: core/frames.py).
 *
 * Not a Frame: one sentence and "Make this screen a Frame", which saves the
 * defaults. A Frame: its form (saved together, like the night form), a row
 * that moves its photos on now, and "Stop being a Frame".
 *
 * Every word is in the admin catalog under `admin.frame.*`.
 */

import { useEffect, useState } from 'react';

import { api, type FrameAction, type FrameSettings, type FrameState, type PanelInfo } from '../../api';
import { useUnsaved } from '../../hooks/useUnsavedGuard';
import { tvHub, type TvAlbum } from '../../tvhub';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { EntityListPicker, EntityPicker } from '../EntityPicker';
import { Button, Check, Field, FieldGroup, FIELD_FLOW, Input, Note, Segmented, Select, Status } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { BestForScreen } from './BestForScreen';
import { LeaveOutPeople } from './LeaveOutPeople';
import { PhotoRulesFields } from './PhotoRulesFields';
import {
  corners, fits, fitsToScreen, intervals, intervalWords, nights, orders, presence, presenceWords, settingsToSave, transitions, withCurrent,
} from './frameChoices';

export function FrameSection({ panel, onChanged }: {
  panel: PanelInfo;
  /**
   * The screen as the server returned it after a change: became a Frame, saved,
   * or stopped. `said` is for the page's own status line: becoming a Frame and
   * stopping swap this section's form, and its status line with it.
   */
  onChanged: (next: PanelInfo, said?: string) => void;
}) {
  const { status, run, busy } = useAction();
  if (panel.frame) return <FrameForm key={panel.id} panel={panel} settings={panel.frame} onChanged={onChanged} />;
  return (
    <section aria-labelledby="frame-heading" className="grid gap-sm">
      <h2 className="hda-h2" id="frame-heading">{t('admin.frame.title')}</h2>
      <p className="m-0 max-w-(--measure)">{t('admin.frame.what')}</p>
      {panel.kind === 'fully' ? (
        <p className="hda-dim m-0">{t('admin.frame.fully')}</p>
      ) : (
        <div className="hda-row">
          <Button
            state={busy ? 'loading' : 'idle'}
            disabled={busy}
            onClick={() => run(t('admin.frame.make.busy'), async () => {
              const { defaults } = await api.getFrame(panel.id);
              const said = t('admin.frame.make.done', { name: isolate(panel.name) });
              onChanged(await api.putFrame(panel.id, defaults), said);
              return said;
            })}
          >
            {t('admin.frame.make.button')}
          </Button>
        </div>
      )}
      <Status status={status} />
    </section>
  );
}

function FrameForm({ panel, settings, onChanged }: {
  panel: PanelInfo;
  settings: FrameSettings;
  onChanged: (next: PanelInfo, said?: string) => void;
}) {
  const [draft, setDraft] = useState<FrameSettings>(settings);
  const [initial, setInitial] = useState<FrameSettings>(settings);
  const [state, setState] = useState<Pick<FrameState, 'paused' | 'page_dims' | 'house_night'> | null>(null);
  const [albums, setAlbums] = useState<TvAlbum[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const save = useAction();
  const control = useAction();
  const stop = useAction();
  const set = (patch: Partial<FrameSettings>) => setDraft((was) => ({ ...was, ...patch }));
  const setExtras = (patch: Partial<FrameSettings['extras']>) => setDraft((was) => ({ ...was, extras: { ...was.extras, ...patch } }));
  const changed = JSON.stringify(draft) !== JSON.stringify(initial);
  const name = isolate(panel.name);
  useUnsaved(changed, t('admin.frame.unsaved', { name }));

  useEffect(() => {
    api.getFrame(panel.id)
      .then(({ paused, page_dims, house_night }) => setState({ paused, page_dims, house_night }))
      .catch(() => setState(null));
    tvHub.listAlbums()
      .then((list) => setAlbums(Array.isArray(list) ? list : []))
      .catch((cause: Error) => { setAlbums([]); setFailure(t('admin.frame.albums.failed', { error: cause.message })); });
  }, [panel.id]);

  const halfDim = Boolean(draft.dim_start) !== Boolean(draft.dim_end);
  const halfNight = Boolean(draft.night_start) !== Boolean(draft.night_end);
  const toggleAlbum = (id: string) =>
    set({ albums: draft.albums.includes(id) ? draft.albums.filter((album) => album !== id) : [...draft.albums, id] });

  const send = (action: FrameAction, said: string) =>
    control.run(t('admin.frame.control.busy'), async () => {
      const result = await api.frameCommand(panel.id, action);
      setState((was) => ({ page_dims: false, house_night: true, ...was, paused: result.paused }));
      return result.delivered ? said : t('admin.frame.control.notConnected', { name });
    });

  const halfWindow = t('admin.frame.window.half');
  return (
    <section aria-labelledby="frame-heading" className="grid gap-md">
      <h2 className="hda-h2" id="frame-heading">{t('admin.frame.title')}</h2>
      <p className="m-0 max-w-(--measure)">{t('admin.frame.is')}</p>

      <div className="hda-row flex-wrap gap-sm" role="group" aria-label={t('admin.frame.control.label')}>
        <Button size="sm" disabled={control.busy} onClick={() => send('previous', t('admin.frame.control.previousDone'))}>
          {t('admin.frame.control.previous')}
        </Button>
        <Button size="sm" disabled={control.busy} onClick={() => send('next', t('admin.frame.control.nextDone'))}>
          {t('admin.frame.control.next')}
        </Button>
        {state?.paused ? (
          <Button size="sm" disabled={control.busy} onClick={() => send('resume', t('admin.frame.control.resumeDone'))}>
            {t('admin.frame.control.resume')}
          </Button>
        ) : (
          <Button size="sm" disabled={control.busy} onClick={() => send('pause', t('admin.frame.control.pauseDone'))}>
            {t('admin.frame.control.pause')}
          </Button>
        )}
      </div>
      <Status status={control.status} />

      <FieldGroup legend={t('admin.frame.photos.legend')}>
        <Field
          label={t('admin.frame.albums.label')}
          as="div"
          hint={draft.albums.length ? t('admin.frame.albums.hint') : t('admin.frame.albums.hintNone')}
          error={failure ?? undefined}
        >
          <div className="hda-row hda-wrap">
            {albums === null ? <span className="hda-dim">{t('admin.frame.albums.loading')}</span> : albums.map((album) => (
              <Check
                key={album.id}
                label={`${album.name} (${album.count})`}
                checked={draft.albums.includes(album.id)}
                onChange={() => toggleAlbum(album.id)}
              />
            ))}
          </div>
        </Field>
        <div className={FIELD_FLOW}>
          <Field label={t('admin.frame.interval.label')}>
            <Select
              value={draft.interval_seconds === null ? '' : String(draft.interval_seconds)}
              onChange={(event) => set({ interval_seconds: event.target.value ? Number(event.target.value) : null })}
            >
              <option value="">{t('admin.frame.interval.screensaver')}</option>
              {(draft.interval_seconds === null ? intervals() : withCurrent(intervals(), draft.interval_seconds, intervalWords))
                .map(([seconds, label]) => <option key={seconds} value={seconds}>{label}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.frame.transition.label')} hint={t('admin.frame.transition.hint')}>
            <Select value={draft.transition} onChange={(event) => set({ transition: event.target.value as FrameSettings['transition'] })}>
              {transitions().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.frame.fit.label')} hint={t('admin.frame.fit.hint')}>
            <Select value={draft.fit} onChange={(event) => set({ fit: event.target.value as FrameSettings['fit'] })}>
              {fits().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.frame.order.label')}>
            <Select value={draft.order} onChange={(event) => set({ order: event.target.value as FrameSettings['order'] })}>
              {orders().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          </Field>
          <Check label={t('admin.frame.pair')} checked={draft.pair_portraits} onChange={(event) => set({ pair_portraits: event.target.checked })} />
        </div>
        <Field label={t('admin.frame.videos.label')} hint={t('admin.frame.videos.hint')} as="div">
          <Check label={t('admin.frame.videos.include')} checked={draft.videos ?? false} onChange={(event) => set({ videos: event.target.checked })} />
        </Field>
        <LeaveOutPeople
          label={t('admin.frame.leaveOut.label')}
          hint={t('admin.frame.leaveOut.hint')}
          value={draft.leave_out ?? []}
          onChange={(ids) => set({ leave_out: ids })}
        />
        <PhotoRulesFields value={draft.rules} onChange={(rules) => set({ rules })} />
        <Field label={t('admin.frame.fitScreen.label')} hint={t('admin.frame.fitScreen.hint')}>
          <Select value={draft.fit_to_screen} onChange={(event) => set({ fit_to_screen: event.target.value as FrameSettings['fit_to_screen'] })}>
            {fitsToScreen().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </Field>
        <BestForScreen panelId={panel.id} />
      </FieldGroup>

      <FieldGroup legend={t('admin.frame.extras.legend')} hint={t('admin.frame.extras.hint')}>
        <div className="hda-row hda-wrap">
          <Check label={t('admin.frame.extras.time')} checked={draft.extras.time} onChange={(event) => setExtras({ time: event.target.checked })} />
          <Check label={t('admin.frame.extras.date')} checked={draft.extras.date} onChange={(event) => setExtras({ date: event.target.checked })} />
          <Check label={t('admin.frame.extras.weather')} checked={draft.extras.weather} onChange={(event) => setExtras({ weather: event.target.checked })} />
          <Check label={t('admin.frame.extras.nextEvent')} checked={draft.extras.next_event} onChange={(event) => setExtras({ next_event: event.target.checked })} />
          <Check
            label={t('admin.frame.extras.caption')}
            checked={draft.extras.caption}
            onChange={(event) => setExtras({ caption: event.target.checked, ...(event.target.checked ? {} : { caption_place: false }) })}
          />
        </div>
        {draft.extras.caption ? (
          <Check
            className="ms-lg"
            label={t('admin.frame.extras.place')}
            checked={draft.extras.caption_place}
            onChange={(event) => setExtras({ caption_place: event.target.checked })}
          />
        ) : null}
        <div className={FIELD_FLOW}>
          <Field label={t('admin.frame.corner.label')}>
            <Select value={draft.corner} onChange={(event) => set({ corner: event.target.value as FrameSettings['corner'] })}>
              {corners().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          </Field>
          {draft.extras.weather ? (
            <Field label={t('admin.frame.weather.label')} hint={t('admin.frame.weather.hint')} as="div">
              <EntityPicker label={t('admin.frame.extras.weather')} domains={['weather']} value={draft.weather} onChange={(id) => set({ weather: id })} />
            </Field>
          ) : null}
          {draft.extras.next_event ? (
            <Field label={t('admin.frame.calendars.label')} hint={t('admin.frame.calendars.hint')} as="div">
              <EntityListPicker
                label={t('admin.frame.calendars.picker')}
                domains={['calendar']}
                value={draft.calendars}
                onChange={(ids) => set({ calendars: ids.slice(0, 8) })}
              />
            </Field>
          ) : null}
        </div>
      </FieldGroup>

      <FieldGroup legend={t('admin.frame.dim.legend')}>
        {state?.page_dims ? <Note>{t('admin.frame.dim.page')}</Note> : null}
        <div className={FIELD_FLOW}>
          <Field label={t('admin.frame.dim.day')}>
            <Input type="number" min={1} max={100} value={draft.brightness}
              onChange={(event) => set({ brightness: clamp(event.target.value, 1, 100, 100) })} />
          </Field>
          <div className="hda-fields hda-fields--pair flex-[0_1_20rem]">
            <Field label={t('admin.frame.dim.from')}>
              <Input type="time" value={draft.dim_start ?? ''} onChange={(event) => set({ dim_start: event.target.value || null })} />
            </Field>
            <Field label={t('admin.frame.window.until')} error={halfDim ? halfWindow : undefined}>
              <Input type="time" aria-label={t('admin.frame.dim.until')} value={draft.dim_end ?? ''} onChange={(event) => set({ dim_end: event.target.value || null })} />
            </Field>
          </div>
          <Field label={t('admin.frame.dim.level')}>
            <Input type="number" min={5} max={100} value={draft.dim_level}
              onChange={(event) => set({ dim_level: clamp(event.target.value, 5, 100, 40) })} />
          </Field>
        </div>
      </FieldGroup>

      <FieldGroup legend={t('admin.frame.night.legend')}>
        <Field label={t('admin.frame.night.label')} as="div">
          <Segmented label={t('admin.frame.night.label')} value={draft.night} options={nights()} onChange={(night) => set({ night })} />
        </Field>
        {draft.night !== 'on' ? (
          <>
            <div className={FIELD_FLOW}>
              <div className="hda-fields hda-fields--pair flex-[0_1_20rem]">
                <Field label={t('admin.frame.night.from')}>
                  <Input type="time" value={draft.night_start ?? ''} onChange={(event) => set({ night_start: event.target.value || null })} />
                </Field>
                <Field label={t('admin.frame.window.until')} error={halfNight ? halfWindow : undefined}>
                  <Input type="time" aria-label={t('admin.frame.night.until')} value={draft.night_end ?? ''} onChange={(event) => set({ night_end: event.target.value || null })} />
                </Field>
              </div>
              {draft.night === 'dim' ? (
                <Field label={t('admin.frame.night.level')}>
                  <Input type="number" min={1} max={100} value={draft.night_level}
                    onChange={(event) => set({ night_level: clamp(event.target.value, 1, 100, 15) })} />
                </Field>
              ) : null}
            </div>
            <Field
              label={t('admin.frame.house.label')}
              as="div"
              hint={state && !state.house_night ? t('admin.frame.house.none') : t('admin.frame.house.hint')}
            >
              <Check
                label={t('admin.frame.house.follow')}
                checked={draft.follow_house_night}
                onChange={(event) => set({ follow_house_night: event.target.checked })}
              />
            </Field>
            <Field label={t('admin.frame.house.own')} as="div" hint={t('admin.frame.house.ownHint')}>
              <EntityPicker
                label={t('admin.frame.house.ownPicker')}
                domains={['input_select', 'sensor', 'binary_sensor', 'input_boolean']}
                value={draft.night_entity ?? null}
                onChange={(id) => set({ night_entity: id ?? null })}
              />
            </Field>
          </>
        ) : null}
      </FieldGroup>

      <FieldGroup legend={t('admin.frame.presence.legend')}>
        <Field
          label={t('admin.frame.presence.label')}
          hint={panel.room_id ? t('admin.frame.presence.hint') : t('admin.frame.presence.noRoom')}
        >
          <Select value={String(draft.presence_minutes)} onChange={(event) => set({ presence_minutes: Number(event.target.value) })}>
            {withCurrent(presence(), draft.presence_minutes, presenceWords)
              .map(([minutes, label]) => <option key={minutes} value={minutes}>{label}</option>)}
          </Select>
        </Field>
      </FieldGroup>

      <div className="hda-row">
        <Button
          variant="primary"
          disabled={!changed || halfDim || halfNight || save.busy}
          state={save.busy ? 'loading' : 'idle'}
          onClick={() => save.run(t('admin.frame.save.busy'), async () => {
            const next = await api.putFrame(panel.id, settingsToSave(draft));
            const saved = next.frame ?? settingsToSave(draft);
            setDraft(saved);
            setInitial(saved);
            onChanged(next);
            return t('admin.frame.save.done', { name });
          })}
        >
          {save.busy ? t('admin.frame.save.busy') : t('admin.frame.save.button')}
        </Button>
        <Status status={save.status} className="hda-grow" />
      </div>

      <div className="hda-row">
        <Button
          variant="danger"
          disabled={stop.busy}
          onClick={async () => {
            if (!(await confirmDialog({
              title: t('admin.frame.stop.title', { name }),
              body: t('admin.frame.stop.body'),
              action: t('admin.frame.stop.button'),
            }))) return;
            await stop.run(t('admin.frame.stop.busy'), async () => {
              const said = t('admin.frame.stop.done', { name });
              onChanged(await api.deleteFrame(panel.id), said);
              return said;
            });
          }}
        >
          {t('admin.frame.stop.button')}
        </Button>
        <Status status={stop.status} className="hda-grow" />
      </div>
    </section>
  );
}

/** A typed number kept in the server's range; empty or nonsense is the default. */
function clamp(typed: string, min: number, max: number, fallback: number): number {
  const value = Math.round(Number(typed));
  if (!typed.trim() || !Number.isFinite(value)) return fallback;
  return Math.min(max, Math.max(min, value));
}
