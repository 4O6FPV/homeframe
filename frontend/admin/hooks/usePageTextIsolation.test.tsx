/**
 * The admin's English, on a right-to-left page.
 *
 * A sentence the admin still writes in English has to read as English inside a
 * mirrored page: its number at its own start and its full stop at its own end.
 * What it must not do is reach a person's clipboard with invisible marks in it,
 * or touch a sentence that has nothing in it that could move.
 */
import { render, waitFor } from '@testing-library/react';
import { createPortal } from 'react-dom';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { usePageTextIsolation } from './usePageTextIsolation';

const LRI = '\u2066';
const PDI = '\u2069';

function Sample({ sentence, placeholder }: { sentence: string; placeholder?: string }) {
  usePageTextIsolation('rtl');
  return (
    <div>
      <h2>{sentence}</h2>
      <p>Lights off</p>
      <code>{sentence}</code>
      <input placeholder={placeholder ?? ''} readOnly />
    </div>
  );
}

function Switch({ dir }: { dir: 'ltr' | 'rtl' }) {
  usePageTextIsolation(dir);
  return (
    <div>
      <h2>Saved 3 rooms.</h2>
      <code>Saved 3 rooms.</code>
      <input placeholder="4 to 12 digits" readOnly />
    </div>
  );
}

beforeEach(() => { document.documentElement.setAttribute('dir', 'rtl'); });
afterEach(() => { document.documentElement.removeAttribute('dir'); });

describe('English on a right-to-left admin page', () => {
  it('isolates a sentence whose number and full stop could move', () => {
    const { container } = render(<Sample sentence="Everything's working." />);
    expect(container.querySelector('h2')?.textContent).toBe(`${LRI}Everything's working.${PDI}`);
  });

  it('leaves a sentence with nothing that can move alone', () => {
    const { container } = render(<Sample sentence="Everything's working." />);
    expect(container.querySelector('p')?.textContent).toBe('Lights off');
  });

  it('leaves text a person copies out of the page exactly as it is', () => {
    const { container } = render(<Sample sentence="4 to 12 digits" />);
    expect(container.querySelector('code')?.textContent).toBe('4 to 12 digits');
  });

  it('isolates a field placeholder the same way', () => {
    const { container } = render(<Sample sentence="Done." placeholder="4 to 12 digits" />);
    expect(container.querySelector('input')?.placeholder).toBe(`${LRI}4 to 12 digits${PDI}`);
  });

  it('isolates what React writes after the first render', async () => {
    const { container, rerender } = render(<Sample sentence="Done." />);
    rerender(<Sample sentence="Saved 3 rooms." />);
    await waitFor(() => expect(container.querySelector('h2')?.textContent).toBe(`${LRI}Saved 3 rooms.${PDI}`));
  });

  it('takes its marks off again when the page goes back to left to right', async () => {
    const { container, rerender } = render(<Switch dir="rtl" />);
    expect(container.querySelector('h2')?.textContent).toBe(`${LRI}Saved 3 rooms.${PDI}`);
    expect(container.querySelector('input')?.placeholder).toBe(`${LRI}4 to 12 digits${PDI}`);
    document.documentElement.setAttribute('dir', 'ltr');
    rerender(<Switch dir="ltr" />);
    await waitFor(() => expect(container.querySelector('h2')?.textContent).toBe('Saved 3 rooms.'));
    expect(container.querySelector('input')?.placeholder).toBe('4 to 12 digits');
    expect(container.querySelector('code')?.textContent).toBe('Saved 3 rooms.');
  });

  it('does nothing at all on a left-to-right page', () => {
    document.documentElement.setAttribute('dir', 'ltr');
    const { container } = render(<Sample sentence="Everything's working." placeholder="4 to 12 digits" />);
    expect(container.querySelector('h2')?.textContent).toBe("Everything's working.");
    expect(container.querySelector('input')?.placeholder).toBe('4 to 12 digits');
  });
});

/** The ways a component holds a sentence that must be left as React wrote it. */
function Pieces({ name }: { name: string }) {
  usePageTextIsolation('rtl');
  return (
    <div>
      <p id="split">Pick a board for {name} to see it here.</p>
      <p id="around">Open the <strong>Security.</strong> tab.</p>
      <p id="nested">See <span><b>3 items.</b></span></p>
      <p id="row"><span>Rooms: 3.</span><span>Lights off</span></p>
      <code><span id="token">abc-123.def</span></code>
      <div id="typed" contentEditable suppressContentEditableWarning>Note 1.</div>
      <select defaultValue="Every 5 minutes.">
        <option id="bare">Every 5 minutes.</option>
        <option id="valued" value="10">Every 10 minutes.</option>
      </select>
      {createPortal(<div id="dialog">Delete 2 rooms?</div>, document.body)}
    </div>
  );
}

describe('a sentence React holds in pieces, and words that are not the page\'s', () => {
  const text = (container: ParentNode, id: string) => container.querySelector(`#${id}`)?.textContent;

  it('leaves a sentence written around a value exactly as it is', async () => {
    const { container, rerender } = render(<Pieces name="Kitchen" />);
    expect(text(container, 'split')).toBe('Pick a board for Kitchen to see it here.');
    rerender(<Pieces name="Den 2." />);
    await waitFor(() => expect(text(container, 'split')).toBe('Pick a board for Den 2. to see it here.'));
  });

  it('leaves a sentence written around an element, and the element in it, as they are', () => {
    const { container } = render(<Pieces name="Kitchen" />);
    expect(text(container, 'around')).toBe('Open the Security. tab.');
    expect(text(container, 'nested')).toBe('See 3 items.');
  });

  it('isolates each of two elements that are sentences side by side', () => {
    const { container } = render(<Pieces name="Kitchen" />);
    expect(text(container, 'row')).toBe(`${LRI}Rooms: 3.${PDI}Lights off`);
  });

  it('leaves copied and typed text alone however deep it sits', () => {
    const { container } = render(<Pieces name="Kitchen" />);
    expect(text(container, 'token')).toBe('abc-123.def');
    expect(text(container, 'typed')).toBe('Note 1.');
  });

  it('never changes the value an option answers with', () => {
    const { container } = render(<Pieces name="Kitchen" />);
    expect(container.querySelector<HTMLOptionElement>('#bare')?.value).toBe('Every 5 minutes.');
    expect(container.querySelector<HTMLOptionElement>('#valued')?.value).toBe('10');
    expect(text(container, 'valued')).toBe(`${LRI}Every 10 minutes.${PDI}`);
  });

  it('reaches a dialog rendered beside the admin\'s root', () => {
    render(<Pieces name="Kitchen" />);
    expect(document.getElementById('dialog')?.textContent).toBe(`${LRI}Delete 2 rooms?${PDI}`);
  });
});
