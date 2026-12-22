/** A whole sentence with elements in it (#74): one message, the elements placed by it. */
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
import { sentence } from './sentence';

registerCatalog('en', adminWords);


describe('sentence', () => {
  it('reads word for word as the pieces did, the element where its placeholder is', () => {
    const { container } = render(<p>{sentence('admin.solo.acct.code', { code: <strong>AB-12</strong> })}</p>);
    expect(container.innerHTML).toBe('<p>Code: <strong>AB-12</strong></p>');
    const before = render(<p>{'Code:'} <strong>AB-12</strong></p>).container;
    expect(container.textContent).toBe(before.textContent);
  });

  it('puts the element where the translation wants it, and formats the rest with t', () => {
    registerCatalog('en', { 'demo.rule': '{who} has {count, plural, one {# rule} other {# rules}} {link}' });
    const { container } = render(<p>{sentence('demo.rule', { who: 'Sam', count: 2, link: <a href="#x">here</a> })}</p>);
    expect(container.innerHTML).toBe('<p>Sam has 2 rules <a href="#x">here</a></p>');
  });

  it('without elements it is just t', () => {
    expect(sentence('admin.people.wake.title', { summary: 'Weekdays 7:00' })).toBe('OK-to-wake clock: Weekdays 7:00');
  });

  it('every converted English sentence reads as before', () => {
    const cases: [string, Record<string, unknown>, string][] = [
      ['admin.found.thisAddress', { address: <b>hf.local:8080</b> },
        "If a new screen asks for Homeframe's address, type this on it: hf.local:8080"],
      ['admin.found.waiting.code', { code: <code>1234</code> }, 'code 1234'],
      ['admin.support.ssh.command.host', { command: <code>ssh pi@den.local</code> }, 'or, by name: ssh pi@den.local'],
      ['admin.customTiles.review.hash', { hash: <span>abc123</span> }, 'Fingerprint: abc123'],
      ['admin.automation.requests.rule', { name: 'Night', when: <span>door opens</span>, action: 'show Night', where: 'every screen' },
        'Proposes a rule, “Night”: when door opens, show Night, on every screen.'],
    ];
    for (const [id, values, english] of cases) {
      const { container } = render(<p>{sentence(id, values)}</p>);
      expect(container.textContent).toBe(english);
    }
  });
});
