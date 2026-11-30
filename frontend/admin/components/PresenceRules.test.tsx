/**
 * The audience-table editor (#75), against a stubbed API.
 *
 * The contract under test mirrors the server's: rules are an ordered list on
 * the dashboard record, edited through the patch → dirty → Save contract
 * (every mutation goes out as one `onChange({ presence_rules })` — the
 * component never calls a save API itself), order is the precedence and is
 * therefore editable, and a never-published target is disabled with the
 * reason in the label rather than discovered as a blank wall.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { Dashboard, PresenceRule } from '../types';

const { listPeople, listDashboards, getAccess } = vi.hoisted(() => ({
  listPeople: vi.fn(),
  listDashboards: vi.fn(),
  getAccess: vi.fn(),
}));

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return {
    ...real,
    api: { ...real.api, listPeople, listDashboards, getAccess },
  };
});

// Imported after the mock so the component sees the stubbed api.
import { PresenceRules } from './PresenceRules';

const ALEX = 'person.alex';
const SAM = 'person.sam';

function person(entityId: string, name: string) {
  return {
    id: entityId.replace('.', '_'),
    entity_id: entityId,
    name,
    ha_name: name,
    display_name: '',
    has_photo: false,
    photo_url: null,
    crop: { focal_x: 0.5, focal_y: 0.38, zoom: 1 },
    uploaded_at: null,
    in_ha: true,
  };
}

function summary(id: string, published: boolean) {
  return {
    id,
    name: id,
    profile_id: 'pi-15in-1080p',
    type: 'standard',
    version: 1,
    updated_at: '',
    published,
    widget_count: 0,
  };
}

function board(rules: PresenceRule[] = []): Dashboard {
  return {
    id: 'family',
    name: 'Family',
    profile_id: 'pi-15in-1080p',
    type: 'standard',
    background: { kind: 'solid', value: '', blur: 0, dim: 0 },
    presence_rules: rules,
    pages: [],
    version: 1,
    revision: 0,
    updated_at: '',
    schema_version: 1,
  };
}

const AWAY_RULE: PresenceRule = {
  enabled: true,
  when: { household: 'nobody_home' },
  dashboard_id: 'family-away',
};

beforeEach(() => {
  vi.clearAllMocks();
  listPeople.mockResolvedValue({
    people: [person(ALEX, 'Alex'), person(SAM, 'Sam')],
  });
  listDashboards.mockResolvedValue({
    dashboards: [
      summary('family', true),
      summary('family-away', true),
      summary('half-done', false),
    ],
  });
  // The trusted LAN is configured by default, so home/away is usable and the
  // gating tests below opt into the unconfigured case explicitly.
  getAccess.mockResolvedValue({ guest_dashboard_id: null, local_network_configured: true });
});

describe('PresenceRules', () => {
  it('says the empty state means everyone sees this board', async () => {
    render(<PresenceRules dashboard={board()} onChange={vi.fn()} />);

    expect(await screen.findByText(/everyone assigned this board/i)).toBeTruthy();
  });

  it('adds a rule as a patch, seeded pointing at this board', async () => {
    const onChange = vi.fn();
    render(<PresenceRules dashboard={board()} onChange={onChange} />);

    fireEvent.click(await screen.findByRole('button', { name: /add rule/i }));

    expect(onChange).toHaveBeenCalledWith({
      presence_rules: [{ enabled: true, when: {}, dashboard_id: 'family' }],
    });
  });

  it('says first-match-wins out loud once rules exist', async () => {
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={vi.fn()} />);

    expect(await screen.findByText(/first matching rule wins/i)).toBeTruthy();
  });

  it('edits a selector as a whole-list patch', async () => {
    const onChange = vi.fn();
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={onChange} />);

    fireEvent.change(await screen.findByLabelText('Rule 1 household'), {
      target: { value: 'everyone_home' },
    });

    expect(onChange).toHaveBeenCalledWith({
      presence_rules: [
        { ...AWAY_RULE, when: { household: 'everyone_home' } },
      ],
    });
  });

  it('moves a person between must-be-home and must-be-away lists', async () => {
    const onChange = vi.fn();
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={onChange} />);

    fireEvent.change(await screen.findByLabelText('Rule 1: Alex'), {
      target: { value: 'home' },
    });

    expect(onChange).toHaveBeenCalledWith({
      presence_rules: [
        {
          ...AWAY_RULE,
          when: { ...AWAY_RULE.when, persons_home: [ALEX], persons_away: [] },
        },
      ],
    });
  });

  it('reorders rules, because order is the precedence', async () => {
    const second: PresenceRule = {
      enabled: true,
      when: { viewer: ALEX },
      dashboard_id: 'family',
    };
    const onChange = vi.fn();
    render(<PresenceRules dashboard={board([AWAY_RULE, second])} onChange={onChange} />);

    fireEvent.click(await screen.findByRole('button', { name: /move rule 2 up/i }));

    expect(onChange).toHaveBeenCalledWith({ presence_rules: [second, AWAY_RULE] });
  });

  it('cannot move the first rule up or the last down', async () => {
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={vi.fn()} />);

    const up = await screen.findByRole('button', { name: /move rule 1 up/i });
    const down = screen.getByRole('button', { name: /move rule 1 down/i });
    expect((up as HTMLButtonElement).disabled).toBe(true);
    expect((down as HTMLButtonElement).disabled).toBe(true);
  });

  it('removes a rule', async () => {
    const onChange = vi.fn();
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={onChange} />);

    fireEvent.click(await screen.findByRole('button', { name: /remove rule 1/i }));

    expect(onChange).toHaveBeenCalledWith({ presence_rules: [] });
  });

  it('disables a never-published target and says why in the label', async () => {
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={vi.fn()} />);
    await screen.findByLabelText('Rule 1 serves');

    await waitFor(() => {
      const option = screen.getByRole('option', {
        name: /half-done — not published yet/i,
      }) as HTMLOptionElement;
      expect(option.disabled).toBe(true);
    });
  });

  it('summarises a rule in words, with people by name', async () => {
    const rule: PresenceRule = {
      enabled: true,
      when: { viewer: ALEX, household: 'nobody_home' },
      dashboard_id: 'family-away',
    };
    render(<PresenceRules dashboard={board([rule])} onChange={vi.fn()} />);

    expect(
      await screen.findByText(/Alex is asking and nobody is home/i),
    ).toBeTruthy();
  });

  it('greys out home/away and warns when no trusted LAN is configured', async () => {
    getAccess.mockResolvedValue({ guest_dashboard_id: null, local_network_configured: false });
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={vi.fn()} />);

    // The warning names the exact env var, so the fix is the copy, not a hunt.
    expect(await screen.findByText(/Home and away need your home network first/)).toBeTruthy();

    await waitFor(() => {
      const option = screen.getByRole('option', {
        name: /on the home network/i,
      }) as HTMLOptionElement;
      expect(option.disabled).toBe(true);
    });
    expect(
      (screen.getByRole('option', { name: /away from home/i }) as HTMLOptionElement).disabled,
    ).toBe(true);
    // "Any network" is never gated — clearing the condition must always work.
    expect(
      (screen.getByRole('option', { name: /any network/i }) as HTMLOptionElement).disabled,
    ).toBe(false);
  });

  it('leaves home/away usable when the trusted LAN is configured', async () => {
    render(<PresenceRules dashboard={board([AWAY_RULE])} onChange={vi.fn()} />);
    await screen.findByLabelText('Rule 1 network');

    await waitFor(() => {
      expect(
        (screen.getByRole('option', { name: /on the home network/i }) as HTMLOptionElement)
          .disabled,
      ).toBe(false);
    });
    expect(screen.queryByText(/Home and away need your home network first/)).toBeNull();
  });

  it('keeps a network value already set on a rule selectable even when unconfigured', async () => {
    getAccess.mockResolvedValue({ guest_dashboard_id: null, local_network_configured: false });
    const local: PresenceRule = {
      enabled: true,
      when: { network: 'local' },
      dashboard_id: 'family',
    };
    render(<PresenceRules dashboard={board([local])} onChange={vi.fn()} />);
    await screen.findByText(/Home and away need your home network first/);

    // The one already on the record stays changeable, so a rule authored before
    // the CIDR was removed can still be corrected or cleared.
    expect(
      (screen.getByRole('option', { name: /on the home network/i }) as HTMLOptionElement).disabled,
    ).toBe(false);
    // But the other gated option is still off-limits.
    expect(
      (screen.getByRole('option', { name: /away from home/i }) as HTMLOptionElement).disabled,
    ).toBe(true);
  });
});
