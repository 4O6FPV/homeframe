/**
 * Hearing a sound before choosing it. One player for the whole admin, so two
 * previews never play over each other: starting one stops the last. Each
 * button is its own owner — the same sound shown twice (the library and a
 * picker) says Stop only on the button that started it — and a button that
 * goes away while it plays stops it, so leaving the page leaves it quiet.
 */

import { useEffect, useId, useSyncExternalStore } from 'react';

import { Button } from '../ui/ad';
import { isolate } from '../../../src/core/format.js';

let audio: HTMLAudioElement | null = null;
/** Which button is playing (its owner token), or none. */
let owner: string | null = null;
const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Stop whatever preview is playing. */
export function stopPreview(): void {
  if (audio) {
    audio.pause();
    audio.currentTime = 0;
  }
  if (owner !== null) {
    owner = null;
    emit();
  }
}

/** Play `url` for `token`, stopping any other preview first. */
export function playPreview(token: string, url: string): void {
  stopPreview();
  audio ??= new Audio();
  const player = audio;
  player.src = url;
  player.onended = () => {
    if (owner === token) {
      owner = null;
      emit();
    }
  };
  owner = token;
  emit();
  // A browser that refuses (no codec, the file is gone) leaves the button saying Play again.
  const started = player.play() as Promise<void> | undefined;
  started?.catch(() => {
    if (owner === token) {
      owner = null;
      emit();
    }
  });
}

/** The playing owner, for tests and for a component that wants to know. */
export function usePlayingPreview(): string | null {
  return useSyncExternalStore(subscribe, () => owner, () => null);
}

/** Play / Stop for one sound. */
export function PreviewButton({ url, name, size = 'tiny' }: { url: string; name: string; size?: 'tiny' | 'sm' }) {
  const id = useId();
  const token = `${id}|${url}`;
  const playing = usePlayingPreview() === token;
  // Gone while playing (the form closed, the page changed): quiet.
  useEffect(() => () => {
    if (owner === token) stopPreview();
  }, [token]);
  return (
    <Button size={size} aria-pressed={playing} aria-label={`${playing ? 'Stop' : 'Play'} ${isolate(name)}`}
      onClick={() => (playing ? stopPreview() : playPreview(token, url))}>
      <span aria-hidden="true">{playing ? '■' : '▶'}</span> {playing ? 'Stop' : 'Play'}
    </Button>
  );
}
