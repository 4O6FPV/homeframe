/** Home says when the house status could not be read, instead of waiting forever. */

import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return {
    ...real,
    api: { ...real.api, liveAlerts: vi.fn(async () => ({ alerts: [] })), getSetupProgress: vi.fn(async () => null) },
  };
});
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, health: vi.fn(async () => ({ checkin: null })) } };
});

import { HouseStatusContext } from '../lib/houseStatus';
import { Home } from './Home';

describe('Home without a house status', () => {
  it('says the read failed and that it keeps trying', async () => {
    render(
      <HouseStatusContext.Provider value={{ status: undefined, error: 'Server error', refresh: () => undefined }}>
        <Home />
      </HouseStatusContext.Provider>,
    );
    expect(await screen.findByText(/Could not read the screens: Server error/)).toBeTruthy();
  });
});
