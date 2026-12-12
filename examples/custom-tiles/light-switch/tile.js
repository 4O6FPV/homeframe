// Light switch: a large on/off switch for one light or plug. Reads one
// entity and asks for one action on it. An example for docs/CUSTOM-TILES.md.
//
// A tile runs in a worker: there is no page here. It describes its card as a
// tree of plain nodes, Homeframe draws it, and a press comes back by the
// control's id.
var note = '';

function draw() {
  var entity = homeframe.entity('lamp');
  var on = Boolean(entity) && entity.state === 'on';
  var known = Boolean(entity) && (entity.state === 'on' || entity.state === 'off');
  var brightness = entity && entity.attributes ? entity.attributes.brightness : null;
  var detail = note || (on && typeof brightness === 'number' ? Math.round(brightness / 2.55) + '%' : (entity ? entity.name : ''));
  homeframe.render({
    type: 'button',
    id: 'switch',
    grow: true,
    pressed: on,
    disabled: !known,
    label: entity ? entity.name.slice(0, 60) : 'Switch',
    children: [
      {
        type: 'row',
        gap: 'm',
        children: [
          { type: 'icon', name: 'bulb', size: 'l', tone: on ? 'accent' : 'muted' },
          { type: 'text', text: !known ? '–' : on ? 'On' : 'Off', size: 'xl', weight: 'bold', tone: on ? 'accent' : 'text' }
        ]
      },
      { type: 'text', text: detail.slice(0, 60), size: 's', tone: 'muted' }
    ]
  });
}

homeframe.on('switch', function () {
  var entity = homeframe.entity('lamp');
  // A light, a switch or an on/off helper: the board says which the admin chose.
  var kind = entity ? entity.domain : 'light';
  // Resolved when the house took it, rejected with a `code` when it was
  // refused (`not_allowed`, `not_permitted`, ...).
  homeframe.call('lamp', kind + '.toggle').then(
    function () { note = ''; },
    function (error) {
      note = error.code === 'not_allowed' || error.code === 'not_permitted' ? 'Not allowed here' : 'Did not work';
      draw();
    }
  );
});

homeframe.ready(draw);
homeframe.onChange(draw);
