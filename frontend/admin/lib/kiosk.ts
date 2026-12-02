/**
 * Screens adopted with the kiosk app they already run (#51): the apps' names
 * (product names, in the catalog so no file holds English) and how such a
 * screen is described.
 */

import type { AdoptedKioskApp, PanelInfo } from '../api';
import { t } from '../../src/core/i18n.js';

const APPS: AdoptedKioskApp[] = ['freekiosk', 'panel_assistant', 'touchkio', 'wallpanel'];

/** The help article for each app (docs/help). */
export const KIOSK_APP_HELP: Record<AdoptedKioskApp, string> = {
  freekiosk: 'freekiosk',
  panel_assistant: 'panel-assistant',
  touchkio: 'touchkio',
  wallpanel: 'wallpanel',
};

export function isAdopted(panel: Pick<PanelInfo, 'kind'>): boolean {
  return panel.kind === 'kiosk';
}

export function kioskAppName(panel: Pick<PanelInfo, 'kiosk_app'>): string {
  const app = panel.kiosk_app;
  return app && APPS.includes(app) ? t(`admin.kiosk.appName.${app}`) : app ?? '';
}

/** "Tablet (FreeKiosk)", "Wall screen (TouchKio)": the kind line of an adopted screen. */
export function kioskKindLine(panel: Pick<PanelInfo, 'kiosk_app'>): string {
  return panel.kiosk_app === 'touchkio'
    ? t('admin.kiosk.kindLine.wall', { app: kioskAppName(panel) })
    : t('admin.kiosk.kindLine.tablet', { app: kioskAppName(panel) });
}
