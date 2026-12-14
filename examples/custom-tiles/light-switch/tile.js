// Light switch: a large on/off switch for one light or plug. Reads one
// entity and asks for one action on it. An example for docs/CUSTOM-TILES.md.
//
// A tile runs in a worker: there is no page here. It describes its card as a
// tree of plain nodes, Homeframe draws it, and a press comes back by the
// control's id.
var note = '';

// The tile's own words, by the board's language (context.locale): a tag such as
// `ar` or `en-GB`, looked up whole, then by its language, then English.
var WORDS = {
  en: { on: 'On', off: 'Off', fallback: 'Switch', refused: 'Not allowed here', failed: 'Did not work' },
  ar: { on: 'تشغيل', off: 'إيقاف', fallback: 'مفتاح', refused: 'غير مسموح هنا', failed: 'لم ينجح' }
};
var words = WORDS.en;

function setLocale(context) {
  var tag = context && typeof context.locale === 'string' ? context.locale : 'en';
  words = WORDS[tag] || WORDS[tag.split('-')[0]] || WORDS.en;
}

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
    label: entity ? entity.name.slice(0, 60) : words.fallback,
    children: [
      {
        type: 'row',
        gap: 'm',
        children: [
          { type: 'icon', name: 'bulb', size: 'l', tone: on ? 'accent' : 'muted' },
          { type: 'text', text: !known ? '–' : on ? words.on : words.off, size: 'xl', weight: 'bold', tone: on ? 'accent' : 'text' }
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
      note = error.code === 'not_allowed' || error.code === 'not_permitted' ? words.refused : words.failed;
      draw();
    }
  );
});

homeframe.ready(function (context) { setLocale(context); draw(); });
homeframe.onContext(function (context) { setLocale(context); draw(); });
homeframe.onChange(draw);
