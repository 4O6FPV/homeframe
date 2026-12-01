/* The Gallery page's filters (tools/gallery/gallery_index.py makes the markup).
 * Without this script every card shows and the filters stay hidden. */
(function () {
  function start() {
    const form = document.querySelector('[data-gallery-filters]');
    const list = document.querySelector('[data-gallery]');
    if (!form || !list || form.dataset.ready) return;
    form.dataset.ready = '1';
    const cards = Array.from(list.querySelectorAll('.hf-card'));
    const count = document.querySelector('[data-gallery-count]');
    const empty = document.querySelector('[data-gallery-empty]');
    const words = (value) => (value || '').split(' ').filter(Boolean);
    function apply() {
      const kind = (form.querySelector('input[name="hf-kind"]:checked') || {}).value || '';
      const device = form.elements['hf-device'].value;
      const needs = form.elements['hf-needs'].value;
      let shown = 0;
      for (const card of cards) {
        const requires = words(card.dataset.requires);
        const match = (!kind || card.dataset.kind === kind)
          && (!device || words(card.dataset.devices).includes(device))
          && (!needs || (needs === '-' ? requires.length === 0 : requires.includes(needs)));
        card.hidden = !match;
        if (match) shown += 1;
      }
      if (count) count.textContent = shown === cards.length
        ? `${cards.length} ${cards.length === 1 ? 'entry' : 'entries'}`
        : `${shown} of ${cards.length} ${cards.length === 1 ? 'entry' : 'entries'}`;
      if (empty) empty.hidden = shown > 0;
    }
    form.addEventListener('change', apply);
    form.addEventListener('submit', (event) => event.preventDefault());
    form.hidden = false;
    apply();
  }
  if (window.document$ && typeof window.document$.subscribe === 'function') window.document$.subscribe(start);
  else if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
