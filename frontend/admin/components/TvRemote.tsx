/**
 * A remote for one TV from a phone or a computer: its live picture, a D-pad,
 * the media keys, and typing.
 *
 * It drives the TV over the server's ADB connection, so it works when the real
 * remote is lost down the sofa and when Homeframe itself is not running — but
 * not for the TV's volume, which is infrared from the Harmony / SofaBaton.
 * The picture refreshes every couple of seconds while "Live picture" is on,
 * and half a second after every press so the result shows.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '../api';
import { tvHub, type TvInfo } from '../tvhub';
import { Button, Check, Input } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { withBase } from '../lib/base';
import { t } from '../../src/core/i18n.js';

const LIVE_MS = 2500;
const AFTER_PRESS_MS = 500;

/** A computer keyboard drives the TV too. */
const KEYBOARD: Record<string, string> = {
  ArrowUp: 'up',
  ArrowDown: 'down',
  ArrowLeft: 'left',
  ArrowRight: 'right',
  Enter: 'ok',
  Escape: 'back',
  Backspace: 'back',
};

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : String(error instanceof Error ? error.message : error);
}

/** One remote button. A right-click (or a long touch) is a long press. */
function Key({
  k,
  label,
  onPress,
  children,
}: {
  k: string;
  label: string;
  onPress: (key: string, long?: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      className="min-h-11 min-w-14 justify-center in-[.hda-dpad]:size-full"
      aria-label={label}
      onClick={() => onPress(k)}
      onContextMenu={(event) => {
        event.preventDefault();
        onPress(k, true);
      }}
    >
      {children}
    </Button>
  );
}

export function TvRemote({ tv, onClose }: { tv: Pick<TvInfo, 'id' | 'name'>; onClose: () => void }) {
  const [shot, setShot] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [live, setLive] = useState(true);
  const after = useRef<ReturnType<typeof setTimeout>>(undefined);
  /** The picture's object URL, owned here so it is revoked exactly once. */
  const shotUrl = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const blob = await tvHub.screen(tv.id);
      const url = URL.createObjectURL(blob);
      if (shotUrl.current) URL.revokeObjectURL(shotUrl.current);
      shotUrl.current = url;
      setShot(url);
      setError(null);
    } catch (cause) {
      setError(message(cause) || 'No picture');
    }
  }, [tv.id]);

  useEffect(() => {
    refresh();
    if (!live) return undefined;
    const timer = setInterval(refresh, LIVE_MS);
    return () => clearInterval(timer);
  }, [refresh, live]);

  // The last picture's object URL, and the pending after-press refresh, go
  // with the remote.
  useEffect(() => () => {
    clearTimeout(after.current);
    if (shotUrl.current) URL.revokeObjectURL(shotUrl.current);
  }, []);

  const soon = useCallback(() => {
    clearTimeout(after.current);
    after.current = setTimeout(refresh, AFTER_PRESS_MS);
  }, [refresh]);

  const press = useCallback(async (key: string, long = false) => {
    try {
      await tvHub.remoteKey(tv.id, key, long);
    } catch (cause) {
      setError(message(cause));
    }
    soon();
  }, [tv.id, soon]);

  const send = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!text) return;
    try {
      await tvHub.remoteText(tv.id, text);
      setText('');
    } catch (cause) {
      setError(message(cause));
    }
    soon();
  };

  // The keyboard drives the TV only while the remote has focus: listening on
  // the whole page sent Enter on any button, Escape in a dialog and the arrows
  // in a menu to the TV (and with two remotes open, to both).
  const region = useRef<HTMLDivElement>(null);
  useEffect(() => region.current?.focus(), []);
  const onKey = (event: React.KeyboardEvent) => {
    const target = event.target as HTMLElement;
    // Typing in a field is typing, not driving the TV; Enter or Space on one of
    // the remote's own buttons presses that button.
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
    if (target.tagName === 'BUTTON' && (event.key === 'Enter' || event.key === ' ')) return;
    const key = KEYBOARD[event.key];
    if (!key) return;
    event.preventDefault();
    press(key);
  };

  return (
    <div
      ref={region}
      className="hda-surface grid gap-md focus-visible:[box-shadow:var(--ring)] focus-visible:outline-none"
      role="region"
      aria-label={`${isolate(tv.name)} remote`}
      tabIndex={-1}
      onKeyDown={onKey}
    >
      <div className="hda-row">
        <strong>{t('admin.tvRemote.title', { name: tv.name })}</strong>
        <span className="hda-grow" />
        <Check label="Live picture" checked={live} onChange={(event) => setLive(event.target.checked)} />
        <Button size="tiny" onClick={onClose}>Close</Button>
      </div>
      {/* The picture beside the keys; under them on a narrow screen. */}
      <div className="grid grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] items-start gap-md max-[760px]:grid-cols-1">
        <figure className="m-0 grid gap-xs">
          {shot ? (
            <img className="block h-auto w-full cursor-pointer rounded-(--radius-chip) border border-rule bg-ink" src={withBase(shot)} alt={`What's on the ${tv.name} TV`} onClick={refresh} />
          ) : (
            <div className="hda-dim hda-small grid aspect-video place-items-center rounded-(--radius-chip) bg-paper-3">{error || 'Loading picture…'}</div>
          )}
          {shot && error ? <figcaption className="m-0 text-xs text-warn">{error}</figcaption> : null}
        </figure>
        <div className="hda-stack hda-stack--tight">
          <div className="hda-dpad grid grid-cols-[repeat(3,64px)] grid-rows-[repeat(3,56px)] justify-center gap-1.5">
            <span />
            <Key k="up" label="Up" onPress={press}>▲</Key>
            <span />
            <Key k="left" label="Left" onPress={press}>◀</Key>
            <Key k="ok" label="OK" onPress={press}>OK</Key>
            <Key k="right" label="Right" onPress={press}>▶</Key>
            <span />
            <Key k="down" label="Down" onPress={press}>▼</Key>
            <span />
          </div>
          <div className="flex flex-wrap justify-center gap-xs">
            <Key k="back" label="Back" onPress={press}>Back</Key>
            <Key k="home" label="Home" onPress={press}>Home</Key>
            <Key k="menu" label="Menu (settings)" onPress={press}>Menu</Key>
          </div>
          <div className="flex flex-wrap justify-center gap-xs">
            <Key k="rewind" label="Rewind" onPress={press}>⏪</Key>
            <Key k="playpause" label="Play or pause" onPress={press}>⏯</Key>
            <Key k="forward" label="Fast forward" onPress={press}>⏩</Key>
          </div>
          <div className="flex flex-wrap justify-center gap-xs">
            <Key k="wake" label="Wake the TV" onPress={press}>Wake</Key>
            <Key k="sleep" label="Put the TV to sleep" onPress={press}>Sleep</Key>
          </div>
          <form className="hda-row" onSubmit={send}>
            <Input
              className="hda-grow w-auto flex-[1_1_14rem]"
              value={text}
              placeholder="Type on the TV…"
              aria-label="Text to type on the TV"
              onChange={(event) => setText(event.target.value)}
            />
            <Button type="submit" disabled={!text}>Send</Button>
          </form>
          <p className="hda-dim hda-small">Hold (right-click) a button for a long press. Arrow keys and Enter work on a computer.</p>
        </div>
      </div>
    </div>
  );
}
