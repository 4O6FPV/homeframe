/** Admin API: Activity and putting a deleted thing back (backend api/activity.py). */

import { request } from './http';

export interface ActivityItem {
  id: string;
  at: string;
  sentence: string;
  /** Set while a deleted screen, room, rule or board can still be put back. */
  undo: { restore: string; until: string } | null;
}

export const activityApi = {
  activity: () => request<{ items: ActivityItem[] }>('GET', '/api/activity'),
  restoreDeleted: (id: string) =>
    request<{ sentence: string }>('POST', `/api/activity/restore/${encodeURIComponent(id)}`),
};
