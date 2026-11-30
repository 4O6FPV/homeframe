/** What a shared board's tile kinds are called (backend packages/schema.py WIDGETS). */

const WIDGET_NAMES: Record<string, string> = {
  lights: 'Lights',
  blinds: 'Blinds',
  garage: 'Garage door',
  speaker: 'Speaker',
  tv: 'TV',
  climate: 'Heating',
  fan: 'Fan',
  timer: 'Timer',
  camera: 'Camera',
};

/** "Lights"; a kind this Homeframe doesn't have is named as it is. */
export function widgetName(widget: string): string {
  return WIDGET_NAMES[widget] ?? widget;
}

/** A `.homeframe` file for the browser to save. */
export function downloadPackage(fileName: string, document: unknown): void {
  const blob = new Blob([`${JSON.stringify(document, null, 2)}\n`], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const anchor = window.document.createElement('a');
  anchor.href = url;
  anchor.download = fileName;
  // In the document, and revoked later: some browsers cancel a download
  // whose link is detached or whose URL is gone by the time it starts.
  anchor.hidden = true;
  window.document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
