import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

/**
 * The class combiner every shadcn/ui component imports (`cn`).
 *
 * `clsx` folds conditionals; `twMerge` resolves utility conflicts so a caller
 * passing `className="p-2"` actually overrides a component's own `p-4` instead
 * of losing the coin-flip of source order.
 */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * Put text on the clipboard; true only if it got there.
 *
 * The admin is served over plain http on the LAN, where browsers withhold
 * `navigator.clipboard`, so the old select-and-copy path stands behind it. A
 * caller says "copied" on true and "select it and copy" on false — never
 * "copied" for a one-time token that is not on the clipboard.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to the old way */
  }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  try {
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

/** The first letter upper-cased: server reasons are written to follow "because". */
export function capitalise(text: string): string {
  return text ? text[0]!.toUpperCase() + text.slice(1) : text;
}

/** Bring a form's first field into view and focus it: what an empty list's action does. */
export function goTo(id: string): void {
  const el = document.getElementById(id);
  el?.scrollIntoView?.({ block: 'center' });
  el?.focus?.();
}
