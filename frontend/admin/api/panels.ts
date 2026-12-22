/** Admin API: panels, screensaver profiles, Fully Kiosk devices and provisioning. */

import type {
  FindResult, InstallChoices, InstallJob, ProbeResult, ProvisionCredentials, SignInResult,
} from '../types';
import { ifRevision, request, requestForm } from './http';
import type { BoardSource } from './household';
import type { FrameSettings, PhotoRules } from './frames';
import { withBase } from '../lib/base';

export const panelsApi = {
  // --- panels -----------------------------------------------------------
  listPanels: () => request<{ panels: PanelInfo[] }>('GET', '/api/panels'),
  /** What happened to this panel, newest first. */
  panelEvents: (id: string, limit = 100) =>
    request<{ events: PanelEvent[] }>('GET', `/api/panels/${encodeURIComponent(id)}/events?limit=${limit}`),
  /** Ask for a fresh screenshot; `ready` when it is already there (a tablet). */
  requestScreenshot: (id: string) =>
    request<{ ready: boolean }>('POST', `/api/panels/${encodeURIComponent(id)}/screenshot`),
  /** The latest screenshot as an object URL and when it was taken, or null. */
  fetchScreenshot: async (id: string): Promise<{ url: string; takenAt: string } | null> => {
    const response = await fetch(withBase(`/api/panels/${encodeURIComponent(id)}/screenshot`), {
      credentials: 'same-origin',
      cache: 'no-store',
    });
    if (!response.ok) return null;
    return {
      url: URL.createObjectURL(await response.blob()),
      takenAt: response.headers.get('X-Taken-At') ?? '',
    };
  },
  remoteTap: (id: string, x: number, y: number) =>
    request<{ ok: boolean }>('POST', `/api/panels/${encodeURIComponent(id)}/remote/tap`, { x, y }),
  /** Power-cycle a Pi panel's screen from its USB port (a hung monitor). */
  restartScreen: (id: string) =>
    request<{ delivered: number }>('POST', `/api/panels/${encodeURIComponent(id)}/restart-screen`),
  /** What the scheduler has the screen doing, and a person's "on" held through the night (#104). */
  screenNow: (id: string) =>
    request<ScreenNow>('GET', `/api/panels/${encodeURIComponent(id)}/screen`),
  /** Turn on / Turn off, as Home Assistant's screen switch does. */
  setScreen: (id: string, on: boolean) =>
    request<ScreenNow>('POST', `/api/panels/${encodeURIComponent(id)}/screen`, { on }),
  /** End now: the night takes the screen back at once. */
  endScreenHold: (id: string) =>
    request<ScreenNow>('DELETE', `/api/panels/${encodeURIComponent(id)}/screen/hold`),
  leaveSafeMode: (id: string) =>
    request<{ delivered: number; agent_connected: boolean }>(
      'POST', `/api/panels/${encodeURIComponent(id)}/leave-safe-mode`,
    ),
  /** The token comes back exactly once, at creation. */
  createPanel: (body: { id: string; name: string; room_id?: string; dashboard_id?: string }) =>
    request<{ panel: PanelInfo; token: string; kiosk_url: string; note: string }>(
      'POST', '/api/panels', body,
    ),
  // --- screensaver profiles (backend models/screensaver.py) ---
  listScreensavers: () => request<{ screensavers: Screensaver[] }>('GET', '/api/screensavers').then((r) => r.screensavers),
  createScreensaver: (body: ScreensaverBody) => request<Screensaver>('POST', '/api/screensavers', body),
  updateScreensaver: (id: string, body: ScreensaverBody) => request<Screensaver>('PUT', `/api/screensavers/${encodeURIComponent(id)}`, body),
  deleteScreensaver: (id: string) => request<{ ok: boolean }>('DELETE', `/api/screensavers/${encodeURIComponent(id)}`),

  /** `revision`: the one the page loaded; a save from an older copy is refused. */
  updatePanel: (id: string, patch: Partial<PanelInfo>, revision?: number) =>
    request<PanelInfo>('PATCH', `/api/panels/${id}`, patch, ifRevision(revision)),
  /** Send a YouTube link to a screen that may play one (#234). */
  sendToScreen: (id: string, url: string) =>
    request<{ ok: boolean }>('POST', `/api/panels/${encodeURIComponent(id)}/watch`, { url }),
  watchCommand: (id: string, action: 'pause' | 'resume' | 'stop' | 'seek' | 'volume' | 'mute', value?: number | boolean) =>
    request<{ ok: boolean }>('POST', `/api/panels/${encodeURIComponent(id)}/watch/command`, { action, value }),
  rotatePanelToken: (id: string) =>
    request<{ panel?: PanelInfo; token: string; kiosk_url: string; note?: string }>(
      'POST', `/api/panels/${id}/token`,
    ),
  /**
   * Revokes the token without issuing another: the wall loses its credential
   * and stays that way until somebody rotates. The record comes back with
   * `has_token: false` — the backend's `revoke_panel_token` returns
   * `panel.public()`.
   */
  revokePanelToken: (id: string) =>
    request<PanelInfo>('DELETE', `/api/panels/${id}/token`),
  /** The basic view's Home Screen icon loses its own key; the screen keeps its token. */
  forgetHomeIcon: (id: string) =>
    request<PanelInfo>('DELETE', `/api/panels/${encodeURIComponent(id)}/home-icon`),
  deletePanel: (id: string) => request<{ ok: boolean; undo?: string | null }>('DELETE', `/api/panels/${id}`),
  /** The screen shows its name and room for five seconds; 0 delivered = not connected. */
  identifyPanel: (id: string) => request<{ delivered: number }>('POST', `/api/panels/${encodeURIComponent(id)}/identify`),
  reloadPanel: (id: string) => request<{ delivered: number }>('POST', `/api/panels/${encodeURIComponent(id)}/reload`),
  /** What the screen reports right now: connected, and the boards its pages show. */
  panelLive: (id: string) => request<{ connected: boolean; showing: string[] }>('GET', `/api/panels/${encodeURIComponent(id)}/live`),
};

export const fullyApi = {
  // --- Fully Kiosk devices (#114) ----------------------------------------
  //
  // An Android tablet running Fully Kiosk joins the same panel list. The
  // password goes out on these two calls and is never readable back — the
  // server keeps it in its encrypted store, this component drops it on close.
  testFully: (body: { host: string; password: string }) =>
    request<FullyTestResult>('POST', '/api/panels/fully/test', body),
  createFullyPanel: (body: {
    id: string;
    name: string;
    host: string;
    password: string;
    dashboard_id?: string;
  }) =>
    request<{
      panel: PanelInfo;
      token: string;
      kiosk_url: string;
      /** Whether the tablet itself was reached and pointed at its URL. */
      device_configured: boolean;
      device_error: string | null;
      note: string;
    }>('POST', '/api/panels/fully', body),
};

/** A device somebody already owns, as the guide shows it (#148, backend panels/devices.py). */
export interface OwnedDevice {
  id: string;
  name: string;
  group: 'wall_panel' | 'photo_frame';
  android: string;
  /** How Homeframe gets onto it: its app, a browser on it, or nothing documented. */
  way: 'app' | 'browser' | 'none';
  frame: boolean;
  /** It must keep its maker's home app: Homeframe is never made the home app or the device owner. */
  keep_home?: boolean;
  width: number | null;
  height: number | null;
  inches: number | null;
  ppi: number | null;
  tier: 'standard' | 'low';
  level: 'beta';
  limits: string[];
  steps: string[];
  entities: string;
  sources: { label: string; url: string }[];
  read_on: string;
}

export interface OwnedDevices {
  devices: OwnedDevice[];
  readers: { client: string; name: string; url: string; needs: string; models: string[] }[];
  min_android: string;
  min_webview: number;
  read_on: string;
}

export const ownedApi = {
  ownedDevices: () => request<OwnedDevices>('GET', '/api/owned-devices'),
};

export const kioskApi = {
  // --- screens that already run a kiosk app (#51) --------------------------
  //
  // FreeKiosk, TouchKio and WallPanel over the house's MQTT broker, Panel
  // Assistant and Kiosk Satellite through Home Assistant (Kiosk Satellite's
  // page through its remote admin, #84). Fully Kiosk keeps `fullyApi` above.
  kioskApps: () => request<{ apps: KioskAppInfo[] }>('GET', '/api/panels/kiosk/apps'),
  kioskFound: () => request<KioskFound>('GET', '/api/panels/kiosk/found'),
  /**
   * FreeKiosk on the server's own networks (#271, kiosk/freekiosk_find.py), only
   * when the admin asks: one GET per address on its REST port, no key sent.
   */
  lookForFreeKiosk: (port?: number) =>
    request<FreeKioskLook>('POST', '/api/panels/kiosk/freekiosk/look', port ? { port } : {}),
  testKiosk: (body: { app: AdoptedKioskApp; ref: string } & KioskRemoteAdmin) =>
    request<KioskTestResult>('POST', '/api/panels/kiosk/test', body),
  adoptKiosk: (body: {
    id: string;
    name: string;
    app: AdoptedKioskApp;
    ref: string;
    room_id?: string;
    dashboard_id?: string;
  } & KioskRemoteAdmin) =>
    request<{
      panel: PanelInfo;
      token: string;
      kiosk_url: string;
      /** Whether the app was sent the screen's page. */
      device_configured: boolean;
      device_error: string | null;
      note: string;
    }>('POST', '/api/panels/kiosk', body),
  /** Kiosk Satellite: log in to its remote admin once, then send it its page. */
  kioskRemote: (panelId: string, body: { password: string; address?: string }) =>
    request<{ ok: boolean; device_configured: boolean; device_error: string | null; note: string }>(
      'POST', `/api/panels/${encodeURIComponent(panelId)}/kiosk/remote`, body,
    ),
  /**
   * FreeKiosk through its REST API (#263): a new address, a new API key, or
   * both. Absent keeps what is in use; an empty key means the tablet has none.
   * The tablet must answer before anything is saved. The key is never returned.
   */
  kioskRest: (panelId: string, body: { address?: string; api_key?: string }) =>
    request<{ ok: boolean; panel: PanelInfo; device_configured: boolean; device_error: string | null; note: string }>(
      'POST', `/api/panels/${encodeURIComponent(panelId)}/kiosk/rest`, body,
    ),
};

/**
 * Kiosk Satellite's remote admin: its password, used once to log in and never
 * kept, and its address when Home Assistant does not say it.
 */
/** The screen as the scheduler has it (backend panels/remote.py `screen_now`). */
export interface ScreenNow {
  /** awake, a resting face, off or dim; null before anything was decided. */
  target: string | null;
  night: boolean;
  /** While a person's "on" holds it through the night: until when (ISO). */
  held_until: string | null;
  /** Its night entity ended a night early (#105): when (ISO), which entity, what it said. */
  night_wake?: { at: string; entity: string; state: string } | null;
}

export interface KioskRemoteAdmin {
  password?: string;
  address?: string;
  /** FreeKiosk through its REST API (#72): `address` is the tablet's, `ref` is not used. */
  transport?: 'mqtt' | 'rest';
  /** FreeKiosk's API key: sent once, kept encrypted, never returned. */
  api_key?: string;
}

export type TouchFault = 'stream' | 'off_screen';
/** Why touch is kept from the kiosk's window system before it starts (#189). */
export type TouchBlock = 'stream' | 'off_screen' | 'crash_loop' | 'asked';
/** One touchscreen as the screen's agent lists it (#233). */
/** One monitor that answers DDC/CI, as the screen's agent lists it (#246). */
export interface DdcMonitorInfo {
  bus: number;
  connector?: string | null;
  /** Maker and model; never a serial number. */
  name?: string | null;
  status: 'ok' | 'unanswered';
  /** Its power over the cable; `null` while Monitor standby is off, or not known yet. */
  power?: 'ok' | 'unsupported' | 'wake_failed' | null;
}

export interface TouchScreenInfo {
  name: string;
  link: 'usb' | 'i2c' | 'other';
  watched: boolean;
  blocked: TouchBlock | null;
}

export type KioskAppId = 'fully' | 'freekiosk' | 'kiosk_satellite' | 'panel_assistant' | 'touchkio' | 'wallpanel';
export type AdoptedKioskApp = Exclude<KioskAppId, 'fully'>;
export type KioskCapability = 'set_url' | 'screen_on' | 'screen_off' | 'brightness' | 'reload' | 'battery';

/** One kiosk app Homeframe can adopt, and what it can and cannot do (kiosk/apps.py). */
export interface KioskAppInfo {
  id: KioskAppId;
  name: string;
  transport: 'rest' | 'mqtt' | 'home_assistant';
  capabilities: Record<KioskCapability, { available: boolean; note: string | null }>;
  /** The help article's name. */
  help: string;
  topic_prefix: string | null;
  /** On Android: the Homeframe tablet app does more on the same screen. */
  android: boolean;
  /** Whether a page set through it survives the app restarting. */
  durable_url: boolean;
  /** What the app keeps doing itself on the screen (Kiosk Satellite: voice, speaker). */
  handles?: Array<'voice' | 'speaker'>;
  /** Also reachable through its own REST API, with no MQTT broker (FreeKiosk, #72). */
  rest?: boolean;
}

export interface KioskFound {
  /** `address`: Kiosk Satellite's remote admin, as Home Assistant reports it. */
  found: Array<{ app: AdoptedKioskApp; ref: string; name: string; detail: string; address?: string | null }>;
  mqtt_connected: boolean;
  ha_connected: boolean;
}

/** A FreeKiosk that answered the look: where, and the name it reports (none without its key). */
export interface FreeKioskAnswer {
  address: string;
  port: number;
  name: string;
  version: string;
  needs_key: boolean;
}

/** What "Look for FreeKiosk on this network" found, and the networks it looked on. */
export interface FreeKioskLook {
  found: FreeKioskAnswer[];
  /** As "192.0.2.0/24"; empty when the server is on no home network it can look on. */
  subnets: string[];
  port: number;
  /** On Docker's own network, with no way to look on the home network. */
  bridge: boolean;
}

export interface KioskTestResult {
  ok: boolean;
  error?: string | null;
  /** The reference as it will be stored (`freekiosk/lobby`). */
  ref?: string;
  status?: {
    online: boolean;
    app_version?: string | null;
    battery_level?: number | null;
    charging?: boolean | null;
    screen_on?: boolean | null;
    brightness?: number | null;
    device_name?: string | null;
  };
  /** Whether Homeframe can send the app a page (Kiosk Satellite: with its remote admin). */
  sets_page?: boolean;
}

/** What an adopted kiosk app says about its screen; null is "it did not say". */
export interface KioskHealth {
  reported_at?: string | null;
  app_version?: string | null;
  battery_level?: number | null;
  charging?: boolean | null;
  screen_on?: boolean | null;
  brightness?: number | null;
  page_ok?: boolean | null;
  unreachable?: string | null;
  /** The voice satellite and speaker the app runs itself (Kiosk Satellite). */
  voice_entity?: string | null;
  speaker_entity?: string | null;
  /** Whether Homeframe can send the app a page (Kiosk Satellite: with its remote admin). */
  sets_page?: boolean | null;
}

/** Where a tablet's ADB answers; omitted, the address that answered at setup. */
export interface AdbTarget {
  ip?: string | null;
  port?: number | null;
}

/** Where a tablet stands over ADB, in the same four states as a TV (tvhub.ts `AdbCheck`). */
export interface TabletCheck {
  state: 'unreachable' | 'unauthorized' | 'offline' | 'ready';
  target: string;
  model?: string;
  android?: string;
  keeps_authorization?: boolean;
  detail?: string;
}

export interface DeviceOwnerCheck {
  accounts: number;
  /** Which kinds of account (com.google, …) — never whose. */
  account_types: string[];
  users: number;
  already: boolean;
  eligible: boolean;
  reason: string | null;
}

const panelPath = (id: string) => `/api/panels/${encodeURIComponent(id)}/android`;

export const tabletApi = {
  // --- the Homeframe tablet app (backend panels/android.py) ----------------
  //
  // The panel's token goes to the tablet over ADB on `provisionTablet` and
  // never comes back on any of these.
  getPanel: (id: string) => request<PanelInfo>('GET', `/api/panels/${encodeURIComponent(id)}`),
  tabletApks: () => request<{ apks: string[]; newest: string | null; newest_build?: TabletBuild | null }>('GET', '/api/panels/android/apk'),
  uploadTabletApk: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return requestForm<{ ok: boolean; apk: string }>('POST', '/api/panels/android/apk', form);
  },
  tabletUpdateWhenIdle: (panels?: string[]) =>
    request<{ queued: string[] }>('POST', '/api/panels/android/update-when-idle', { panels: panels ?? null }),
  tabletCheck: (id: string, target: AdbTarget) => request<TabletCheck>('POST', `${panelPath(id)}/check`, target),
  /** Wireless debugging's pairing code; with the connect `port`, a check follows. */
  tabletPair: (id: string, body: { ip: string; pair_port: number; code: string; port?: number | null }) =>
    request<{ paired: boolean; check?: TabletCheck }>('POST', `${panelPath(id)}/pair`, body),
  tabletInstall: (id: string, target: AdbTarget = {}) =>
    request<{ ok: boolean; apk: string }>('POST', `${panelPath(id)}/install`, target),
  /** Hands the app this server, its token and the discovery secret. None of them come back. */
  provisionTablet: (id: string, target: AdbTarget & { server_url?: string | null } = {}) =>
    request<{ ok: boolean; server_url: string }>('POST', `${panelPath(id)}/provision`, target),
  tabletHome: (id: string, target: AdbTarget = {}) =>
    request<{ ok: boolean }>('POST', `${panelPath(id)}/home`, target),
  tabletPermissions: (id: string, target: AdbTarget = {}) =>
    request<{ granted: Record<string, boolean>; keeps_authorization: boolean }>(
      'POST', `${panelPath(id)}/permissions`, target,
    ),
  tabletOwnerCheck: (id: string, target: AdbTarget = {}) =>
    request<DeviceOwnerCheck>('POST', `${panelPath(id)}/device-owner/check`, target),
  tabletDeviceOwner: (id: string, target: AdbTarget = {}) =>
    request<{ ok: boolean; already: boolean }>('POST', `${panelPath(id)}/device-owner`, target),
  /** The PIN behind the app's hidden exit; null clears it. Never read back. */
  tabletExitPin: (id: string, pin: string | null) =>
    request<{ has_exit_pin: boolean }>('PUT', `${panelPath(id)}/exit-pin`, { pin }),
  /**
   * The tablet's front camera as a security camera (RTSP to go2rtc, for Frigate).
   * Omitted fields keep what is set; `url: null` clears it. The answer has the URL masked.
   */
  tabletCamera: (id: string, body: CameraStreamUpdate) =>
    request<CameraStream>('PUT', `${panelPath(id)}/camera`, body),
  /** The same for a wall screen with a camera (a Pi or PC with Homeframe's agent). */
  screenCamera: (id: string, body: CameraStreamUpdate) =>
    request<CameraStream>('PUT', `/api/panels/${encodeURIComponent(id)}/camera`, body),
  /** Face wake, auto brightness and the burn-in shift, run on the tablet. Omitted fields keep what is set. */
  tabletDisplay: (id: string, body: Partial<TabletDisplay>) =>
    request<TabletDisplay>('PUT', `${panelPath(id)}/display`, body),
  /**
   * The tablet as a Home Assistant voice satellite. Omitted fields keep what is set;
   * `second_wake_word: null` is none, `name: ""` is back to `homeframe-<id>`.
   */
  tabletVoice: (id: string, body: TabletVoiceUpdate) =>
    request<TabletVoice & { device_name?: string }>('PUT', `${panelPath(id)}/voice`, body),
  /**
   * The tablet as a speaker (#85): a Music Assistant player and a media player in Home
   * Assistant. Omitted fields keep what is set; `server_url: ""` is back to Music Assistant's.
   */
  tabletSpeaker: (id: string, body: Partial<TabletSpeaker>) =>
    request<TabletSpeaker & { player_name?: string }>('PUT', `${panelPath(id)}/speaker`, body),
  /** The tablet as a Home Assistant Bluetooth proxy (#241): passive scanning on its ESPHome device. */
  tabletBluetoothProxy: (id: string, body: Partial<TabletBluetoothProxy>) =>
    request<TabletBluetoothProxy>('PUT', `${panelPath(id)}/bluetooth-proxy`, body),
  /**
   * Each kind of sound's level: what is saved, else what the tablet reports (`levels`),
   * and its media stream as last reported (`percent`).
   */
  tabletVolume: (id: string) =>
    request<{ percent: number | null; levels: TabletVolume }>('GET', `${panelPath(id)}/volume`),
  /** Some of the levels; the rest keep what is set. Sent to the tablet at once. */
  setTabletVolume: (id: string, body: Partial<TabletVolume>) =>
    request<{ percent: number | null; levels: TabletVolume }>('PUT', `${panelPath(id)}/volume`, body),
  /** Back to Fully Kiosk: kind `fully` and a new token that re-points Fully. */
  tabletSwitchBack: (id: string) =>
    request<{ ok: boolean; note: string }>('POST', `${panelPath(id)}/switch-back`),
};

export const provisioningApi = {
  // --- provisioning -----------------------------------------------------
  //
  // Credentials go out on these calls and are never stored: the server uses
  // them for the length of one request and drops them. Nothing here keeps a
  // password in component state longer than the form is open.
  probeHost: (body: ProvisionCredentials) =>
    request<ProbeResult>('POST', '/api/provision/probe', body),
  /** Returns immediately — the install runs on the server. Poll `installStatus`. */
  installAgent: (body: ProvisionCredentials & InstallChoices & { panel_id: string }) =>
    request<InstallJob>('POST', '/api/provision/install', body),
  /** The guide: is a Pi by this name (`<name>.local`) or address on the network, taking SSH? */
  findHost: (host: string) => request<FindResult>('POST', '/api/provision/find', { host }),
  /** The guide: sign in once and leave this server's key; the password is not kept. */
  signIn: (body: { host: string; user: string; password?: string; private_key?: string }) =>
    request<SignInResult>('POST', '/api/provision/sign-in', body),
  /** The public half of this server's key, for adding it by hand. */
  serverKey: () => request<{ public_key: string }>('GET', '/api/provision/server-key'),
  /** 'Trust the new key' for a reinstalled machine (provision/hostkeys.py). */
  forgetHostKey: (host: string, port = 22) =>
    request<{ forgotten: boolean }>('POST', '/api/provision/forget-host-key', { host, port }),
  installStatus: (panelId: string) =>
    request<InstallJob>('GET', `/api/provision/install/${panelId}`),
  /** Screens, TVs and displays announcing themselves on the network (provision/scan.py). */
  /** Kept by the server for a minute; `fresh` ("Scan again") looks now. */
  foundScreens: (fresh = false) => request<FoundScreens>('GET', `/api/provision/found${fresh ? '?fresh=1' : ''}`),
  /** Stop offering a device that will never be a screen; kept server-side (storage/found_hidden.py). */
  hideFound: (key: string) => request<{ hidden: string[] }>('POST', '/api/provision/found/hide', { key }),
  unhideFound: (key: string) => request<{ hidden: string[] }>('POST', '/api/provision/found/unhide', { key }),
};

export const pairingApi = {
  // --- pairing a screen by the code it shows (api/pairing.py) ----------------
  //
  // The device's key never comes back here: the server hands it to the
  // device over the device's own waiting request.
  /** What is showing this code. A wrong code counts against a small allowance. */
  pairLookup: (code: string) => request<PairWaiting>('POST', '/api/pair/lookup', { code }),
  pairClaim: (body: PairClaim) => request<PairClaimed>('POST', '/api/pair/claim', body),
  /** A one-time invite for the QR code on Add a screen (#108): `<origin>/pair?invite=<token>`. */
  pairInvite: () => request<PairInvite>('POST', '/api/pair/invite'),
};

/** The tablet app build the server holds (#111): "Download the app" and the app's own update. */
export interface TabletBuild {
  package: string;
  version_code: number;
  version_name: string;
  size: number;
  sha256: string;
}

/** What the admin's QR code carries besides the address (#108). */
export interface PairInvite {
  /** What the waiting list marks the device that scanned it with. */
  invite_id: string;
  token: string;
  expires_in: number;
}

/** A device waiting with a code, as the admin sees it. */
export interface PairWaiting {
  kind: 'browser' | 'agent' | 'tablet' | 'tv';
  kind_label: string;
  /** The device's own words for itself ("Chromium on Linux"). Untrusted text. */
  label: string;
  address: string;
  expires_in: number;
  /**
   * The screen shows a setup key ("ABCD-EFGH") under its code, and the claim
   * must carry it: a Homeframe image screen that found this server on the
   * network only trusts the server that knew its setup key.
   */
  setup_key?: boolean;
  /** A screen from an image: the address it reached this server at. */
  screen_url?: string;
  /** Its request came from another address than the screen's own (a relay?). */
  relayed?: boolean;
  /** The Homeframe app: what it was chosen for on its first screen (#90). */
  use?: 'room' | 'personal';
  /** The Homeframe app: whether it runs on a phone or a tablet, as it says. */
  form?: 'phone' | 'tablet';
  /** It scanned the QR code of the invite with this id (#108). */
  invite?: string;
}

export interface PairClaim {
  code: string;
  /** An existing screen (or TV) to replace; otherwise a new one from the fields below. */
  existing?: string;
  id?: string;
  name?: string;
  room_id?: string;
  dashboard_id?: string;
  /** The setup key the screen shows, when the lookup said `setup_key: true`. */
  setup_key?: string;
  /** The admin confirmed the address after a `relayed` warning. */
  confirm_address?: boolean;
  /** Make the new screen a Frame: photos full screen, nothing to touch. Never a TV. */
  frame?: boolean;
  /** The Homeframe app: a room's screen, or someone's own app (`user_id`: whose). */
  use?: 'room' | 'personal';
  user_id?: string;
}

export interface PairClaimed {
  ok: boolean;
  kind: PairWaiting['kind'];
  id: string;
  name: string;
  new: boolean;
  /** It was made a Frame as it paired. */
  frame?: boolean;
}

/** One device found on the network, grouped by address. */
export interface FoundScreen {
  address: string;
  name: string;
  kind: 'tv' | 'tablet' | 'computer' | 'eink' | 'screen' | 'unknown';
  /** The guide that sets it up; null when there is none yet (e-ink). */
  flow: 'tv' | 'tablet' | 'pi' | 'code' | 'kiosk' | null;
  model: string;
  services: string[];
  /** "ip:port" where Wireless debugging answers, when it is on. */
  adb: string;
  pairing_open: boolean;
  /** Already one of this server's screens or TVs. */
  known: { type: 'screen' | 'tv'; id: string; name: string } | null;
  /** How it was found: it announced itself (mdns), it answered a knock on a screen's port (probe), or both. */
  found_by: ('mdns' | 'probe')[];
  /** What hiding it is remembered by: its Cast id or MAC when it announced one, else kind and address. */
  key: string;
}

export interface FoundScreens {
  devices: FoundScreen[];
  /** Found, not yet set up, and hidden by the admin. */
  hidden: FoundScreen[];
  network_mode: 'host' | 'bridge' | 'unknown';
  /** The networks the server knocked on directly, e.g. "192.0.2.0/24". */
  subnets: string[];
  note: string;
}

/** The ok-to-wake clock for a child's room (#136, backend models/panel.py `OkToWake`). */
export interface OkToWake {
  enabled: boolean;
  /** Monday to Friday mornings, "HH:MM". */
  weekday_time: string;
  /** Saturday and Sunday mornings, "HH:MM". */
  weekend_time: string;
  /** When the night picture starts; null: with the screen's night. */
  start: string | null;
  /** The almost-time picture, minutes before the wake time; 0: none. */
  almost_minutes: number;
  /** How long the OK picture stays. */
  ok_minutes: number;
  /** Backlight under the night picture, %; never above the screen's night level. */
  brightness: number;
  /** A light that follows the stages; null: none. Its level at each, %; 0 is off. */
  light: string | null;
  light_night: number;
  light_almost: number;
  light_ok: number;
}

export interface ScreenPolicy {
  idle_seconds: number;
  idle_mode: 'ambient' | 'clock' | 'black' | 'off' | 'dim' | 'photos' | string;
  /** Palette of the resting screen: dark always (default), follow the theme, or light. */
  idle_appearance?: 'dark' | 'auto' | 'light';
  night_start: string | null;
  night_end: string | null;
  night_mode: string;
  night_brightness: number;
  night_idle_seconds: number;
  wake_on: string[];
  wake_on_during_night?: boolean;
  /** Hold the board up while any `wake_on` sensor reads on — a still person counts. */
  stay_awake_while_present?: boolean;
  /** Wake for a Severe or Extreme official weather alert when its attention card is raised here. Off unless chosen. */
  wake_for_weather?: boolean;
  /** In its quiet hours too, and then only for an Extreme alert. */
  wake_for_weather_at_night?: boolean;
  /** The ok-to-wake clock; off unless turned on. */
  ok_to_wake?: OkToWake;
  /** HA entity whose states decide night (input_select.sleep_state); the window is the fallback. */
  night_follows?: string | null;
  /** The followed entity's states that mean night. */
  night_states?: string[];
  /** States that, set after the window opened, mean somebody got up. */
  wake_states?: string[];
  /** Minutes an up state must hold, after a night state this night, to end the night (#105). */
  wake_hold_minutes?: number;
  /** HA entity the day brightness follows (a lux sensor, a 0-100 number, a light), #85. */
  brightness_follows?: string | null;
  /** The lowest and highest brightness the followed entity can ask for, 1-100. */
  brightness_min?: number;
  brightness_max?: number;
}

export interface FullyTestResult {
  ok: boolean;
  error?: string;
  device_name?: string | null;
  app_version?: string | null;
  battery_level?: number | null;
  screen_on?: boolean | null;
}

/**
 * What a Fully tablet reports about itself.
 *
 * Every field is three-valued: absent or `null` means the device did not say.
 * Unknown is a real answer here and must render as unknown — the whole reason
 * this type exists is that a tablet judged in the Pi's vocabulary showed null
 * everywhere and was called dead for it.
 */
export interface FullyHealth {
  reported_at?: string | null;
  device_name?: string | null;
  app_version?: string | null;
  battery_level?: number | null;
  plugged_in?: boolean | null;
  screen_on?: boolean | null;
  /** Fully's own app in front. False means something else is on the glass. */
  foreground?: boolean | null;
  /** Whether the page on the glass is our panel. */
  page_ok?: boolean | null;
  /** Why the last poll failed, in the words the operator needs. */
  unreachable?: string | null;
}

/**
 * What the Homeframe tablet app says about its tablet. Three-valued like
 * `FullyHealth`: absent or null is "the app did not say".
 */
export interface AndroidHealth {
  reported_at?: string | null;
  /** `ios`: the iPhone and iPad app (ios-app/), which sends the battery's rungs and Guided Access only. */
  platform?: 'android' | 'ios';
  battery?: number | null;
  plugged?: boolean | null;
  battery_temp_c?: number | null;
  /** Android's words: good, overheat, dead, over_voltage, cold, failure, unknown. */
  battery_health?: string | null;
  /** `guided_access`: the iOS app, while Guided Access holds the device to it. */
  lockdown?: 'device_owner' | 'home_app' | 'guided_access' | 'none' | null;
  app_foreground?: boolean | null;
  /** The security-camera stream: pushing now, and why not when it should be. */
  camera_streaming?: boolean | null;
  camera_error?: string | null;
  /** Motion off the camera's frames (null while none are read), and whose frames. */
  motion?: boolean | null;
  motion_source?: 'stream' | 'face_wake' | 'motion_sensor' | null;
  /** Charging or full; plugged in and not charging is a charge limit holding. */
  charging?: boolean | null;
  /** Face wake: off, idle, watching, watching_stream, or why it cannot look. */
  face_wake?: string | null;
  /** The room's light, in lux, and what auto brightness shows under the server's level. */
  light_lux?: number | null;
  glass_brightness?: number | null;
  /** The tablet's own charge limit, as the server last found it over ADB. */
  charge_limit?: 'on' | 'off' | 'unsupported' | 'error' | null;
  /** `ro.product.manufacturer`, lowercased: whose charge limit applies. */
  manufacturer?: string | null;
  charge_limit_checked_at?: string | null;
}

/**
 * How a tablet's battery is kept off 100%: its own charge limit (`builtin`),
 * a smart plug on its charger, or nothing.
 */
export type BatteryCareMode = 'builtin' | 'smart_plug' | 'off';

/** A tablet's display care, run on the tablet (backend models/panel.py `TabletDisplay`). */
export interface TabletDisplay {
  face_wake: boolean;
  auto_brightness: boolean;
  burn_in_shift: boolean;
  burn_in_minutes: number;
  burn_in_px: number;
  /** Which way up: `auto` turns with the tablet; the rest hold it (a stand, a case). */
  orientation?: TabletOrientation;
}

export type TabletOrientation = 'auto' | 'landscape' | 'landscape_reverse' | 'portrait' | 'portrait_reverse';

/**
 * A tablet as a Home Assistant voice satellite, run on the tablet (backend
 * models/panel.py `TabletVoice`): it listens for the wake word itself and
 * streams speech to Assist over the ESPHome protocol.
 */
export interface TabletVoice {
  enabled: boolean;
  /** A wake word's id, as the app's bundled model is named (`okay_nabu`). */
  wake_word: string;
  /** Another wake word it also answers to; null is none. */
  second_wake_word: string | null;
  /** The ESPHome device name it advertises; null is `homeframe-<panel id>`. */
  name: string | null;
  /** How readily it wakes (#275); null is each wake word's own (standard). */
  sensitivity?: 'less' | 'more' | 'most' | null;
}

/** A change to a tablet's voice satellite; `name: ""` goes back to the default. */
export type TabletVoiceUpdate = Partial<TabletVoice>;

/**
 * A tablet as a speaker (backend models/panel.py `TabletSpeaker`, #85): a Music
 * Assistant player over Sendspin, in sync with the other speakers, and a media
 * player in Home Assistant for announcements, chimes and URLs.
 */
/** What a tablet's speaker is doing (backend panels/android.py `speaker_status`). */
export interface SpeakerStatus {
  state: 'connecting' | 'connected' | 'playing';
  /** The Music Assistant server's own name, once connected. */
  server: string | null;
  /** Why it cannot connect, while it is connecting. */
  error: string | null;
  at: string;
}

/** A tablet as a Bluetooth proxy (backend models/panel.py `TabletBluetoothProxy`, #241). */
export interface TabletBluetoothProxy {
  enabled: boolean;
}

/** What a tablet's Bluetooth proxy is doing (backend panels/android.py `bluetooth_proxy_status`). */
export interface BluetoothProxyStatus {
  state: 'waiting' | 'scanning' | 'no_permission' | 'bluetooth_off' | 'unsupported' | 'failed';
  at: string;
}

export interface TabletSpeaker {
  enabled: boolean;
  /** Music Assistant's Sendspin server (`ws://host:8927/sendspin`); null is Music Assistant's own host. */
  server_url: string | null;
  /** Dip the music for a few seconds under a chime or a message (default on). */
  duck?: boolean;
}

/**
 * How loud each kind of sound is on a tablet, 0..100 (backend models/panel.py
 * `TabletVolume`); null is not set yet.
 */
export interface TabletVolume {
  /** Assist's spoken replies. */
  replies: number | null;
  /** Home Assistant announcements and intercom messages. */
  announcements: number | null;
  /** A live intercom call. */
  calls: number | null;
  /** An alarm here that has no volume of its own. */
  alarms: number | null;
}

/**
 * A tablet's security-camera stream. `url` is only ever masked here
 * (`rtsp://***@host:8554/name`): the full URL is a secret only the tablet gets.
 */
export interface CameraStream {
  /** On in some mode; `mode` decides. */
  enabled: boolean;
  mode?: CameraMode;
  /** Open the camera for motion alone when nothing else has it. */
  motion_sensor?: boolean;
  only_when_plugged: boolean;
  resolution: string;
  fps: number;
  bitrate_kbps: number;
  /** A wall screen's camera mounted upside down: its picture is turned half a turn. */
  upside_down?: boolean;
  /** A wall screen's sharpness, 0 to 10 across the camera's own range; null leaves the camera as it is. */
  sharpness?: number | null;
  /** The mains frequency for the camera's anti-flicker control; null follows the house's region. */
  mains_hz?: 50 | 60 | null;
  url?: string | null;
  has_url?: boolean;
  /** Whether the house is empty as the server sees it now (what `away` streams on), and why. */
  presence?: { house_empty: boolean | null; reason: string } | null;
  /** A wall screen's stream as its agent last said; absent for a tablet (its record says). */
  status?: HouseCameraStatus | null;
}

/** How a wall screen's house camera is going (agent camera.py): a state and a short code for why. */
export interface HouseCameraStatus {
  state: 'off' | 'waiting' | 'starting' | 'live' | 'in_use' | 'failed';
  why?: string | null;
  /** How the picture is made: `camera` (its own H.264) or an encoder's name. */
  encoder?: string | null;
  size?: string | null;
  /** What the stream set on the camera, e.g. `sharpness=4` or `sharpness=rejected`. */
  controls?: string | null;
}

/** When the camera streams: never, always, or only while every household person is known to be out. */
export type CameraMode = 'off' | 'always' | 'away';

export interface CameraStreamUpdate {
  enabled?: boolean;
  mode?: CameraMode;
  motion_sensor?: boolean;
  /** The RTSP publish URL; null clears it, absent keeps it. */
  url?: string | null;
  only_when_plugged?: boolean;
  resolution?: string;
  fps?: number;
  bitrate_kbps?: number;
  upside_down?: boolean;
  sharpness?: number | null;
  mains_hz?: 50 | 60 | null;
}

/** A screensaver profile: what every resting screen using it shows. */
export interface ScreensaverBody {
  name: string;
  enabled: boolean;
  albums: string[];
  memories: boolean;
  start_after_minutes: number;
  interval_seconds: number;
  effect: 'crossfade' | 'crossfade_pan' | 'slide';
  /** "Fit to this screen" for the walls resting on it (backend pictures/shape.py). */
  fit_to_screen: 'all' | 'prefer' | 'only';
  /** The walls' order (#83): shuffled, or by when each was taken. */
  order: 'shuffle' | 'newest' | 'oldest';
  /** Short Immich clips among the photos on the walls (#83). */
  videos: boolean;
  /** Immich person ids whose photos never show on a screen resting on it (#83). */
  leave_out: string[];
  /** Favorites only, a rating, no repeats, recent photos and memories first (#122). */
  rules?: PhotoRules;
  /** When each photo was taken, under a resting wall's clock; and where (#122). */
  caption?: boolean;
  caption_place?: boolean;
  style: 'window' | 'frame';
  show_clock: boolean;
  show_weather: boolean;
  show_next_event: boolean;
}

export interface Screensaver extends ScreensaverBody {
  id: string;
  used_by: { kind: 'wall' | 'tv'; id: string; name: string }[];
}

// --- Who's looking (backend rules/looking.py) ---
/** A screen's face camera: who Frigate recognizes there is greeted and is its viewer. */
export interface LookingPolicy {
  enabled: boolean;
  face_camera: string | null;
  min_score: number;
  cooldown_minutes: number;
  /** A wall screen's own camera, instead of (or beside) a Frigate camera; absent from an older server. */
  own_camera?: boolean;
}
/** What a wall's camera watch last said (agent looking.py). */
export type LookingState = 'off' | 'watching' | 'dark' | 'no_camera' | 'busy' | 'no_tools' | 'failed'
  | 'house_camera';
/** How a wall camera's last still went (backend panels/looking_camera.py `_note`): why nobody was greeted. */
export interface LastLook {
  /** When, ISO 8601. */
  at: string;
  outcome: 'no_face' | 'unknown_face' | 'low_score' | 'not_household' | 'greeted' | 'seen' | 'unavailable';
  /** How sure Frigate was, 0 to 1, and what this screen asks for. */
  score: number | null;
  needed: number | null;
  /** Frigate's name for a face that is nobody's here; never a household member's. */
  name: string | null;
}
// --- end Who's looking ---

/** Who decides about a wall screen's backlight (the server's `BacklightControl`). */
export type BacklightControl = 'auto' | 'leave' | 'control';

export interface PanelInfo {
  /** Moved on by each save; sent back so a save from an older copy is refused (api/http.ts `ifRevision`). */
  revision?: number;
  /** Its screensaver profile; null/undefined is the default. */
  screensaver_id?: string | null;
  /** Whose photos it shows (#122): "own", "room:<id>", "screen:<id>"; null is
   *  the usual (its own albums, else its room's, else its screensaver's). */
  photos_from?: string | null;
  /** The room it is in (one of the house's rooms, from Home Assistant's areas). */
  room_id?: string | null;
  /** The panel's screen policy — editable, applied by the agent within a minute. */
  screen?: ScreenPolicy;
  id: string;
  name: string;
  /**
   * What drives the glass: `agent` is a Pi with our native agent, `fully` is an
   * Android tablet the server drives over Fully Kiosk's REST API. `undefined`
   * from a server too old to say — treat as `agent`.
   */
  kind?: 'agent' | 'fully' | 'kiosk';
  /**
   * The Homeframe app (#90): a screen for a room, or someone's own app on
   * their phone, which shows their board and is listed under them. Absent
   * from an older server: a room screen.
   */
  use?: 'room' | 'personal';
  /** Whose personal app it is (an account id); kept while it is a room screen. */
  user_id?: string | null;
  /** The Homeframe app: whether it runs on a phone or a tablet, as it said. */
  form?: 'phone' | 'tablet' | null;
  /** For `kind === 'kiosk'`: the app the screen runs, and how that app names it. */
  kiosk_app?: AdoptedKioskApp | null;
  kiosk_ref?: string | null;
  /** For `kind === 'kiosk'`: what the app says about its screen. */
  kiosk_health?: KioskHealth | null;
  /** Where Fully's admin API answers, for `kind === 'fully'` only. */
  fully_host?: string | null;
  /** Pi panels: the USB port the screen is powered from, for Restart screen ("1-1.2"). */
  screen_usb_port?: string | null;
  /** Pi panels: restart that screen each time it wakes from rest (needs the port). */
  screen_restart_on_wake?: boolean;
  /** Tablets: intercom calls connect after the chime, without Answer. */
  intercom_auto_answer?: boolean;
  /** Tablets: the front camera is shown to the other end while a call is live (#242). Off as it comes. */
  intercom_camera?: boolean;
  /**
   * Whether a tablet can show its camera in a call, and why not (backend
   * panels/tablet_camera.py `call_camera`); null for anything but a tablet app.
   * `paused_stream`: its security stream is waiting for a call to end.
   */
  call_camera?: {
    state: 'ready' | 'app_too_old' | 'no_camera' | 'unknown';
    needs: string;
    paused_stream: boolean;
  } | null;
  /** A soft chime when a message arrives on this screen (backend messages/chime.py). */
  message_chime?: boolean;
  /** Larger text: how big this screen draws its words (a person's own step wins on their phone). */
  text_size?: TextSize;
  /** Which way up the picture is (backend models/rotation.py); null: not set, as installed. */
  rotation?: ScreenTransform | null;
  /** Who turns it: the Pi's agent, the tablet app (its orientation), or the page itself. */
  rotation_by?: 'agent' | 'android' | 'browser';
  /** Seconds without a touch before the screen goes back to its home board; 0 is never (runtime/home-return.js). */
  home_after_s?: number;
  /** The screen takes no touch (#222): the page and the Pi's agent both drop it. */
  ignore_touch?: boolean;
  /**
   * Monitor standby (#246): the Pi's agent also switches the monitor's own
   * power mode over its cable (DDC/CI), in addition to the output. Off by default.
   */
  ddc_power?: boolean;
  /**
   * Who decides about this screen's backlight (#189): Homeframe until the
   * backlight does not answer (`auto`), nobody (`leave`: never written to, the
   * screen rests on a black page), or Homeframe whatever happened (`control`).
   */
  backlight_control?: BacklightControl;
  /** Now Playing on this screen (#202): the card and the resting line; on unless turned off. */
  now_playing?: boolean;
  /** Video on this screen itself (#234): off by default; `youtube` is its own switch; `volume` 0 to 100. */
  wall_watch?: { enabled: boolean; youtube: boolean; volume: number; youtube_captions?: boolean };
  /** Its sound can be played in other rooms (#265): the feature is on and its agent says it can. Absent otherwise. */
  sound_rooms?: boolean;
  /** While its sound plays in rooms and its own room is one: keep its own speakers (true) or mute them for the room's speaker. */
  sound_keep_speakers?: boolean;
  /** Whether its hardware may play video itself (the top tier), and when not, why (a reason code). */
  watch_capable?: boolean;
  watch_why_not?: string | null;
  /** Its speaker has a level of its own: video plays at that, and "Starting volume" is not used. */
  watch_own_volume?: boolean;
  /** What it is playing on itself now, or null. */
  watch_now?: { kind: 'plex' | 'youtube'; state: string; title: string; position_s: number; duration_s: number; volume: number; muted: boolean } | null;
  /** What stays open through that spell (backend models/stay_open.py); null follows the house's choice. */
  home_stay_open?: StayOpen[] | null;
  /**
   * The language this screen says its words in; null uses the house's (backend
   * core/languages.py `screen_choice`: a person's own still wins on their phone).
   */
  locale?: string | null;
  /**
   * What runs an agent panel: `pi`, `pc` for a mini PC (the same agent on an
   * x86-64 processor), `android` for the Homeframe tablet app, or `ios` for
   * the iPhone and iPad app (in development: nothing over ADB).
   * `null` for a Fully tablet; `undefined` from a server too old to say (a Pi).
   */
  platform?: 'pi' | 'pc' | 'android' | 'ios' | null;
  /** The tablet app's own report; null on a Pi and on a Fully tablet. */
  android?: AndroidHealth | null;
  /** Whether the tablet app's hidden exit has a PIN (the PIN itself is never sent here). */
  has_exit_pin?: boolean;
  /** Where the tablet's ADB answered at setup ("host:port"). */
  adb_address?: string | null;
  /** Battery care; absent from a server too old to offer the choice. */
  battery_care?: BatteryCareMode;
  /** Where the tablet's own limit stops charging, when it is on. */
  charge_limit_percent?: number | null;
  /** Smart plug mode: the charger's smart plug (an HA switch) and the charge band. */
  charger_switch?: string | null;
  /** Which adoptable device it is (#148, backend panels/devices.py); null: not said. */
  device_model?: string | null;
  /** Its own relays, buttons and sensors, as Home Assistant entities (#148). */
  own_entities?: string[];
  charge_low?: number;
  charge_high?: number;
  // --- Who's looking ---
  looking?: LookingPolicy;
  /** A wall screen whose agent says it has a camera of its own. */
  has_camera?: boolean;
  looking_state?: LookingState | null;
  last_look?: LastLook | null;
  // --- end Who's looking ---
  /** The tablet's security-camera stream, its URL masked. */
  camera_stream?: CameraStream;
  /** Face wake, auto brightness and the burn-in shift; absent from an older server. */
  tablet_display?: TabletDisplay;
  /** The voice satellite: on, wake words, ESPHome name; absent from an older server. */
  tablet_voice?: TabletVoice;
  /** The tablet as a speaker (#85); absent from an older server. */
  tablet_speaker?: TabletSpeaker;
  /** What that speaker is doing, as the app last said; null when it is off or has not said yet (#112). */
  speaker_status?: SpeakerStatus | null;
  /** The tablet as a Bluetooth proxy (#241); absent from an older server. */
  tablet_bluetooth_proxy?: TabletBluetoothProxy;
  /** What its scanner is doing, as the app last said; null when it is off or has not said yet. */
  bluetooth_proxy_status?: BluetoothProxyStatus | null;
  /** The Kid or Guest profile keeping this tablet's voice assistant off (docs/PERMISSIONS.md). */
  voice_held_by?: 'kid' | 'guest';
  /** Why: the profile's voice is off, the guest's stay ended, or Home Assistant has not routed it yet (#68). */
  voice_held_why?: 'profile_off' | 'ended' | 'routing';
  /** The profile this tablet's voice is limited to, through the scoped agent (#68). */
  voice_scoped?: 'kid' | 'guest';
  /** Each kind of sound's saved level; absent from an older server. */
  tablet_volume?: TabletVolume;
  /** The screen's own board; null shows its room's board. */
  dashboard_id: string | null;
  /** Set: this screen is a Frame, and these are its settings (api/frames.ts). */
  frame?: FrameSettings | null;
  /** What the one rule gives it and why (list only). `source` "none": no board at all. */
  board?: { board_id: string | null; source: BoardSource; reason: string };
  has_token: boolean;
  /** When the current token was issued; null when there is none. */
  token_created_at?: string | null;
  /**
   * The basic view's Home Screen icon (an old iPad), paired by its first
   * opening with a key of its own; null when there is none.
   */
  home_icon?: { created_at: string | null; last_seen: string | null } | null;
  online?: boolean;
  last_seen?: string | null;
  /**
   * The two subjects, separately (`Panel.public()` has sent both since the
   * liveness split). `last_seen` is the merged, legacy stamp; these let the
   * admin say "the browser is here but the agent has been silent since
   * Tuesday" — the sentence the merged timestamp made unsayable. For a Fully
   * tablet `agent_last_seen` is the bridge's poll, which is that tablet's
   * agent. `undefined` from a server too old to split them.
   */
  agent_last_seen?: string | null;
  browser_last_seen?: string | null;
  /** Someone's own app checking in while it is closed (`/api/agent/personal`). */
  personal_last_seen?: string | null;
  /**
   * Whether a *browser* is attached, as against only the agent.
   *
   * The server has been sending this since `DirectiveBus.has_browser` was added and
   * nothing here read it — so the one fact that distinguishes "the Pi is fine and
   * the screen is blank" from "the Pi is fine" was computed, served and discarded.
   * `undefined` means a server too old to say, which is not the same as `false`.
   *
   * And `null` is a third answer, which the admin learned the hard way: it is
   * computed from `has_browser`, and a Fully tablet's bridge subscribes as an
   * *agent*, so a tablet can never register a browser however healthy it is.
   * `false` there flagged a perfectly good tablet — and every tablet asleep on
   * schedule, nightly — as "No screen". `null` means the question does not
   * apply to this device class, and must never be read as a fault.
   */
  screen_connected?: boolean | null;
  /**
   * What a Fully tablet says about itself, served only for `kind === 'fully'`.
   *
   * A tablet has none of the Pi's rungs — no agent, no CDP, no fps, no memory
   * report — so judging it in that vocabulary showed null everywhere and read
   * as broken rather than as a different kind of device. These are the rungs it
   * actually has. No URL appears: `startUrl` and `currentPage` both carry the
   * panel's device token, so "is our panel on the glass?" is a boolean.
   */
  fully_health?: FullyHealth | null;
  fps?: number | null;
  memory_mb?: number | null;
  screen_state?: string | null;
  health?: {
    memory_mb?: number | null;
    fps?: number | null;
    reported_at?: string | null;
    agent_version?: string | null;
    /** `null` from an agent too old to say — not the same as "broken". */
    cdp_ok?: boolean | null;
    /**
     * Whether software can actually power the display, from the agent's own
     * verified attempts. `false` means "off" is black pixels over a lit
     * backlight. `null`: not probed.
     */
    power_ok?: boolean | null;
    /**
     * A write to this display's backlight timed out, so the agent leaves it
     * alone and the screen rests on a black page (#189). `null`: not said.
     */
    backlight_unanswered?: boolean | null;
    /** The backlight setting the Pi's agent works from (0.7.15 and later); `null`: not said. */
    backlight_mode?: BacklightControl | null;
    /**
     * Whether this screen's HDMI or DisplayPort monitor takes its brightness
     * over the cable (DDC/CI, #59; screen software 0.7.16 and later). `null`:
     * not said (a display with a backlight of its own, or one left alone).
     */
    ddc?: 'ok' | 'unsupported' | 'unavailable' | 'unanswered' | null;
    /**
     * Each monitor that answers DDC/CI (#246; screen software 0.7.27 and
     * later): which one, whether it still answers, and its power over the
     * cable while Monitor standby is on. `null`: not said, or none.
     */
    ddc_monitors?: DdcMonitorInfo[] | null;
    /**
     * The glass check the Aug-15 postmortem asked for: the agent's paint-probe
     * verdict on whether the page's renderer answers. `false` is a frozen page
     * behind healthy plumbing; `null` means it could not be probed — never
     * "broken".
     */
    page_painting?: boolean | null;
    /**
     * The resting face the runtime says it is showing, in the runtime's own
     * vocabulary (`ambient`, `clock`, `photos`, `black`, …) — `awake` when no
     * resting face is up, `null` when the page has not said.
     */
    screensaver_shown?: string | null;
    /** The agent's recovery ladder ran out: GPU path off, reboots spaced 2 h,
     *  until an admin clears it. */
    safe_mode?: boolean | null;
    /** The Pi switched from labwc to cage by itself after labwc kept dying at start. */
    compositor_fallback?: boolean | null;
    /** MB free on the screen's root disk; `null` from an agent too old to say. */
    disk_free_mb?: number | null;
    /**
     * Every restart the screen made on its own, as running totals since it
     * was installed, by kind (#134): the tablet app's `app`, `renderer`,
     * `hang` and `frozen`, the Pi agent's `kiosk`, `reboot`, `agent` and
     * `wifi`. `null` from a device too old to say.
     */
    restarts?: Partial<Record<RestartKind, number>> | null;
    /** The last of them, and why; `at` in epoch seconds. */
    last_restart?: { kind: string; reason: string; at: number } | null;
    /**
     * The part of `restarts` that Homeframe or a person asked for (an update,
     * Restart), as the server judged them (#213), and whether `last_restart`
     * is one of those. The screen's own restarts are `restarts` less these.
     */
    restarts_asked?: Partial<Record<RestartKind, number>> | null;
    last_restart_asked?: boolean;
    /** Which way up the agent read the picture back (agent >= 0.5); `null` from an older one. */
    display_transform?: ScreenTransform | null;
    /** Whether the agent can turn the display, and why not when it cannot. */
    rotate_ok?: boolean | null;
    rotate_why_not?: string | null;
    /** Whether a tap turns with the picture; `null`: no touchscreen. */
    touch_follows?: boolean | null;
    /**
     * What the touchscreen is doing wrong (#222): `stream` is touches nobody
     * made, `off_screen` is positions outside the panel. Empty: watched and
     * fine; `null`: not measured (no touchscreen, an older agent).
     */
    touch_faults?: TouchFault[] | null;
    /** The kernel's name for the touch device, and its touches a second, when it is at fault. */
    touch_device?: string | null;
    touch_downs_per_s?: number | null;
    /**
     * Touch kept from the kiosk's window system before it started, and why
     * (#189): the touchscreen sent touches nobody made (`stream`) or
     * positions off the screen (`off_screen`) as the kiosk started, the kiosk
     * kept stopping (`crash_loop`), or the screen is set to ignore touch
     * (`asked`). Empty: let through; `null`: no guard on this screen.
     */
    touch_blocked?: TouchBlock[] | null;
    /** The kernel's name for the device kept away. */
    touch_blocked_device?: string | null;
    /**
     * Every touchscreen the screen's computer lists (#233): how it is
     * connected, whether the agent listens to it for touch-wake, and why the
     * kiosk's guard keeps it away. Empty: none found; `null`: not said.
     */
    touchscreens?: TouchScreenInfo[] | null;
    /**
     * Whether the kiosk's picture reaches the display, as the Pi's agent finds
     * it (#189): `false` with `screen_why_not` ("desktop-session:user",
     * "seatd-not-running") when it does not; `null` when it has not said. The
     * house status says it in words.
     */
    screen_shown?: boolean | null;
    screen_why_not?: string | null;
  };
  /**
   * The screen's browser clock minus the server's, in seconds (positive: the
   * screen is ahead). `null` until its page has measured it.
   */
  browser_clock_skew_s?: number | null;
  /** The page's own heartbeat account of itself (panel_ws.browser_report). */
  browser_report?: BrowserReport | null;
  /**
   * Set while a browser too old for the boards shows this screen's basic page
   * (backend panels/basic_face.py, issue 77); absent for every other screen.
   */
  basic_face?: BasicFaceReport | null;
}

/** What a screen's basic page last showed, and what of its board it left out. */
export interface BasicFaceReport {
  at: string;
  shown: number;
  /** Tiles with no basic version (a camera, a speaker, a TV, a timer). */
  skipped: number;
  skipped_kinds: Record<string, number>;
  /** Its page asked within the last two minutes. */
  attached: boolean;
}

/** The ways a screen restarts itself (backend models/panel.py `RESTART_KINDS`). */
export type RestartKind =
  | 'app' | 'renderer' | 'hang' | 'frozen' | 'kiosk' | 'reboot' | 'agent' | 'wifi';

export interface BrowserReport {
  screensaver: string | null;
  face: string | null;
  dashboard_id: string | null;
  page_id: string | null;
  active: boolean | null;
  idle_ms: number | null;
  viewport: { w: number | null; h: number | null; dpr: number | null };
  dashboard_version?: number | null;
  render_errors?: number | null;
  reported_at: string;
}

export interface PanelEvent {
  at: string;
  kind: string;
  [detail: string]: unknown;
}

// --- Raspberry Pi screens: set up by code and updated from the admin (§16.3) ---

/**
 * A device showing a pairing code now. The Homeframe app, the TV app and a
 * browser come with their `code` (#108); a Pi never: its code is read off its screen.
 */
export interface ScreenWaiting extends PairWaiting {
  waiting_s: number;
  /** Whether its kiosk is showing the code yet; null when it has not said. */
  shown: boolean | null;
  /**
   * A Pi whose browser has the code while its screen cannot show it: the
   * agent's short reason ("desktop-session:user", "seatd-not-running",
   * "desktop-at-boot"). Absent when there is none.
   */
  why_not?: string;
  /** "ACD-3FG", as the device shows it; never for a Pi. */
  code?: string;
}

/** The line to paste on a Pi, and the first-boot lines for a card fresh from Raspberry Pi Imager. */
export interface OneLine {
  command: string;
  first_boot: string;
  bootstrap_sha256: string;
  bundle_sha256: string;
  /** The screen software's version (what the line installs). */
  version: string;
  /** The server's release: the tag the image files are published under. */
  release?: string;
}

export interface PiSupport {
  tier: 'high' | 'standard' | 'low' | null;
  supported: boolean;
  /** The plain answer: "Raspberry Pi 3B: works in the light tier (…)". */
  sentence: string;
}

export interface ScreenSoftwareRow {
  id: string;
  name: string;
  version: string | null;
  /** On the version this server ships. */
  current: boolean;
  /** It can update from the admin (installed from 0.4 on, with the server's key). */
  ota: boolean;
  state: 'updating' | 'queued' | 'done' | 'failed' | null;
  /** 'test' while (or after) it was sent a test build from its Device tab. */
  channel?: 'stable' | 'test';
  message: string | null;
  os_updates: number | null;
  seen_at: string | null;
  support: PiSupport | null;
}

export interface OsUpdatePolicy {
  enabled: boolean;
  /** HH:MM, the house's time. */
  at: string;
}

export interface ScreenSoftware {
  shipped: string | null;
  screens: ScreenSoftwareRow[];
  os: OsUpdatePolicy;
  /** Whether adopted screens announce this server on their own networks (absent: an older server). */
  relay?: { enabled: boolean };
  /** While set (ISO), a screen's Device tab offers "Send a test build". */
  test_builds_until?: string | null;
}

export interface TestBuildSent {
  state: string;
  version: string;
  /** 'broken' and 'tampered' are staged by tools/agent-test-build.py. */
  kind: 'normal' | 'broken' | 'tampered';
}

export const screenSoftwareApi = {
  piOneLine: () => request<OneLine>('GET', '/api/provision/one-line'),
  pairWaitingList: () => request<{ waiting: ScreenWaiting[] }>('GET', '/api/pair/waiting'),
  screenSoftware: () => request<ScreenSoftware>('GET', '/api/screen-software'),
  updateScreen: (id: string) =>
    request<{ state: string; version: string }>('POST', `/api/screen-software/${encodeURIComponent(id)}/update`),
  /** Staged: one screen first, the rest once it has kept the new version. */
  updateAllScreens: () => request<{ asked: string[]; version: string }>('POST', '/api/screen-software/update-all'),
  setOsUpdates: (policy: OsUpdatePolicy) => request<OsUpdatePolicy>('PUT', '/api/screen-software/os', policy),
  /** Adopted screens announce this server where they are, for new screens on another network. */
  setScreenRelay: (enabled: boolean) =>
    request<{ enabled: boolean }>('PUT', '/api/screen-software/relay', { enabled }),
  /** On for about an hour; off at once. */
  setTestBuilds: (enabled: boolean) =>
    request<{ test_builds_until: string | null }>('PUT', '/api/screen-software/test-builds', { enabled }),
  sendTestBuild: (id: string) =>
    request<TestBuildSent>('POST', `/api/screen-software/${encodeURIComponent(id)}/test-build`),
};

/** wlroots' output transforms, by kanshi's and wlr-randr's names (backend models/rotation.py). */
export type ScreenTransform =
  | 'normal' | '90' | '180' | '270'
  | 'flipped' | 'flipped-90' | 'flipped-180' | 'flipped-270';

/** Larger text's steps (backend models/text_size.py). */
export type TextSize = 'standard' | 'large' | 'larger';

/** What a screen can keep open through its quiet spell (backend models/stay_open.py). */
export type StayOpen = 'kitchen' | 'music-mode' | 'music' | 'cameras' | 'calendar' | 'lists' | 'timers';
