/**
 * "This Homeframe's address" on Add a screen (ServerAddress.tsx): what to type
 * on a new screen that could not find the server by itself.
 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../../lib/serverOrigin', () => ({ useServerOrigin: () => 'http://192.0.2.20:8080/' }));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import { ServerAddress, typedAddress } from './ServerAddress';

registerCatalog('en', adminWords);

describe('this Homeframe\'s address', () => {
  it('is shown as it is typed on the screen', () => {
    render(<ServerAddress />);
    expect(screen.getByText("If a new screen asks for Homeframe's address, type this on it:", { exact: false })).toBeTruthy();
    expect(screen.getByText('192.0.2.20:8080')).toBeTruthy();
  });

  it('keeps https, which the screen cannot guess', () => {
    expect(typedAddress('https://home.example.net')).toBe('https://home.example.net');
    expect(typedAddress('http://homeframe.local:8080')).toBe('homeframe.local:8080');
  });
});
