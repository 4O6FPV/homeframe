import type { DashboardSummary } from '../api';

/**
 * A board a screen may be pointed at: a window board. Grid boards are retired
 * (backend models/dashboard.py); one still on disk is listed so it can be
 * deleted, and never offered to a panel, a phone or a rule. A summary from a
 * server too old to say is a window board, which is all such a server serves.
 */
export const isWindowBoard = (board: Pick<DashboardSummary, 'kind'>) => board.kind !== 'grid';
