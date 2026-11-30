/**
 * The household's photographs.
 *
 * A decoration that can fail. Everything here is about it failing quietly: one
 * request no matter how many widgets ask, no retry storm when the endpoint is
 * unreachable, and a panel that renders perfectly well with no photographs at
 * all.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  _resetPeople,
  avatarStyle,
  loadPeople,
  onPeopleLoaded,
  peopleByEntity,
  personFor,
} from './people.js';

const ALEX = {
  id: 'person_alex',
  entity_id: 'person.alex',
  name: 'Alex',
  has_photo: true,
  photo_url: '/api/people/person_alex/photo?v=2',
  crop: { focal_x: 0.4, focal_y: 0.25, zoom: 1.6 },
};

function ok(people) {
  return vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ people }) }));
}

beforeEach(() => {
  _resetPeople();
});

describe('loading', () => {
  it('keys people by their Home Assistant entity id', async () => {
    await loadPeople(ok([ALEX]));
    expect(personFor('person.alex')).toEqual(ALEX);
    expect(peopleByEntity()['person.alex'].name).toBe('Alex');
  });

  it('asks once however many widgets want it', async () => {
    // Three people tiles on one dashboard would otherwise open three
    // connections for the same dozen rows, during first paint.
    const fetcher = ok([ALEX]);
    await Promise.all([loadPeople(fetcher), loadPeople(fetcher), loadPeople(fetcher)]);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('does not ask again once it has an answer', async () => {
    const fetcher = ok([ALEX]);
    await loadPeople(fetcher);
    await loadPeople(fetcher);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('skips a row with no entity id rather than keying it undefined', async () => {
    await loadPeople(ok([{ id: 'x', name: 'Nobody' }, ALEX]));
    expect(Object.keys(peopleByEntity())).toEqual(['person.alex']);
  });
});

describe('when it fails', () => {
  it('reports no photographs rather than throwing', async () => {
    const fetcher = vi.fn(() => Promise.reject(new Error('offline')));
    await expect(loadPeople(fetcher)).resolves.toEqual({});
    expect(personFor('person.alex')).toBeNull();
  });

  it('treats a non-OK response as no photographs', async () => {
    const fetcher = vi.fn(() => Promise.resolve({ ok: false, status: 401 }));
    await expect(loadPeople(fetcher)).resolves.toEqual({});
  });

  it('does not retry on every render after a failure', async () => {
    // The failure is cached deliberately: retrying turns one unreachable
    // endpoint into a request per frame on a device that has to hold 60fps.
    const fetcher = vi.fn(() => Promise.reject(new Error('offline')));
    await loadPeople(fetcher);
    await loadPeople(fetcher);
    await loadPeople(fetcher);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});

describe('telling widgets when they arrive', () => {
  it('calls a listener once the photographs land', async () => {
    const seen = vi.fn();
    onPeopleLoaded(seen);
    await loadPeople(ok([ALEX]));
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it('calls a late subscriber immediately', async () => {
    await loadPeople(ok([ALEX]));
    const seen = vi.fn();
    onPeopleLoaded(seen);
    expect(seen).toHaveBeenCalledWith(expect.objectContaining({ 'person.alex': ALEX }));
  });

  it('still fires when the fetch failed, so widgets stop waiting', async () => {
    const seen = vi.fn();
    onPeopleLoaded(seen);
    await loadPeople(vi.fn(() => Promise.reject(new Error('offline'))));
    expect(seen).toHaveBeenCalledWith({});
  });

  it('does not call a listener that unsubscribed', async () => {
    const seen = vi.fn();
    const off = onPeopleLoaded(seen);
    off();
    await loadPeople(ok([ALEX]));
    expect(seen).not.toHaveBeenCalled();
  });
});

describe('framing', () => {
  it('turns a focal point and zoom into CSS', () => {
    expect(avatarStyle(ALEX)).toEqual({
      objectPosition: '40% 25%',
      transform: 'scale(1.6)',
    });
  });

  it('falls back to a face-height default rather than the centre', () => {
    // Faces sit above the middle of nearly every photograph of a person.
    expect(avatarStyle({ crop: {} }).objectPosition).toBe('50% 38%');
  });

  it('returns nothing for a person with no photograph', () => {
    expect(avatarStyle(null)).toEqual({});
    expect(avatarStyle({})).toEqual({});
  });
});
