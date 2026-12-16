/**
 * Admin API: the update center (backend api/updates.py) and Report a problem
 * (backend api/problem_report.py).
 */

import { request } from './http';

export type UpdatePolicy = 'notify' | 'security' | 'off';
export type InstallPath = 'addon' | 'docker' | 'source' | 'demo';

export interface ServerRelease {
  version: string;
  /** The release's notes: its CHANGELOG section, as Markdown text. */
  notes: string;
  /** The notes have a "Security" section. */
  security: boolean;
  url: string | null;
  published_at: string | null;
}

export interface UpdateHelper {
  state: 'idle' | 'working' | 'done' | 'failed' | null;
  step: string | null;
  message: string | null;
  action: 'update' | 'rollback' | null;
  version: string | null;
  can_roll_back: boolean;
  previous: string | null;
}

export interface AddonUpdate {
  version?: string | null;
  latest?: string | null;
  update_available?: boolean;
  auto_update?: boolean;
  slug?: string;
  link?: string | null;
  error?: boolean;
}

export interface ServerUpdateState {
  version: string;
  install: InstallPath;
  policy: UpdatePolicy;
  /** Whether this install asks GitHub at all. */
  checks: boolean;
  /** False before the project is published: nothing to check. */
  published: boolean;
  last_check: { at: number; ok: boolean; error: string | null } | null;
  /** The newest release, when it is newer than this server. */
  latest: ServerRelease | null;
  addon: AddonUpdate | null;
  /** The optional updater helper, while it runs. */
  helper: UpdateHelper | null;
  commands: { verify: string[]; update: string[]; rollback: string[] };
}

export interface DeviceApp {
  id: string;
  name: string;
  href: string;
  state: string | null;
  version: string | null;
  /** Its app is older than this server. */
  behind: boolean;
}

export interface UpdateCentre {
  server: ServerUpdateState;
  screens: { shipped: string | null; total: number; behind: number };
  tvs: DeviceApp[];
  tablets: DeviceApp[];
}

export interface ProblemReport {
  report: Record<string, unknown>;
  file_name: string;
  /** Exactly what a download holds. */
  file_text: string;
  issue_title: string;
  issue_body: string;
  /** null before the project is published. */
  issue_url: string | null;
}

export interface ProblemReportSettings {
  extra_words: string[];
  send_crash_summaries: boolean;
  /** A self-hoster set HOMEFRAME_CRASH_REPORT_DSN. */
  crash_summaries_available: boolean;
}

/** One screen over a period of the household report (backend system/household_report.py). */
export interface HouseReportScreen {
  key: string;
  source: 'panel' | 'tv' | 'eink';
  id: string;
  /** null: a screen that has since been removed. */
  name: string | null;
  active_days: number;
  /** null: no day of the period has it. */
  uptime_percent: number | null;
  online_minutes: number;
  self_restarts: number;
  watchdog_recoveries: number;
  reconnects: number;
  asked_restarts: number;
  updates: { tried: number; ok: number };
}

export interface HouseReportFeature {
  id: string;
  name: string;
  enabled: boolean;
  help_article: string;
  /** false: a feature nobody "uses" by doing something (the weather). */
  counted: boolean;
  used_days: number | null;
  uses: 'none' | 'few' | 'some' | 'many' | null;
  last_used: string | null;
}

export interface HouseReportPeriod {
  days: number;
  days_recorded: number;
  from: string | null;
  to: string | null;
  screens_total: number;
  screens_active: number;
  screens: HouseReportScreen[];
  updates: { tried: number; ok: number };
  features: HouseReportFeature[];
  /** What the house did, in the report's order (#239); absent in a report
   *  from before they were counted. */
  moments?: HouseReportMoment[];
}

/** One thing the house did over a period: how many times, on how many days. */
export interface HouseReportMoment {
  id: 'doorbell_answered' | 'announcements' | 'camera_popups' | 'morning_briefs';
  count: number;
  days: number;
}

/** Settings → System → Household report: opt-in, kept on this server only. */
export interface HouseReport {
  enabled: boolean;
  stays_local: true;
  keep_days: number;
  sample_minutes: number;
  days_kept: number;
  since: string | null;
  periods: Record<'7' | '30', HouseReportPeriod>;
}

/** A port this server could not have and the one it used instead (backend listen.py). */
export interface MovedPort {
  listener: 'web' | 'tv' | 'ingress';
  wanted: number;
  /** 0: not listening at all (the add-on's ingress). */
  port: number;
  title: string;
  detail: string;
}

/** The household's YouTube search key (#265): whether one is set, never the key. */
export interface YouTubeConfig {
  /** "YouTube on wall screens" is on (Features). */
  enabled: boolean;
  key_set: boolean;
  /** How many videos the "recently played" row holds. */
  recent: number;
}

export const systemApi = {
  youtubeConfig: () => request<YouTubeConfig>('GET', '/api/media/youtube/config'),
  saveYouTubeKey: (api_key: string) =>
    request<Pick<YouTubeConfig, 'enabled' | 'key_set'>>('POST', '/api/media/youtube/config', { api_key }),
  removeYouTubeKey: () => request<Pick<YouTubeConfig, 'enabled' | 'key_set'>>('DELETE', '/api/media/youtube/config'),
  clearYouTubeRecent: () => request<{ ok: boolean }>('DELETE', '/api/media/youtube/recent'),
  /** Ports another app held at start, worded for Home (`GET /api/server/ports`). */
  serverPorts: () => request<{ moved: MovedPort[] }>('GET', '/api/server/ports'),
  updateCentre: () => request<UpdateCentre>('GET', '/api/updates'),
  setUpdatePolicy: (policy: UpdatePolicy) => request<UpdateCentre>('PUT', '/api/updates/settings', { policy }),
  checkForUpdates: () => request<UpdateCentre>('POST', '/api/updates/check'),
  installServerUpdate: (version: string) =>
    request<UpdateCentre & { request: string }>('POST', '/api/updates/install', { version }),
  rollBackServer: () => request<UpdateCentre & { request: string }>('POST', '/api/updates/rollback'),
  buildProblemReport: (what: string) => request<ProblemReport>('POST', '/api/problem-report', { what }),
  problemReportSettings: () => request<ProblemReportSettings>('GET', '/api/problem-report/settings'),
  saveProblemReportSettings: (settings: Omit<ProblemReportSettings, 'crash_summaries_available'>) =>
    request<ProblemReportSettings>('PUT', '/api/problem-report/settings', settings),
  houseReport: () => request<HouseReport>('GET', '/api/household-report'),
  setHouseReport: (enabled: boolean) => request<HouseReport>('PUT', '/api/household-report', { enabled }),
  deleteHouseReport: () => request<HouseReport>('DELETE', '/api/household-report/data'),
  downloadHouseReport: (format: 'json' | 'csv') =>
    request<{ file_name: string; file_text: string }>('GET', `/api/household-report/download?format=${format}`),
};
