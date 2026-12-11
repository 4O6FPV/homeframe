/**
 * The demo speakers' own queues (#241): what is up next on each, made up from
 * the sample songs (all invented). The songs after the one playing, with a
 * speaker not on a sample song starting at the top. "Add to queue" and "Play
 * next" edit the list and send the `up_next` frame the real server sends, so
 * an open Now Playing list follows the change.
 *
 * @param {object} o
 * @param {Array<[string, string, string]>} o.tracks [title, artist, album]
 * @param {(entity: string) => object | undefined} o.stateOf the speaker's state
 * @param {(message: object) => void} o.push to every open screen
 */
export function createQueues({ tracks, stateOf, push }) {
  const kept = new Map();
  let edits = 0;
  const queueId = (entity) => `demo-${entity.split('.')[1]}`;

  const of = (entity) => {
    const title = stateOf(entity)?.attributes?.media_title;
    const have = kept.get(entity);
    if (have && have.title === title) return have;
    const at = tracks.findIndex(([name]) => name === title);
    const items = Array.from({ length: 5 }, (_, i) => tracks[(at + 1 + i) % tracks.length])
      .map(([name, artist], i) => ({ id: `${entity}-${at + 1 + i}`, title: name, artist }));
    const made = { title, items };
    kept.set(entity, made);
    return made;
  };

  return {
    /** The server's `/api/music/up-next` answer. */
    read(entity, limit = 3) {
      const st = stateOf(entity);
      if (!st || st.state === 'off' || st.state === 'unavailable') return { available: false, current: null, items: [] };
      return {
        available: true,
        queue_id: queueId(entity),
        current: { title: st.attributes?.media_title ?? '' },
        items: of(entity).items.slice(0, Math.max(1, Math.min(10, limit))).map((item) => ({ ...item })),
      };
    },
    /** A song added to the end (`add`) or put next (`next`), by a sample song picked from the uri. */
    edit(entity, enqueue, uri) {
      const made = of(entity);
      const pick = Math.abs([...String(uri)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) | 0, 7)) % tracks.length;
      edits += 1;
      const entry = { id: `${entity}-added-${edits}`, title: tracks[pick][0], artist: tracks[pick][1] };
      if (enqueue === 'next') made.items.unshift(entry);
      else made.items.push(entry);
      push({ type: 'up_next', queue_id: queueId(entity) });
    },
  };
}
