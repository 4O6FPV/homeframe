/**
 * The connection form that sets up a dependency, where Homeframe has one
 * (Settings → Connections). One table, so the Connections overview links to
 * the same form a feature's turn-on walk-through embeds: one form per setting.
 * A dependency that lives in Home Assistant (Bermuda, a car, mmWave sensors)
 * has no form here: it is set up there, and its help article says how.
 */

import type { ComponentType } from 'react';

import {
  Frigate, HaHooks, HomeAssistant, Immich, Mealie, Mqtt, MusicAssistant, Overseerr, Plex,
} from '../Connections';

export interface ConnectionForm {
  /** The section's id on Settings → Connections, for a link to it. */
  section: string;
  Form: ComponentType;
}

export const CONNECTION_FOR: Record<string, ConnectionForm> = {
  home_assistant: { section: 'connection-ha', Form: () => <HomeAssistant /> },
  frigate: { section: 'connection-frigate', Form: () => <Frigate /> },
  mqtt_broker: { section: 'connection-mqtt', Form: Mqtt },
  music_assistant: { section: 'connection-music', Form: MusicAssistant },
  overseerr: { section: 'connection-overseerr', Form: Overseerr },
  plex: { section: 'plex', Form: Plex },
  immich: { section: 'connection-immich', Form: Immich },
  mealie: { section: 'connection-mealie', Form: Mealie },
  ha_hook_scripts: { section: 'connection-ha-hooks', Form: HaHooks },
};
