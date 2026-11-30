/**
 * Identify (ADMIN-UX-PLAN §9.4): the admin asks "which screen is this?" and
 * this one answers with a full-screen card, its name and its room, for a few
 * seconds. Over everything (the saver, a sheet), then gone; a second request
 * while one is up restarts its clock rather than stacking a second card.
 */

let card = null;
let timer = null;

export function showIdentify(directive, { root = document.body, wake } = {}) {
  wake?.();
  if (!card) {
    card = document.createElement('div');
    card.className = 'hd-identify';
    card.setAttribute('role', 'status');
    card.setAttribute('aria-live', 'assertive');
    root.appendChild(card);
  }
  card.replaceChildren();
  const name = document.createElement('strong');
  name.className = 'hd-identify__name';
  name.dir = 'auto'; // a name someone gave the screen
  name.textContent = String(directive.name ?? '');
  card.appendChild(name);
  if (directive.room) {
    const room = document.createElement('span');
    room.className = 'hd-identify__room';
    room.dir = 'auto';
    room.textContent = String(directive.room);
    card.appendChild(room);
  }
  clearTimeout(timer);
  const seconds = Math.min(Math.max(Number(directive.seconds) || 5, 1), 30);
  timer = setTimeout(() => { card?.remove(); card = null; }, seconds * 1000);
  return card;
}
