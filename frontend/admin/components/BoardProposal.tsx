/**
 * "An assistant proposed changes" (#71): the note in the board editor's frame
 * for a change an AI assistant asked for. It says what publishing it would
 * change on the screens and why, and offers the three things a person can do:
 * review it in the draft, publish it, or discard it. The assistant cannot do
 * any of the three (api/board_proposals.py).
 */

import type { BoardProposal } from '../api';
import type { Dashboard } from '../types';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import { Button } from './ui/ad';

/** The two things a proposal holds: a window's tiles and the board's arrangement. */
export type ProposalContent = Pick<BoardProposal, 'tiles' | 'arrange'>;

/** The board's tiles and arrangement as they are (what Review can be undone to). */
export function proposalContent(board: Dashboard): ProposalContent {
  for (const page of board.pages) {
    for (const widget of page.widgets) {
      if (widget.type === 'window') {
        const tiles = (widget.config as { tiles?: unknown[] } | undefined)?.tiles;
        return { tiles: Array.isArray(tiles) ? tiles : [], arrange: board.arrange ?? null };
      }
    }
  }
  return { tiles: [], arrange: board.arrange ?? null };
}

/** `board` with the proposal's tiles and arrangement; everything else is the board's own. */
export function withProposal(board: Dashboard, proposal: ProposalContent): Dashboard {
  const next = structuredClone(board);
  for (const page of next.pages) {
    for (const widget of page.widgets) {
      if (widget.type === 'window') {
        widget.config = { ...widget.config, tiles: structuredClone(proposal.tiles) };
        next.arrange = structuredClone(proposal.arrange);
        return next;
      }
    }
  }
  return next;
}

/** One line per kind of change, the tiles by their labels. */
function lines(summary: BoardProposal['summary']): string[] {
  return Object.entries(summary).flatMap(([kind, tiles]) => (Array.isArray(tiles) && tiles.length > 0
    ? [t(`admin.board.proposal.${kind}`, {
      tiles: tiles.map((tile) => isolate(typeof tile === 'string' ? tile : `${tile.tile} (${tile.size.toUpperCase()})`)).join(', '),
    })]
    : []));
}

export function BoardProposalNote({
  proposal,
  reviewing,
  busy,
  className,
  bodyClassName,
  listClassName,
  onReview,
  onPublish,
  onDiscard,
}: {
  proposal: BoardProposal;
  /** Review has put it in the draft on screen. */
  reviewing: boolean;
  busy: boolean;
  className: string;
  bodyClassName: string;
  listClassName: string;
  onReview: () => void;
  onPublish: () => void;
  onDiscard: () => void;
}) {
  const changes = lines(proposal.summary);
  const inDraft = reviewing || proposal.in_draft;
  return (
    <div className={`hda-note hda-note--accent ${className}`} role="region" aria-label={t('admin.board.proposal.title')}>
      <div className={bodyClassName}>
        <p>
          <strong>{t('admin.board.proposal.title')}</strong>
          <span className="text-ink-2">
            {t('admin.board.proposal.from', {
              key: isolate(proposal.by.key),
              when: new Date(proposal.updated_at).toLocaleString(),
            })}
          </span>
        </p>
        <ul className={listClassName}>
          {changes.map((line) => <li key={line}>{line}</li>)}
        </ul>
        {proposal.reasons.map((reason) => (
          <p key={reason} className="text-sm">{t('admin.board.proposal.why', { reason: isolate(reason) })}</p>
        ))}
        {proposal.outdated && !inDraft ? <p className="text-sm text-warn">{t('admin.board.proposal.outdated')}</p> : null}
        {inDraft ? <p className="text-sm text-ink-2">{t('admin.board.proposal.inDraft')}</p> : null}
      </div>
      <div className="flex flex-none flex-wrap items-center gap-2xs">
        {!inDraft && (
          <Button variant="quiet" size="tiny" disabled={busy} onClick={onReview}>
            {t('admin.board.proposal.review')}
          </Button>
        )}
        {!inDraft && (
          <Button variant="primary" size="tiny" disabled={busy} onClick={onPublish}>
            {t('admin.board.proposal.publish')}
          </Button>
        )}
        <Button variant="quiet" size="tiny" disabled={busy} onClick={onDiscard}>
          {t('admin.board.proposal.discard')}
        </Button>
      </div>
    </div>
  );
}
