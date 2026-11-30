/**
 * A theme colour as the theme file holds it: `oklch(L% C H [/ a])`, and
 * nothing else (backend themes/color.py, the same strict shape). The editor
 * moves L, C and H on sliders and writes the canonical string back, so it can
 * only ever write a value the schema takes.
 */

export interface Oklch { l: number; c: number; h: number; a: number }

const OKLCH = /^oklch\(\s*(\d{1,3}(?:\.\d+)?)%\s+(\d(?:\.\d+)?)\s+(\d{1,3}(?:\.\d+)?)(?:\s*\/\s*(0(?:\.\d+)?|1(?:\.0+)?))?\s*\)$/;

export const LIMITS = { l: [0, 100], c: [0, 0.4], h: [0, 360] } as const;

export function parseOklch(value: string | undefined | null): Oklch | null {
  const match = OKLCH.exec(String(value ?? '').trim());
  if (!match) return null;
  const l = Number(match[1]);
  const c = Number(match[2]);
  const h = Number(match[3]);
  const a = match[4] === undefined ? 1 : Number(match[4]);
  if (l > 100 || c > 0.4 || h > 360) return null;
  return { l, c, h, a };
}

const trim = (x: number, places: number) => {
  const s = x.toFixed(places).replace(/\.?0+$/, '');
  return s === '' || s === '-0' ? '0' : s;
};

const clamp = (x: number, [lo, hi]: readonly [number, number]) => Math.min(hi, Math.max(lo, x));

/** Back to the canonical string, clamped to the schema's ranges. */
export function formatOklch({ l, c, h, a }: Oklch): string {
  const base = `oklch(${trim(clamp(l, LIMITS.l), 1)}% ${trim(clamp(c, LIMITS.c), 3)} ${trim(clamp(h, LIMITS.h), 1)}`;
  return a < 1 ? `${base} / ${trim(a, 3)})` : `${base})`;
}

/** The colour with one channel moved. */
export function withChannel(value: string, channel: 'l' | 'c' | 'h', next: number): string {
  const parsed = parseOklch(value) ?? { l: 50, c: 0, h: 0, a: 1 };
  return formatOklch({ ...parsed, [channel]: next });
}

/** The slider's own track: the colour swept along that one channel. */
export function channelTrack(value: string, channel: 'l' | 'c' | 'h'): string {
  const p = parseOklch(value) ?? { l: 50, c: 0, h: 0, a: 1 };
  const stops = channel === 'h' ? [0, 60, 120, 180, 240, 300, 360] : channel === 'l' ? [0, 25, 50, 75, 100] : [0, 0.1, 0.2, 0.3, 0.4];
  const at = (x: number) => formatOklch({ ...p, a: 1, [channel]: x });
  return `linear-gradient(to right, ${stops.map(at).join(', ')})`;
}
