import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  createMessageWake, dropMessage, getMessages, onMessages, resetMessages, revealMessage, setMessages,
} from './messages.js';

/* Messages for a person or a room, as this screen holds them (backend
 * messages/): the list, a private one's words once shown, and the wake. */

const forSam = { id: 'aaaaaaaaaaaa', to_kind: 'person', for: 'Sam', text: 'The package is here', masked: false, urgent: false };
const secret = { id: 'bbbbbbbbbbbb', to_kind: 'person', for: 'Sam', text: null, masked: true, urgent: false };

describe('messages on this screen', () => {
  afterEach(() => resetMessages());

  it('tells its listeners at once and on every change', () => {
    const heard = vi.fn();
    onMessages(heard);
    expect(heard).toHaveBeenLastCalledWith([]);
    setMessages([forSam]);
    expect(heard).toHaveBeenLastCalledWith([forSam]);
    setMessages(null);
    expect(getMessages()).toEqual([]);
  });

  it('keeps a private message’s words once shown, across pushes that still say masked', () => {
    setMessages([secret]);
    revealMessage(secret.id, 'Your results came');
    setMessages([secret]);
    expect(getMessages()[0]).toMatchObject({ text: 'Your results came', masked: false, revealed: true });
    // Gone from the list: its words go too, and a later one by that id starts masked.
    setMessages([]);
    setMessages([secret]);
    expect(getMessages()[0].masked).toBe(true);
  });

  it('drops one at once on Got it', () => {
    setMessages([forSam, secret]);
    dropMessage(forSam.id);
    expect(getMessages().map((m) => m.id)).toEqual([secret.id]);
  });

  it('wakes a resting screen for a new message for this room, not for a private one on every screen', () => {
    const wake = vi.fn();
    const listener = createMessageWake(wake);
    listener([]);
    listener([secret]);
    expect(wake).not.toHaveBeenCalled();
    listener([secret, forSam]);
    expect(wake).toHaveBeenCalledTimes(1);
    listener([secret, forSam]);
    expect(wake).toHaveBeenCalledTimes(1);
    listener([{ ...secret, id: 'cccccccccccc', urgent: true }]);
    expect(wake).toHaveBeenCalledTimes(2);
  });
});
