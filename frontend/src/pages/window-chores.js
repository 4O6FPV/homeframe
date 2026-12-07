/**
 * Chores, routines and points: the house menu's job chart (backend chores/).
 *
 * A child walks up to the wall and taps their own face; their day is there in
 * big rows — tap one and it is done, a calm tick and a point total that moves.
 * Routines (getting ready, bedtime) are the same rows in order. Spending points
 * needs a grown-up: on their own phone it is a second tap, on a wall it is
 * their PIN, typed on a keypad in the sheet (the window's way of asking, not a
 * dialog over the picture) and checked by the server, never here.
 *
 * Everything the chart says comes from the server, which also owns the day:
 * what is late, what midnight rolled over. A tap shows at once (`is-pending`)
 * and the server's answer replaces it; a refusal puts the row back and says why.
 * No animation beyond a short fade of the tick, and none on the low tier.
 *
 * What the house adds (#145): a chore a sensor made (the dishwasher finished)
 * is a row like any other; an away person's pressing chores are offered under
 * "Up for grabs" to whoever is at home, and a tap claims one for the face that
 * is chosen; a line says what finishing everything unlocks; and each pet has a
 * "fed" row that says when and by whom, so nobody feeds the dog twice (a
 * second feeding inside two hours is asked for twice).
 */

import { el, NAME } from '../core/dom.js';
import { revealWhenDecoded } from '../core/picture-bg.js';
import { formatTime, firstChars, isolate } from '../core/format.js';
import { avatarStyle } from '../core/people.js';
import { chip, chips, faceCircle, label, rowLevel, rowName } from './window-parts.js';
import { getJson, postJson } from '../runtime/api.js';
import { t } from '../core/i18n.js';

const REFRESH_MS = 60_000;

/** The server's endpoints (api/chores.py), as the sheet uses them. */
export const choresIo = {
  today: () => getJson('/api/chores/today'),
  done: (choreId, done) => postJson(`/api/chores/${encodeURIComponent(choreId)}/done`, { done }),
  step: (routineId, index, done) =>
    postJson(`/api/chores/routines/${encodeURIComponent(routineId)}/steps/${index}`, { done }),
  claim: (choreId, person) => postJson(`/api/chores/${encodeURIComponent(choreId)}/claim`, { person }),
  fed: (petId, person, again = false) =>
    postJson(`/api/chores/pets/${encodeURIComponent(petId)}/fed`, { ...(person ? { person } : {}), again }),
  redeem: (rewardId, person, pin = null) =>
    postJson(`/api/chores/rewards/${encodeURIComponent(rewardId)}/redeem`, { person, ...(pin ? { pin } : {}) }),
};

/** "by 6:00 PM", "after 3:00 PM", "3:00–6:00 PM", or nothing. */
export function windowWords(window = {}) {
  const t = (hhmm) => {
    const [h, m] = hhmm.split(':').map(Number);
    return formatTime(new Date(2000, 0, 1, h, m));
  };
  if (window.start && window.end) return `${t(window.start)}–${t(window.end)}`;
  if (window.end) return `by ${t(window.end)}`;
  if (window.start) return `after ${t(window.start)}`;
  return '';
}

const clock = (iso) => formatTime(new Date(iso));

/** What a chore's row says beside its name. */
export function choreLine(chore) {
  let when = chore.state === 'late' ? (chore.once ? 'Still to do' : 'Late') : windowWords(chore.window);
  // A sensor's chore that fell due overnight: "by 8:00 AM tomorrow".
  if (!when && chore.sensor && chore.due_at) when = t('chores.due.tomorrow', { time: clock(chore.due_at) });
  const points = chore.points ? `+${chore.points}` : '';
  return [when, chore.offered ? t('chores.offered') : '', points].filter(Boolean).join(' · ');
}

/** A feeding inside this long of the last one is asked for twice. */
export const FED_RECENTLY_MS = 2 * 3600_000;

/** "Fed at 7:12 AM by Sam", "Fed at 7:12 AM", or "Not fed yet today". */
export function fedWords(pet) {
  const last = pet.fed?.[pet.fed.length - 1];
  if (!last) return t('chores.pets.notFed');
  return last.by_name
    ? t('chores.pets.fedBy', { time: clock(last.at), name: last.by_name })
    : t('chores.pets.fed', { time: clock(last.at) });
}

/** What finishing everything unlocks, as the chart says it. */
export function unlockWords(unlock) {
  if (unlock.state === 'unlocked') {
    if (!unlock.off_at) return t('chores.unlock.on', { name: unlock.name });
    const [h, m] = unlock.off_at.split(':').map(Number);
    return t('chores.unlock.onUntil', { name: unlock.name, time: formatTime(new Date(2000, 0, 1, h, m)) });
  }
  if (unlock.state === 'ended') return t('chores.unlock.ended', { name: unlock.name });
  return t('chores.unlock.locked', { name: unlock.name });
}

const pointsWords = (n) => `${n} ${Math.abs(n) === 1 ? 'point' : 'points'}`;

/** Whose chart opens first: whoever still has the most to do, kids before grown-ups. */
export function firstPerson(people = []) {
  const ranked = [...people].sort((a, b) => (b.kid - a.kid) || (b.due - a.due));
  return ranked[0]?.id ?? null;
}

/** Their color from People (#rrggbb), or null: the ring round their face. */
export function personColour(person) {
  return /^#[0-9a-f]{6}$/i.test(person?.colour ?? '') ? person.colour : null;
}

function face(person) {
  const initial = el('span', { text: firstChars(person.name || '?'), attrs: { ...NAME } });
  const circle = !person.photo_url ? faceCircle([initial])
    // Whole once decoded, never drawn in (UI-STANDARDS MOT-9): the circle holds its place meanwhile.
    : faceCircle([revealWhenDecoded(el('img', {
      attrs: { alt: '', decoding: 'async', src: person.photo_url },
      style: avatarStyle(person),
      on: { error: (event) => event.target.replaceWith(initial) },
    }))]);
  const colour = personColour(person);
  if (colour) circle.style.setProperty('--hd-person-colour', colour);
  return circle;
}

/** The tick a row carries: a ring, filled when done (drawn in CSS). */
const tick = () => el('span', { class: 'hd-chores__tick', attrs: { 'aria-hidden': 'true' } });

/**
 * The sheet. `io` is the server (choresIo, or a test's stand-in); `say` puts
 * a short line on the glass (the window's note).
 */
export function choresSheet(io = choresIo, { say = () => {} } = {}) {
  let view = null;
  let chosen = null;
  let asking = null; // { reward, digits } while the PIN pad is open
  let armedPet = null; // the pet whose second "fed" tap is being waited for
  let gone = false;
  let timer = null;

  const strip = el('div', { class: 'hd-chores__people', attrs: { role: 'tablist', 'aria-label': 'Whose chores' } });
  const body = el('div', { class: 'hd-chores__body' });
  const root = el('div', { class: 'hd-chores', children: [strip, body] });

  const take = (next) => {
    if (gone || !next) return;
    view = next;
    if (!view.people.some((p) => p.id === chosen)) chosen = firstPerson(view.people);
    draw();
  };

  const load = async () => {
    try {
      take(await io.today());
    } catch {
      if (!view && !gone) body.replaceChildren(el('p', { class: 'hd-chores__empty', text: 'The chore chart did not answer' }));
    }
  };

  /* One tap, one tick. The redraw after the first tap of a double tap puts a
   * new row under the finger, and its second tap took the tick back off (the
   * kitchen's dishes, 2026-11-27; UI-STANDARDS RESP-6). A row pressed again
   * within this long of its last press is the same press. */
  const REPEAT_MS = 600;
  const lastPress = new Map();
  const fresh = (key, now = Date.now()) => {
    const before = lastPress.get(key) ?? 0;
    lastPress.set(key, now);
    return now - before >= REPEAT_MS;
  };

  /** Show the change at once; the server's view replaces it, or a refusal puts it back. */
  async function act(node, call, failText) {
    node.classList.add('is-pending');
    try {
      take(await call());
      return true;
    } catch (error) {
      node.classList.remove('is-pending');
      say(error?.message && error.status < 500 ? error.message : failText);
      draw();
      return false;
    }
  }

  function choreRow(chore) {
    const done = chore.state === 'done';
    const doneWords = chore.for_name ? t('chores.done.for', { name: chore.for_name }) : 'Done';
    const level = Object.assign(rowLevel(), { textContent: done ? doneWords : choreLine(chore) });
    const node = el('button', {
      class: ['hd-chores__item', done ? 'is-done' : null, chore.state === 'late' ? 'is-late' : null,
        chore.state === 'later' ? 'is-later' : null],
      attrs: { type: 'button', 'data-control': '', 'aria-pressed': String(done) },
      children: [tick(), rowName(chore.name), level],
    });
    node.addEventListener('click', () => {
      if (!fresh(`chore:${chore.id}`)) return;
      node.classList.toggle('is-done', !done);
      void act(node, () => io.done(chore.id, !done), 'That did not save');
    });
    return node;
  }

  function routineBlock(routine) {
    const steps = routine.steps.map((step, index) => {
      const node = el('button', {
        class: ['hd-chores__item', 'hd-chores__item--step', step.done ? 'is-done' : null],
        attrs: { type: 'button', 'data-control': '', 'aria-pressed': String(step.done) },
        children: [tick(), el('span', { class: 'hd-chores__num', text: String(index + 1) }), rowName(step.text)],
      });
      node.addEventListener('click', () => {
        if (!fresh(`step:${routine.id}:${index}`)) return;
        node.classList.toggle('is-done', !step.done);
        void act(node, () => io.step(routine.id, index, !step.done), 'That did not save');
      });
      return node;
    });
    const said = routine.done ? 'All done' : [windowWords(routine.window), routine.points ? `+${routine.points}` : '']
      .filter(Boolean).join(' · ');
    return el('div', {
      class: ['hd-chores__routine', routine.done ? 'is-done' : null],
      children: [label(said ? `${isolate(routine.name)} · ${said}` : routine.name), el('div', { class: 'hd-chores__list', children: steps })],
    });
  }

  /** An away person's chore, offered to the face that is chosen: a tap claims it. */
  function grabRow(grab, person) {
    const said = [t('chores.grabs.from', { name: grab.from_name }), grab.points ? `+${grab.points}` : ''];
    const level = Object.assign(rowLevel(), { textContent: said.filter(Boolean).join(' · ') });
    const node = el('button', {
      class: ['hd-chores__item', 'hd-chores__item--grab'],
      attrs: { type: 'button', 'data-control': '', 'aria-pressed': 'false' },
      children: [tick(), rowName(grab.name), level],
    });
    node.addEventListener('click', () => {
      if (!fresh(`grab:${grab.id}`)) return;
      node.classList.add('is-done');
      void act(node, () => io.claim(grab.id, person.id), t('chores.notSaved')).then((ok) => {
        if (ok && !gone) say(t('chores.grabs.claimed', { name: person.name, chore: grab.name }));
      });
    });
    return node;
  }

  /** A pet's "fed" row: when and by whom; a tap records a feeding by the chosen face. */
  function petRow(pet, person) {
    const last = pet.fed?.[pet.fed.length - 1];
    const level = Object.assign(rowLevel(), { textContent: fedWords(pet) });
    const node = el('button', {
      class: ['hd-chores__item', 'hd-chores__pet', last ? 'is-done' : null],
      attrs: { type: 'button', 'data-control': '', 'aria-label': `${t('chores.pets.feed', { name: pet.name })}. ${fedWords(pet)}` },
      children: [tick(), rowName(pet.name), level],
    });
    const feed = (again) => act(node, () => io.fed(pet.id, person?.id ?? null, again), t('chores.notSaved'));
    node.addEventListener('click', () => {
      if (!fresh(`pet:${pet.id}`)) return;
      const recent = last && Date.now() - new Date(last.at).getTime() < FED_RECENTLY_MS;
      if (!recent) return void feed(false);
      // Fed a moment ago: say so, and feed again only on a second tap.
      if (armedPet === pet.id) {
        armedPet = null;
        return void feed(true);
      }
      armedPet = pet.id;
      level.textContent = t('chores.pets.again', { words: fedWords(pet) });
      node.classList.add('is-armed');
      setTimeout(() => {
        if (armedPet !== pet.id) return;
        armedPet = null;
        if (!gone) draw();
      }, 4000);
    });
    return node;
  }

  function petsBlock(person) {
    if (!view.pets?.length) return [];
    return [label(t('chores.pets.title')), el('div', { class: 'hd-chores__list', children: view.pets.map((pet) => petRow(pet, person)) })];
  }

  function rewardChips(person) {
    const theirs = (view.rewards ?? []).filter((r) => !r.people?.length || r.people.includes(person.id));
    if (!theirs.length) return null;
    return chips(theirs.map((reward) => {
      const node = chip(`${isolate(reward.name)} · ${reward.cost}`, () => {
        if (person.points < reward.cost) return say(`${pointsWords(reward.cost - person.points)} to go`);
        if (view.adult_here) return confirmSpend(node, reward, person);
        asking = { reward, person, digits: '' };
        draw();
      });
      node.classList.add('hd-chores__reward');
      node.classList.toggle('is-short', person.points < reward.cost);
      return node;
    }));
  }

  /** On a grown-up's own phone: a second tap is the approval. */
  function confirmSpend(node, reward, person) {
    if (node.classList.contains('is-armed')) {
      node.classList.remove('is-armed');
      void act(node, () => io.redeem(reward.id, person.id), 'That did not go through').then((ok) => {
        if (ok && !gone) say(`${isolate(reward.name)} for ${isolate(person.name)}`);
      });
      return;
    }
    node.classList.add('is-armed');
    node.querySelector('span').textContent = `Tap again to spend ${reward.cost}`;
    setTimeout(() => {
      if (!node.classList.contains('is-armed')) return;
      node.classList.remove('is-armed');
      node.querySelector('span').textContent = `${isolate(reward.name)} · ${reward.cost}`;
    }, 4000);
  }

  /** On a wall: a grown-up's PIN, typed here, checked by the server. */
  function pinPad() {
    const { reward, person } = asking;
    const shown = el('div', { class: 'hd-chores__pin-dots', attrs: { 'aria-live': 'polite' }, text: '•'.repeat(asking.digits.length) || ' ' });
    const press = (key) => {
      if (key === 'back') asking.digits = asking.digits.slice(0, -1);
      else if (asking.digits.length < 12) asking.digits += key;
      shown.textContent = '•'.repeat(asking.digits.length) || ' ';
    };
    const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'back', '0', 'ok'].map((key) => {
      if (key === 'back') return chip(null, () => press('back'), { iconName: 'backspace', label: 'Delete' });
      if (key === 'ok') {
        return chip('Spend', () => {
          const pin = asking.digits;
          if (pin.length < 4) return say('A PIN is at least four digits');
          const pad = root.querySelector('.hd-chores__pin');
          pad?.classList.add('is-pending');
          io.redeem(reward.id, person.id, pin).then((next) => {
            asking = null;
            take(next);
            if (!gone) say(`${isolate(reward.name)} for ${isolate(person.name)}`);
          }, (error) => {
            if (gone) return;
            // A wrong PIN keeps the pad, emptied; anything else closes it.
            asking = error?.code === 'pin_wrong' ? { reward, person, digits: '' } : null;
            say(error?.message && error.status < 500 ? error.message : 'That did not go through');
            draw();
          });
        }, { solid: true });
      }
      return chip(key, () => press(key));
    });
    return el('div', {
      class: 'hd-chores__pin',
      children: [
        label(`${isolate(reward.name)} for ${isolate(person.name)} — a grown-up's PIN`),
        shown,
        el('div', { class: 'hd-chores__keys', children: keys }),
        chips([chip('Cancel', () => { asking = null; draw(); })]),
      ],
    });
  }

  function draw() {
    if (!view) return;
    strip.replaceChildren(...view.people.map((person) => el('button', {
      class: ['hd-chores__person', person.id === chosen ? 'is-chosen' : null],
      attrs: { type: 'button', role: 'tab', 'data-control': '', 'aria-selected': String(person.id === chosen) },
      children: [face(person), el('span', { class: 'hd-chores__who', children: [
        el('b', { text: person.name, attrs: { ...NAME } }),
        el('span', { text: person.due ? `${person.due} to do` : 'All done' }),
      ] })],
      on: { click: () => { chosen = person.id; asking = null; draw(); } },
    })));
    const person = view.people.find((p) => p.id === chosen);
    if (!person) {
      body.replaceChildren(el('p', { class: 'hd-chores__empty', text: 'No chores yet. They are set up in the admin, under Rooms & people.' }), ...petsBlock(null));
      return;
    }
    if (asking) {
      body.replaceChildren(pinPad());
      return;
    }
    const chores = person.chores.length
      ? el('div', { class: 'hd-chores__list', children: person.chores.map(choreRow) })
      : null;
    const allDone = person.chores.length > 0 && person.due === 0;
    const rewards = rewardChips(person);
    const grabs = person.grabs?.length
      ? el('div', { class: 'hd-chores__list', children: person.grabs.map((grab) => grabRow(grab, person)) })
      : null;
    const unlocks = (person.unlocks ?? []).map((unlock) => el('p', {
      class: ['hd-chores__unlock', `is-${unlock.state}`], text: unlockWords(unlock),
    }));
    body.replaceChildren(...[
      el('div', { class: 'hd-chores__total', children: [
        el('span', { class: 'hd-chores__points', text: String(person.points) }),
        el('span', { text: person.points === 1 ? 'point' : 'points' }),
        allDone ? el('span', { class: 'hd-chores__cheer', text: 'Everything done today' }) : null,
      ].filter(Boolean) }),
      chores ? label('Today') : null,
      chores,
      ...person.routines.map(routineBlock),
      !chores && !person.routines.length ? el('p', { class: 'hd-chores__empty', text: 'Nothing to do today' }) : null,
      ...unlocks,
      grabs ? label(t('chores.grabs.title')) : null,
      grabs,
      ...petsBlock(person),
      rewards ? label('Spend points') : null,
      rewards,
    ].filter(Boolean));
  }

  return {
    title: 'Chores',
    icon: 'checkboxMarked',
    wide: true,
    sections: [root],
    start: () => {
      void load();
      timer = setInterval(() => { if (!asking) void load(); }, REFRESH_MS);
    },
    paint: () => {},
    destroy: () => {
      gone = true;
      clearInterval(timer);
    },
  };
}
