// Big number: one reading, as large as the tile allows. Reads one entity,
// does nothing to it. An example for docs/CUSTOM-TILES.md.
//
// A tile runs in a worker: there is no page here. It describes its card as a
// tree of plain nodes and Homeframe draws it.
function draw() {
  var entity = homeframe.entity('value');
  var known = entity && entity.state !== null && entity.state !== 'unavailable' && entity.state !== 'unknown';
  var value = known ? Number(entity.state) : NaN;
  var shown = !known ? '–' : isNaN(value) ? entity.state : String(Math.round(value * 10) / 10);
  homeframe.render({
    type: 'column',
    justify: 'center',
    gap: 's',
    children: [
      {
        type: 'row',
        align: 'baseline',
        gap: 's',
        children: [
          { type: 'text', text: shown.slice(0, 16), size: 'hero', weight: 'bold' },
          { type: 'text', text: known ? entity.unit.slice(0, 12) : '', size: 'l', tone: 'muted' }
        ]
      },
      { type: 'text', text: entity ? entity.name.slice(0, 60) : '', size: 's', tone: 'muted' }
    ]
  });
}

homeframe.ready(draw);
homeframe.onChange(draw);
