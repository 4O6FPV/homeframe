/** Admin API: the guided setup (progress, HA areas to rooms), network settings and the TVs' connection. */

import { ifRevision, request } from './http';

export const setupGuideApi = {
  // --- the guided setup (components/SetupGuide.tsx) ---------------------
  /** What was done or skipped, kept server-side so the guide resumes anywhere. */
  getSetupProgress: () => request<SetupProgress>('GET', '/api/setup/progress'),
  /** A merge: only what is sent changes. `null` for a step clears its mark. */
  saveSetupProgress: (patch: {
    current_step?: SetupStepId;
    steps?: Partial<Record<SetupStepId, SetupStepState | null>>;
    finished?: boolean;
  }) => request<SetupProgress>('PUT', '/api/setup/progress', patch),
  /** Start over: progress only — every saved connection stays. */
  resetSetupProgress: () => request<SetupProgress>('DELETE', '/api/setup/progress'),
  /** HA's areas, and which of them are rooms. */
  getRoomImport: () =>
    request<{ areas: AreaChoice[]; registry_synced: boolean }>('GET', '/api/setup/rooms'),
  /** The ticked areas become rooms; the rest are left out, and stay out. */
  /** Network and sign-in settings (backend storage/network.py). */
  getNetwork: () => request<NetworkSettings>('GET', '/api/setup/network'),
  saveNetwork: ({ revision, ...body }: Omit<NetworkSettings, 'needs_restart'>) =>
    request<NetworkSettings>('PUT', '/api/setup/network', body, ifRevision(revision)),
  /** Sign-in through a forward-auth proxy (backend auth/proxy_signin.py). */
  getProxySignIn: () => request<ProxySignIn>('GET', '/api/setup/proxy-sign-in'),
  saveProxySignIn: (body: ProxySignInSettings) =>
    request<ProxySignIn>('PUT', '/api/setup/proxy-sign-in', body),
  /** Sign in with your own identity provider (backend auth/oidc.py, #140). */
  getOidc: () => request<OidcSignIn>('GET', '/api/setup/oidc'),
  /** `client_secret` only when a new one was typed: the server never sends it back. */
  saveOidc: (body: OidcSettings & { client_secret?: string; clear_client_secret?: boolean }) =>
    request<OidcSignIn>('PUT', '/api/setup/oidc', body),
  /** Reads the provider's discovery document and keys; signs nobody in. */
  testOidc: (issuer: string) => request<OidcTest>('POST', '/api/setup/oidc/test', { issuer }),
  /** Starts attaching the provider to the signed-in account; the page then goes to `url`. */
  linkOidc: (next: string) => request<{ url: string }>('POST', '/api/auth/oidc/link', { next }),
  /** What a TV is told when it is set up (backend tv/connection.py). */
  getTvConnection: () => request<TvConnection>('GET', '/api/tv-hub/connection'),
  /** A secret left out keeps the stored one; "" removes it. */
  saveTvConnection: (body: { lan_url: string; ha_token?: string; bridge_token?: string; activity_webhook?: string }) =>
    request<TvConnection>('PUT', '/api/tv-hub/connection', body),
  /** A board for every room that has none (backend api/setup.py). */
  makeStarterBoards: () =>
    request<{ made: { id: string; name: string }[]; skipped: { id: string; name: string; why: string }[] }>(
      'POST', '/api/setup/starter-boards',
    ),
  saveRoomImport: (areas: string[]) =>
    request<{
      areas: AreaChoice[];
      added: string[];
      removed: string[];
      kept: { id: string; name: string; screens: string[] }[];
    }>('PUT', '/api/setup/rooms', { areas }),
};

export type SetupStepId =
  | 'welcome' | 'ha' | 'rooms' | 'people' | 'have' | 'sources'
  | 'frigate' | 'immich' | 'media' | 'music' | 'mqtt' | 'mealie'
  | 'pictures' | 'screen' | 'done';

export type SetupStepState = 'done' | 'skipped';

export interface SetupProgress {
  current_step: SetupStepId;
  steps: Partial<Record<SetupStepId, { state: SetupStepState; at: string }>>;
  started_at: string | null;
  updated_at: string | null;
  finished_at: string | null;
  step_ids?: SetupStepId[];
}

/** An HA area, as the guide's Rooms step offers it. */
export interface AreaChoice {
  id: string;
  name: string;
  is_room: boolean;
  /** Left out on purpose: the room sync will not bring it back. */
  skipped: boolean;
}

/** Comma-separated lists, as the server keeps them. */
export interface NetworkSettings {
  trusted_local_cidrs: string;
  allowed_embed_hosts: string;
  cookie_secure: boolean;
  allowed_hosts: string;
  trusted_proxy_ips: string;
  session_max_age_seconds: number;
  /** More networks "Found on your network" looks on directly: private, /22 or smaller, at most four. */
  scan_cidrs: string;
  /** Saved but fixed when the server started: in force after a restart. */
  needs_restart: string[];
  /** Moved on by each save; sent back so a save from an older copy is refused (api/http.ts `ifRevision`). */
  revision?: number;
}

export interface TvConnection {
  lan_url: string;
  /** The address the admin was opened on, at the TVs' port. */
  suggested_lan_url: string;
  ha_url: string;
  has_ha_token: boolean;
  /** Home Assistant's bridge calls (`/api/bridge/*`) carry this token. */
  has_bridge_token?: boolean;
  /** The webhook id a TV reports what it is doing to. */
  has_activity_webhook?: boolean;
}

/** One proxy username and the Homeframe account it signs in as. */
export interface ProxyMapping {
  remote_user: string;
  user_id: string;
  /** Off: a mapping onto an admin account is ignored, and its owner uses the password. */
  allow_admin: boolean;
}

export interface ProxySignInSettings {
  enabled: boolean;
  /** Comma-separated addresses, /24-or-narrower networks, or names the server resolves. */
  trusted_proxies: string;
  user_header: string;
  session_minutes: number;
  logout_url: string;
  mappings: ProxyMapping[];
}

export interface ProxySignIn extends ProxySignInSettings {
  accounts: { id: string; name: string; role: 'admin' | 'viewer' }[];
  /** What the server saw on this very request. */
  seen: { peer: string | null; trusted: boolean; proxy_user: string | null };
}

/** One existing account a verified email at the provider signs in as. */
export interface OidcEmailLink {
  email: string;
  user_id: string;
}

export interface OidcSettings {
  enabled: boolean;
  /** "Sign in with <label>" on the sign-in page. */
  label: string;
  issuer: string;
  client_id: string;
  /** Space-separated; `openid` is always sent. */
  scopes: string;
  groups_claim: string;
  admin_groups: string[];
  adult_groups: string[];
  kid_groups: string[];
  create_accounts: boolean;
  default_dashboard_id: string | null;
  email_links: OidcEmailLink[];
  /** Signing out here also signs out at the provider. Off unless turned on. */
  rp_logout?: boolean;
  /** The provider may end sessions here (back-channel logout). On unless turned off. */
  backchannel_logout?: boolean;
  /** The provider's sign-out page may end a session here (front-channel logout). On unless turned off. */
  frontchannel_logout?: boolean;
}

export interface OidcSignIn extends OidcSettings {
  /** Whether a secret is stored. The secret itself never leaves the server. */
  has_client_secret: boolean;
  /** The callback addresses to register at the provider. */
  redirect_uris: { where: 'here' | 'public'; url: string }[];
  /** Where the provider sends people back to after its own sign-out. */
  post_logout_uris?: { where: 'here' | 'public'; url: string }[];
  /** Where the provider posts its logout tokens. */
  backchannel_uris?: { where: 'here' | 'public'; url: string }[];
  /** What the provider's sign-out page opens in a hidden frame. */
  frontchannel_uris?: { where: 'here' | 'public'; url: string }[];
  accounts: { id: string; name: string; role: 'admin' | 'viewer'; has_password: boolean; oidc_linked: boolean }[];
  boards: { id: string; name: string }[];
}

export interface OidcTest {
  ok: boolean;
  checks: { id: 'discovery' | 'keys' | 'pkce' | 'scopes'; ok: boolean; reason?: string; issuer?: string; count?: number; missing?: string[] }[];
  warnings?: string[];
  /** What the provider's discovery says it can do about signing out. */
  logout?: {
    end_session: boolean;
    backchannel: boolean;
    backchannel_session?: boolean;
    frontchannel?: boolean;
    frontchannel_session?: boolean;
  };
}
