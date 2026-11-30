/**
 * The gallery's live frames: each theme card can draw the real runtime (a whole
 * board in an iframe), and eleven of them at once cost the admin's machine more
 * than the page is worth. A card asks for a slot; it gets one while it is in
 * view, and at most MAX_LIVE cards hold one at a time. The rest show the
 * theme's own colours until their turn.
 *
 * Who gets a slot: a card that already has one keeps it while it stays in view
 * (no reload as the page scrolls a little); free slots go to visible cards in
 * page order; a card pointed at (for HOVER_MS) or focused takes the slot of the card that has
 * held one longest, so the one you are looking at is always live.
 *
 * Without IntersectionObserver (old browsers, tests) every card counts as in
 * view, so the first MAX_LIVE are live.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useSyncExternalStore, type ReactNode } from 'react';

export const MAX_LIVE = 3;
/** How long a pointer rests on a card before it takes a live frame. */
export const HOVER_MS = 200;

interface Entry {
  el: HTMLElement;
  visible: boolean;
}

class SlotStore {
  private entries = new Map<number, Entry>();
  private live: number[] = [];
  private listeners = new Set<() => void>();
  private next = 1;

  constructor(private readonly max: number) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  isLive = (key: number) => this.live.includes(key);

  add(el: HTMLElement, visible: boolean): number {
    const key = this.next++;
    this.entries.set(key, { el, visible });
    this.settle();
    return key;
  }

  remove(key: number) {
    this.entries.delete(key);
    this.settle();
  }

  seen(key: number, visible: boolean) {
    const entry = this.entries.get(key);
    if (!entry || entry.visible === visible) return;
    entry.visible = visible;
    this.settle();
  }

  /** Pointed at or focused: live now, in place of the slot held longest. */
  want(key: number) {
    if (!this.entries.has(key) || this.live.includes(key)) return;
    const kept = this.live.length >= this.max ? this.live.slice(1) : this.live;
    this.commit([...kept, key]);
  }

  private settle() {
    const visible = [...this.entries.entries()].filter(([, e]) => e.visible);
    const kept = this.live.filter((key) => this.entries.get(key)?.visible);
    const waiting = visible
      .filter(([key]) => !kept.includes(key))
      .sort(([, a], [, b]) => (a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))
      .map(([key]) => key);
    this.commit([...kept, ...waiting].slice(0, this.max));
  }

  private commit(next: number[]) {
    if (next.length === this.live.length && next.every((key, i) => key === this.live[i])) return;
    this.live = next;
    for (const listener of this.listeners) listener();
  }
}

const Slots = createContext<SlotStore | null>(null);

export function LiveSlots({ max = MAX_LIVE, children }: { max?: number; children: ReactNode }) {
  const store = useMemo(() => new SlotStore(max), [max]);
  return <Slots.Provider value={store}>{children}</Slots.Provider>;
}

/**
 * A card's claim on a live frame: put `ref` on the element whose visibility
 * counts. Outside a LiveSlots provider every frame is live.
 */
export function useLiveSlot<T extends HTMLElement>(): { ref: (el: T | null) => void; live: boolean } {
  const store = useContext(Slots);
  const key = useRef<number | null>(null);
  const cleanup = useRef<(() => void) | null>(null);

  const ref = useCallback((el: T | null) => {
    cleanup.current?.();
    cleanup.current = null;
    if (!store || !el) return;
    const observable = typeof IntersectionObserver !== 'undefined';
    const mine = store.add(el, !observable);
    key.current = mine;
    const want = () => store.want(mine);
    // A pointer resting on a card, not one crossing the grid (each take reloads a frame).
    let rest: ReturnType<typeof setTimeout> | null = null;
    const enter = () => { if (rest) clearTimeout(rest); rest = setTimeout(want, HOVER_MS); };
    const leave = () => { if (rest) clearTimeout(rest); rest = null; };
    el.addEventListener('pointerenter', enter);
    el.addEventListener('pointerleave', leave);
    const card = el.parentElement;
    card?.addEventListener('focusin', want);
    let observer: IntersectionObserver | null = null;
    if (observable) {
      observer = new IntersectionObserver((records) => {
        const last = records[records.length - 1];
        if (last) store.seen(mine, last.isIntersecting);
      }, { rootMargin: '120px 0px' });
      observer.observe(el);
    }
    cleanup.current = () => {
      observer?.disconnect();
      leave();
      el.removeEventListener('pointerenter', enter);
      el.removeEventListener('pointerleave', leave);
      card?.removeEventListener('focusin', want);
      store.remove(mine);
      key.current = null;
    };
  }, [store]);

  useEffect(() => () => { cleanup.current?.(); cleanup.current = null; }, []);

  const live = useSyncExternalStore(
    store?.subscribe ?? noSubscribe,
    () => (store ? key.current !== null && store.isLive(key.current) : true),
  );
  return { ref, live };
}

const noSubscribe = () => () => undefined;
