/**
 * Music mode — which rooms a request means. Its own module, apart from the
 * screen (./view.js): the music face and the window's media sheet ask it on
 * the board, and the screen is loaded on demand (./screen.js).
 */

/** Which of the session's rooms a list of names or ids means. */
export function matchRooms(rooms, wanted = []) {
  const keys = wanted.map((value) => String(value ?? '').trim().toLowerCase()).filter(Boolean);
  if (!keys.length) return [];
  return rooms
    .filter((room) => room.available)
    .filter((room) => {
      const id = room.id.toLowerCase();
      const name = room.name.toLowerCase();
      return keys.some((key) => key === id || key === name || key.startsWith(`${name} `) || key.endsWith(` ${name}`));
    })
    .map((room) => room.id);
}
