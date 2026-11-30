/* Comps kit: the shell (rail, top bar, bottom bar), icons, and the device
 * frames with their boards. One copy, used by every comp page, the way the
 * build will have one ObjectPage / DevicePreview. Demo data only. */
(function () {
  'use strict';
  var I = window.HF_ICONS || {};
  function ic(n, cls) {
    return '<svg class="i ' + (cls || '') + '" viewBox="0 0 24 24" aria-hidden="true">' + (I[n] || '') + '</svg>';
  }
  window.hfIcon = ic;

  /* ---- shell ------------------------------------------------------------ */
  var NAV = [
    ['home', 'Home', 'house', 'index'],
    ['screens', 'Screens', 'monitor', '02-screens'],
    ['rooms', 'Rooms', 'door-open', '#'],
    ['people', 'People', 'users', '#'],
    ['design', 'Design', 'palette', '07-themes'],
    ['household', 'Household', 'sofa', '#'],
    ['automations', 'Automations', 'zap', '#'],
    ['settings', 'Settings', 'settings', '#']
  ];
  var ATTENTION = { screens: 2 };
  var MARK = '<svg class="mark__glyph" viewBox="0 0 30 24" aria-hidden="true">' +
    '<rect x="1.5" y="1.5" width="27" height="17" rx="3" fill="none" stroke="currentColor" stroke-width="2.2"/>' +
    '<rect x="5.5" y="5.5" width="8" height="9" rx="1.5" fill="var(--color-accent)"/>' +
    '<rect x="15.5" y="5.5" width="9" height="4" rx="1.5" fill="currentColor" opacity=".35"/>' +
    '<rect x="15.5" y="10.5" width="9" height="4" rx="1.5" fill="currentColor" opacity=".35"/>' +
    '<path d="M11 22.5h8" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>';
  function href(p) { return p === '#' ? '#' : p + '.html'; }

  function shell() {
    var app = document.querySelector('.app');
    if (!app) return;
    var cur = document.body.dataset.nav;
    var items = NAV.map(function (n) {
      var c = ATTENTION[n[0]] ? '<span class="count" aria-label="' + ATTENTION[n[0]] + ' need attention">' + ATTENTION[n[0]] + '</span>' : '';
      return '<li><a href="' + href(n[3]) + '"' + (n[0] === cur ? ' aria-current="page"' : '') + ' title="' + n[1] + '">' + ic(n[2]) + '<span>' + n[1] + '</span>' + c + '</a></li>';
    }).join('');
    var rail = document.createElement('nav');
    rail.className = 'rail';
    rail.setAttribute('aria-label', 'Main');
    rail.innerHTML =
      '<a class="mark" href="index.html">' + MARK + '<span><span class="mark__name">Homeframe</span><span class="mark__house">Maple House</span></span></a>' +
      '<button class="search" type="button" aria-label="Search everything">' + ic('search', 'i--sm') + '<span>Search</span><kbd>⌘K</kbd></button>' +
      '<ul class="nav">' + items + '</ul>' +
      '<div class="rail__foot"><span class="status status--ok rail__ha"><span>Home Assistant connected</span></span>' +
      '<div class="me"><span class="avatar">A</span><span>Alex</span></div></div>';
    app.insertBefore(rail, app.firstChild);

    var top = document.createElement('header');
    top.className = 'topbar';
    top.innerHTML = '<a class="mark" href="index.html">' + MARK + '<span class="mark__name">Homeframe</span></a>' +
      '<div class="topbar__end"><button class="btn btn--quiet btn--icon" type="button" aria-label="Search everything">' + ic('search') + '</button>' +
      '<button class="btn btn--quiet btn--icon" type="button" aria-label="Your account"><span class="avatar">A</span></button></div>';
    app.insertBefore(top, app.firstChild);

    var bar = document.createElement('nav');
    bar.className = 'bottombar';
    bar.setAttribute('aria-label', 'Main');
    var five = NAV.slice(0, 4).concat([['more', 'More', 'ellipsis', '#']]);
    var inMore = ['design', 'household', 'automations', 'settings'].indexOf(cur) >= 0;
    bar.innerHTML = five.map(function (n) {
      var on = n[0] === cur || (n[0] === 'more' && inMore);
      var c = ATTENTION[n[0]] ? '<span class="count">' + ATTENTION[n[0]] + '</span>' : '';
      return '<a href="' + href(n[3]) + '"' + (on ? ' aria-current="page"' : '') + '>' + ic(n[2], 'i--lg') + n[1] + c + '</a>';
    }).join('');
    app.appendChild(bar);
  }

  /* ---- boards -------------------------------------------------------------- */
  var TIME = { day: ['7:42', 'AM'], evening: ['6:40', 'PM'], night: ['11:14', 'PM'], resting: ['2:05', 'PM'] };
  var DATE = 'Sunday 29 November, 48° and sunny';
  function hue(h) { return h ? ' style="--hue:var(--h-' + h + ')"' : ''; }
  function tile(t) {
    var st = 'style="--s:' + (t.s || 2) + ';--r:' + (t.r || 1) + (t.h ? ';--hue:var(--h-' + t.h + ')' : '') + '"';
    var cls = 'bd-t' + (t.cam ? ' bd-cam' : '') + (t.pick ? ' is-picked' : '') +
      (WV && (t.needs || (t.locks && t.locks.some(function (l) { return l[2]; }))) ? ' w-needs' : '');
    var h = '<div class="' + cls + '" ' + st + '>';
    if (t.cam) return h + '<div class="bd-live"><span>Person</span><span>Live</span></div><div class="bd-name">' + t.name + '</div></div>';
    if (t.i) h += '<div class="bd-ic">' + ic(t.i) + '</div>';
    if (t.big) h += '<div class="bd-big">' + t.big + '</div>';
    h += '<div><div class="bd-name">' + t.name + '</div>' + (t.val ? '<div class="bd-val">' + t.val + '</div>' : '') + '</div>';
    (t.rows || []).forEach(function (r) { h += '<div class="bd-mrow"' + hue(r[2]) + '><i></i>' + r[0] + '<em>' + (r[1] || '') + '</em></div>'; });
    if (t.days && WV && WV.spark) h += spark([52, 49, 46, 50, 47]) + '<div class="w-sparkdays">' + ['Today 52°', 'Mon 49°', 'Tue 46°', 'Wed 50°', 'Thu 47°'].map(function (d) { return '<span>' + d + '</span>'; }).join('') + '</div>';
    else if (t.days) h += '<div class="bd-days">' + ['Today 52°', 'Mon 49°', 'Tue 46°', 'Wed 50°', 'Thu 47°'].map(function (d) { var p = d.split(' '); return '<span>' + p[0] + '<b>' + p[1] + '</b></span>'; }).join('') + '</div>';
    if (t.bar && WV && WV.viz !== 'bars') h += viz(WV.viz, parseInt(t.bar, 10));
    else if (t.bar) h += '<div class="bd-bar" style="--v:' + t.bar + '"><i></i></div>';
    if (t.btns) h += '<div class="bd-btns">' + t.btns.map(function (b, i) { return '<span class="bd-btn' + (i ? '' : ' bd-btn--a') + '">' + b + '</span>'; }).join('') + '</div>';
    if (t.people) h += t.people.map(function (p) { return '<div class="bd-person"' + hue(p[2]) + '><span class="bd-face">' + p[0][0] + '</span><span><b>' + p[0] + '</b><span>' + p[1] + '</span></span></div>'; }).join('');
    if (t.locks) h += '<div class="bd-lock">' + t.locks.map(function (l) { return '<span' + (l[2] ? ' class="open"' : '') + '>' + l[0] + '<em>' + l[1] + '</em></span>'; }).join('') + '</div>';
    return h + '</div>';
  }
  var T = {
    lights: function (room, val) { return { i: 'lightbulb', h: 'light', name: room + ' lights', val: val || '2 of 4 on, 58%', rows: [['Ceiling', '70%', 'light'], ['Island', '45%', 'light']] }; },
    cam: { cam: true, name: 'Front door' },
    weather: { i: 'cloud-sun', h: 'cli', name: 'Outside', big: '48°', val: 'Sunny, feels 45°', days: true },
    cal: { i: 'calendar', h: 'med', name: 'Calendar', val: '3 today', rows: [['School run', '8:15', 'pres'], ['Dentist, Sam', '14:30', 'med']] },
    timer: { i: 'timer', h: 'cli', name: 'Timer', val: 'Porridge, running', big: '4:12', bar: '62%' },
    people: { i: 'user', h: 'pres', name: 'People', val: 'Alex is home, Sam is at work', people: [['Alex', 'Home for 2 h', 'pres'], ['Sam', 'Work, 4 h', 'med']] },
    list: { i: 'list-checks', h: 'pres', name: 'Shopping list', val: '3 to get', rows: [['Coffee beans'], ['Oat milk'], ['Lemons']] },
    locks: { name: 'Doors', locks: [['Front door', 'Locked'], ['Back door', 'Locked'], ['Front gate', 'Open', 1]] },
    music: function (room, playing) { return { i: 'music', h: 'med', name: room + ' speaker', val: playing === false ? 'Paused' : 'Playing, Morning mix', bar: '34%' }; },
    alarm: { i: 'alarm-clock', h: 'light', name: 'Alarm', big: '6:45', val: 'Weekdays, gentle wake' },
    blinds: { i: 'blinds', h: 'cover', name: 'Blinds', val: 'Closed', bar: '4%' }
  };
  var BOARDS = {
    kitchen: { room: 'Kitchen', scenes: [['Morning', 'sun'], ['Cooking', 'lightbulb'], ['Dinner', 'sunset'], ['Night light', 'moon']], tabs: ['Home', 'Media', 'House', 'Cameras', 'Recipes'],
      tiles: function () { return [T.lights('Kitchen'), T.cam, T.weather, T.cal, T.timer, T.people, T.list, T.locks, T.music('Kitchen')]; } },
    bedroom: { room: 'Bedroom', scenes: [['Wake up', 'sun'], ['Read', 'lightbulb'], ['Sleep', 'moon']], tabs: null,
      tiles: function () { return [T.lights('Bedroom', 'Off'), T.alarm, T.blinds, T.music('Bedroom', false), T.weather, T.cal]; } },
    hall: { room: 'Hallway', scenes: [['Leaving', 'door-open'], ['Home', 'house']], tabs: null,
      tiles: function () { return [T.people, T.locks, T.weather, T.cam, T.cal, T.lights('Hall', '1 on, 40%')]; } },
    office: { room: 'Office', scenes: [['Focus', 'lightbulb'], ['Call', 'message-square']], tabs: ['Home', 'House', 'Cameras'],
      tiles: function () { return [T.lights('Office', '1 on, 80%'), T.cal, T.weather, T.music('Office', false), T.people, T.locks]; } }
  };
  function strip(stage, pills) {
    var t = TIME[stage] || TIME.day;
    return '<div class="bd-strip"><span class="bd-time">' + t[0] + '<small>' + t[1] + '</small></span><span class="bd-date">' + DATE + '</span>' +
      '<span class="bd-pills">' + (pills !== false ? '<span class="bd-pill bd-pill--al">' + ic('door-open') + 'Front gate open</span><span class="bd-pill">' + ic('lightbulb') + '3 lights on</span>' : '') + '</span></div>';
  }
  function rest(stage) {
    var t = TIME[stage];
    return '<div class="bd-rest"><div class="bd-clock">' + t[0] + '</div><div class="bd-sub">' + DATE + '</div>' +
      (stage === 'night' ? '' : '<div class="bd-next"><span>School run at 8:15</span><span>Bins go out tonight</span></div>') + '</div>';
  }
  function wallBoard(id, stage) {
    var b = BOARDS[id] || BOARDS.kitchen;
    if (stage === 'resting') return rest('resting');
    if (stage === 'night') {
      return strip('night', false) + '<div class="bd-grid" style="--cols:6">' +
        [T.lights(b.room, 'All off'), T.locks, { i: 'moon', name: 'Night', val: 'Quiet until 6:30' }].map(tile).join('') + '</div>';
    }
    var tiles = b.tiles();
    if (pickIndex != null && tiles[pickIndex]) tiles[pickIndex].pick = true;
    var rows = Math.ceil(tiles.length / 3);
    return strip(stage) +
      '<div class="bd-row">' + b.scenes.map(function (s, i) { return '<span class="bd-scene">' + ic(s[1]) + s[0] + '</span>'; }).join('') + '</div>' +
      (b.tabs ? '<div class="bd-row">' + b.tabs.map(function (s, i) { return '<span class="bd-tab' + (i ? '' : ' bd-tab--on') + '">' + s + '</span>'; }).join('') + '</div>' : '') +
      '<div class="bd-grid" style="--cols:6;grid-template-rows:repeat(' + rows + ',1fr)">' + tiles.map(tile).join('') + '</div>';
  }
  var pickIndex = null;
  function tvBoard(stage) {
    if (stage === 'resting' || stage === 'night') return rest(stage);
    return '<div class="bd-tvtop"><span class="bd-tvclock">' + TIME[stage][0] + '</span><span class="bd-tvdate">' + DATE + '</span></div>' +
      '<div class="bd-grid" style="--cols:3">' + [
        { i: 'cloud-sun', h: 'cli', name: 'Outside', big: '48°', val: 'Sunny, high 52°', s: 1 },
        { i: 'calendar', h: 'med', name: 'Today', s: 1, rows: [['School run', '8:15', 'pres'], ['Dentist, Sam', '14:30', 'med']] },
        { i: 'music', h: 'med', name: 'Living room', val: 'Playing, Morning mix', bar: '34%', s: 1 },
        { i: 'user', h: 'pres', name: 'Alex is home', val: 'Sam is at work', s: 1 },
        { s: 2, name: 'Doors', locks: [['Front door', 'Locked'], ['Back door', 'Locked'], ['Front gate', 'Open', 1]] }
      ].map(tile).join('') + '</div>';
  }
  function phoneBoard(stage) {
    if (stage === 'resting' || stage === 'night') return rest(stage);
    return '<div class="bd-hi">Morning, Sam<span>' + DATE + '</span></div><div class="bd-grid">' + [
      { i: 'lightbulb', h: 'light', name: 'Lights', val: '3 on' },
      { i: 'door-open', h: 'cam', name: 'Front gate', val: 'Open' },
      { i: 'user', h: 'pres', name: 'Alex', val: 'Home for 2 h' },
      { i: 'cloud-sun', h: 'cli', name: 'Outside', big: '48°' },
      { i: 'calendar', h: 'med', name: 'Dentist', val: '14:30 today' },
      { i: 'music', h: 'med', name: 'Kitchen', val: 'Morning mix' }
    ].map(tile).join('') + '</div>';
  }
  function einkBoard() {
    return '<div class="bd-einktop"><b>Sunday 29</b><span>November, 48° and sunny</span></div><div class="bd-grid" style="--cols:3">' + [
      { i: 'calendar', name: 'Today', s: 2, rows: [['School run', '8:15'], ['Dentist, Sam', '14:30'], ['Bins go out', 'tonight']] },
      { i: 'cloud-sun', name: 'Outside', big: '48°', s: 1 },
      { i: 'user', name: 'Alex home', val: 'Sam at work', s: 1 },
      { i: 'door-open', name: 'Front gate', val: 'Open', s: 1 },
      { i: 'list-checks', name: 'Chores', val: '2 left today', s: 1 }
    ].map(tile).join('') + '</div>';
  }
  /* ---- worlds (§16.4) --------------------------------------------------------
   * A figure with data-world="<id>" wears one of the launch themes from
   * worlds.js: its tokens (device.css, data-theme="w-<id>") and one choice on
   * each closed axis. The axes below are the only structural switches; each is
   * written once here or in device.css and composed by data. data-tier="low"
   * shows what a Pi 3B gets, which the theme never has to say. Figures without
   * data-world render exactly as before. */
  var WV = null;
  var AXES = { chrome: 'chrome', surface: 'surface', icons: 'icons', iconw: 'iconw', chip: 'chip', face: 'face', viz: 'viz',
    status: 'status', motion: 'motion', night: 'night', rest: 'rest', layout: 'layout' };
  function variantsFor(w, tier) {
    var v = {};
    Object.keys(w.v).forEach(function (k) { v[k] = w.v[k]; });
    v.chip = v.chip ? '1' : '0';
    v.photoRest = v.surface === 'photo';
    if (tier === 'low') {
      if (v.chrome === 'glass') v.chrome = 'flat';
      if (v.surface === 'texture' || v.surface === 'photo') v.surface = 'solid';
      v.motion = 'minimal';
    }
    return v;
  }
  function clone(t, s, r, extra) {
    var o = {}; Object.keys(t).forEach(function (k) { o[k] = t[k]; });
    if (s) o.s = s; if (r) o.r = r;
    Object.keys(extra || {}).forEach(function (k) { o[k] = extra[k]; });
    return o;
  }
  function pt(r, deg) { var a = deg * Math.PI / 180; return [(100 + r * Math.sin(a)).toFixed(1), (100 - r * Math.cos(a)).toFixed(1)]; }
  function ln(r1, r2, deg, cls, w) { var a = pt(r1, deg), b = pt(r2, deg); return '<line class="' + cls + '" x1="' + a[0] + '" y1="' + a[1] + '" x2="' + b[0] + '" y2="' + b[1] + '" stroke-width="' + w + '"/>'; }
  /* clock faces drawn as dials: analog (four numerals, hour ticks) and
     instrument (minute track, one accent needle) */
  function dialSVG(stage, face) {
    var t = (TIME[stage] || TIME.day)[0].split(':'), h = +t[0], m = +t[1];
    var inst = face === 'instrument';
    var s = '<svg class="bd-dialsvg" viewBox="0 0 200 200" aria-hidden="true"><circle class="df" cx="100" cy="100" r="96"/>';
    for (var i = 0; i < 60; i++) {
      var major = i % 5 === 0;
      if (!inst && !major) continue;
      s += ln(major ? (inst ? 76 : 82) : 85, 90, i * 6, 'dt', major ? (inst ? 3 : 5) : 1.4);
    }
    if (!inst) [[12, 0], [3, 90], [6, 180], [9, 270]].forEach(function (n) { var p = pt(64, n[1]); s += '<text x="' + p[0] + '" y="' + p[1] + '">' + n[0] + '</text>'; });
    s += ln(-10, inst ? 50 : 46, ((h % 12) + m / 60) * 30, 'dh', inst ? 6 : 10);
    s += ln(-12, inst ? 72 : 68, m * 6, 'dm', inst ? 3.5 : 6);
    if (inst) s += ln(-18, 84, 124, 'ds', 2);
    return s + '<circle class="dc" cx="100" cy="100" r="' + (inst ? 5 : 8) + '"/></svg>';
  }
  function viz(kind, v) {
    if (kind === 'numeric') return '<div class="w-num">' + v + '<small>%</small></div>';
    if (kind === 'rings') {
      var c = 2 * Math.PI * 40;
      return '<svg class="w-ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="rt" cx="50" cy="50" r="40"/><circle class="rv" cx="50" cy="50" r="40" stroke-dasharray="' +
        (c * v / 100).toFixed(1) + ' ' + c.toFixed(1) + '" transform="rotate(-90 50 50)"/><text x="50" y="51">' + v + '</text></svg>';
    }
    if (kind === 'dials') {
      // a 180° scale: ten divisions, a needle at the value
      var s = '<svg class="w-dial" viewBox="0 0 120 76" aria-hidden="true"><g transform="translate(-40 -36) scale(1)">';
      for (var i = 0; i <= 20; i++) {
        var d = -90 + i * 9, maj = i % 2 === 0, a = d * Math.PI / 180;
        var r1 = maj ? 42 : 46, r2 = 52;
        s += '<line class="gt" x1="' + (100 + r1 * Math.sin(a)).toFixed(1) + '" y1="' + (100 - r1 * Math.cos(a)).toFixed(1) + '" x2="' + (100 + r2 * Math.sin(a)).toFixed(1) + '" y2="' + (100 - r2 * Math.cos(a)).toFixed(1) + '" stroke-width="' + (maj ? 2 : 1) + '"/>';
      }
      var nd = (-90 + 180 * v / 100) * Math.PI / 180;
      s += '<line class="gn" x1="100" y1="100" x2="' + (100 + 50 * Math.sin(nd)).toFixed(1) + '" y2="' + (100 - 50 * Math.cos(nd)).toFixed(1) + '"/><circle class="gc" cx="100" cy="100" r="4.5"/>';
      return s + '</g><text x="1" y="73">0</text><text class="e" x="119" y="73">100</text></svg>';
    }
    return '';
  }
  function spark(vals) {
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    var pts = vals.map(function (v, i) { return (10 + i * 20) + ',' + (26 - (v - lo) / (hi - lo || 1) * 20).toFixed(1); }).join(' ');
    return '<svg class="w-spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polyline points="' + pts + '" vector-effect="non-scaling-stroke"/></svg>';
  }
  /* surfaces with a picture in them. The photo is a drawn stand-in for a
     house photo or cover art, labelled so on the comp page. */
  function photoSVG() {
    return '<svg viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><defs>' +
      '<linearGradient id="wps" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1b2540"/><stop offset=".5" stop-color="#6e4d5a"/><stop offset=".7" stop-color="#d99a66"/></linearGradient>' +
      '<radialGradient id="wpg" cx=".7" cy=".64" r=".32"><stop offset="0" stop-color="#ffd8a0" stop-opacity=".85"/><stop offset="1" stop-color="#ffd8a0" stop-opacity="0"/></radialGradient></defs>' +
      '<rect width="1600" height="1000" fill="url(#wps)"/><rect width="1600" height="1000" fill="url(#wpg)"/>' +
      '<path d="M0 690 L170 600 L320 650 L520 540 L700 630 L880 580 L1060 650 L1250 548 L1420 610 L1600 570 V1000 H0Z" fill="#2c2433"/>' +
      '<path d="M0 780 L240 716 L460 770 L700 704 L980 770 L1240 716 L1600 756 V1000 H0Z" fill="#1a1620"/><rect y="850" width="1600" height="150" fill="#100e14"/></svg>';
  }
  function artSVG(kind, stage) {
    if (kind === 'bloom') return '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><defs><filter id="wbf" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="9"/></filter></defs>' +
      '<ellipse cx="84" cy="10" rx="36" ry="32" style="fill:var(--art1)" filter="url(#wbf)"/><ellipse cx="8" cy="98" rx="42" ry="28" style="fill:var(--art2)" filter="url(#wbf)"/></svg>';
    var night = stage === 'night';
    return '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">' +
      '<path d="M0 74 C14 66 24 70 36 64 S60 58 72 66 S92 62 100 60 V100 H0Z" style="fill:var(--art1)"/>' +
      '<path d="M0 84 C12 78 26 82 40 76 S64 74 78 80 S94 76 100 74 V100 H0Z" style="fill:var(--art2)"/>' +
      '<path d="M0 92 C18 88 30 92 48 88 S74 86 86 90 S96 89 100 88 V100 H0Z" style="fill:var(--art3)"/>' +
      (night ? '<circle cx="86" cy="18" r="2.6" style="fill:var(--i);opacity:.35"/>' : '') + '</svg>';
  }
  function wSurface(stage, w, faceKind) {
    var s = WV.surface;
    if (faceKind === 'photo' || faceKind === 'ambient') return '';
    if (s === 'photo') return '<div class="bd-surf">' + photoSVG() + '<span class="w-photo__tag">Stand-in photo</span></div>';
    if (s === 'ambient') return '<div class="bd-surf">' + artSVG(w.v.art, stage) + '</div>';
    if (s === 'gradient' || s === 'texture') return '<div class="bd-surf"></div>';
    return '';
  }
  function wPills(on) {
    return on ? '<span class="bd-pill bd-pill--al">' + ic('door-open') + 'Front gate open</span><span class="bd-pill">' + ic('lightbulb') + '3 lights on</span>' : '';
  }
  function band(w, el) { return w.stages.day.band ? ' w-band' : ''; }
  function wHeader(stage, pills, w) {
    var t = TIME[stage] || TIME.day, f = WV.face;
    var p = '<span class="bd-pills">' + wPills(pills) + '</span>';
    if (f === 'editorial') return '<header class="w-ed"><span class="bd-time">' + t[0] + '</span><div class="w-ed__deck"><b>Sunday 29 November</b><span>48° and sunny. School run at 8:15, and the bins go out tonight.</span></div>' + p + '</header>';
    if (f === 'analog' || f === 'instrument') return '<div class="bd-strip w-dialstrip' + band(w) + '">' + dialSVG(stage, f) + '<span class="bd-time">' + t[0] + '<small>' + t[1] + '</small></span><span class="bd-date">' + (f === 'analog' ? 'School run in 33 minutes' : DATE) + '</span>' + p + '</div>';
    if (f === 'minimal') return '<div class="bd-strip w-min"><span class="bd-time">' + t[0] + '</span><span class="bd-date">' + DATE + '</span>' + p + '</div>';
    return '<div class="bd-strip' + band(w) + '"><span class="bd-time">' + t[0] + '<small>' + t[1] + '</small></span><span class="bd-date">' + DATE + '</span>' + p + '</div>';
  }
  function wFace(stage, extra) {
    var t = TIME[stage] || TIME.day, f = WV.face, h = '<div class="w-hero__face">';
    if (f === 'analog' || f === 'instrument') h += dialSVG(stage, f);
    else h += '<div class="w-face__time">' + t[0] + '<small>' + t[1] + '</small></div>';
    h += '<div class="w-face__date">' + (f === 'editorial' ? 'Sunday 29 November, 48° and sunny' : 'Sunday 29 November') + '</div>';
    h += '<div class="w-face__line">' + (f === 'analog' ? 'School run in 33 minutes' : 'School run at 8:15. The bins go out tonight.') + '</div>';
    return h + (extra || '') + '</div>';
  }
  function scenesRow(b) {
    return '<div class="bd-row">' + b.scenes.map(function (s, i) { return '<span class="bd-scene' + (i ? '' : ' bd-scene--on') + '">' + ic(s[1]) + s[0] + '</span>'; }).join('') + '</div>';
  }
  function wallWorld(id, stage, w) {
    var b = BOARDS[id] || BOARDS.kitchen;
    if (stage === 'night') return wHeader('night', false, w) + '<div class="bd-grid" style="--cols:6">' +
      [T.lights(b.room, 'All off'), T.locks, { i: 'moon', name: 'Night', val: 'Quiet until 6:30' }].map(tile).join('') + '</div>';
    var tl = b.tiles(), L = WV.layout;
    var tabs = b.tabs ? '<div class="bd-row">' + b.tabs.map(function (s, i) { return '<span class="bd-tab' + (i ? '' : ' bd-tab--on') + '">' + s + '</span>'; }).join('') + '</div>' : '';
    if (L === 'hero') {
      var six = [tl[0], tl[1], tl[2], tl[3], tl[8], tl[7]];
      return '<div class="w-hero">' + wFace(stage, '<div class="bd-row">' + wPills(true) + '</div>' + scenesRow(b)) +
        '<div class="bd-grid" style="--cols:4;grid-template-rows:repeat(3,1fr)">' + six.map(tile).join('') + '</div></div>';
    }
    if (L === 'shelf') {
      var shelf = [{ i: 'lightbulb', h: 'light', name: 'Kitchen lights', val: '2 of 4 on, 58%', s: 1 }, { i: 'door-open', h: 'cam', name: 'Front gate', val: 'Open', s: 1, needs: 1 },
        { i: 'cloud-sun', h: 'cli', name: 'Outside', big: '48°', s: 1 }, { i: 'music', h: 'med', name: 'Kitchen speaker', val: 'Morning mix', bar: '34%', s: 1 }, clone(T.cam, 1)];
      return '<div class="bd-row" style="justify-content:flex-end">' + wPills(true) + '</div><div class="w-shelf__top"><div class="w-shelf__time">' + (TIME[stage] || TIME.day)[0] + '</div>' +
        '<div class="w-shelf__now">Morning mix<span>Playing on the kitchen speaker</span></div></div>' + scenesRow(b) +
        '<div class="w-shelf" style="display:contents"><div class="bd-grid" style="--cols:5;flex:none;height:190px;grid-template-rows:1fr">' + shelf.map(tile).join('') + '</div></div>';
    }
    if (L === 'dense') {
      var more = tl.concat([T.blinds, { i: 'thermometer', h: 'cli', name: 'Heating', big: '20.5°', val: 'Heating to 21°' }, T.lights('Dining', 'Off')]);
      return wHeader(stage, true, w) + scenesRow(b) + tabs + '<div class="bd-grid" style="--cols:8;grid-template-rows:repeat(3,1fr)">' + more.map(tile).join('') + '</div>';
    }
    if (L === 'roomy') {
      var big = [clone(tl[0], 1, 1, { rows: [['Ceiling', '70%', 'light']] }), clone(T.cam, 1), clone(T.weather, 1, 1, { days: false, val: 'Sunny, high 52°' }), clone(T.locks, 1), clone(tl[8], 1), clone(T.cal, 1, 1, { rows: [['School run', '8:15', 'pres']] })];
      return wHeader(stage, true, w) + scenesRow(b) + '<div class="bd-grid" style="--cols:3;grid-template-rows:repeat(2,1fr)">' + big.map(tile).join('') + '</div>';
    }
    return wHeader(stage, true, w) + scenesRow(b) + tabs + '<div class="bd-grid" style="--cols:6;grid-template-rows:repeat(' + Math.ceil(tl.length / 3) + ',1fr)">' + tl.map(tile).join('') + '</div>';
  }
  function tvTiles() {
    return [
      { i: 'cloud-sun', h: 'cli', name: 'Outside', big: '48°', val: 'Sunny, high 52°', s: 1 },
      { i: 'calendar', h: 'med', name: 'Today', s: 1, rows: [['School run', '8:15', 'pres'], ['Dentist, Sam', '14:30', 'med']] },
      { i: 'music', h: 'med', name: 'Living room', val: 'Playing, Morning mix', bar: '34%', s: 1 },
      { i: 'user', h: 'pres', name: 'Alex is home', val: 'Sam is at work', s: 1 },
      { s: 2, name: 'Doors', locks: [['Front door', 'Locked'], ['Back door', 'Locked'], ['Front gate', 'Open', 1]] }
    ];
  }
  function tvWorld(stage, w) {
    var t = TIME[stage] || TIME.day, L = WV.layout, tl = tvTiles();
    if (L === 'shelf') {
      var shelf = [tl[0], tl[2], tl[3], { i: 'door-open', h: 'cam', name: 'Front gate', val: 'Open', s: 1, needs: 1 }, { i: 'lightbulb', h: 'light', name: 'Living room lights', val: '2 on, 40%', s: 1 }];
      return '<div class="bd-row" style="justify-content:flex-end">' + wPills(true) + '</div><div class="w-shelf__top"><div class="w-shelf__time">' + t[0] + '</div><div class="w-shelf__now">Morning mix<span>Playing in the living room</span></div></div>' +
        '<div class="bd-grid" style="--cols:5;flex:none;height:210px;grid-template-rows:1fr">' + shelf.map(tile).join('') + '</div>';
    }
    if (L === 'hero') return '<div class="w-hero">' + wFace(stage, '<div class="bd-row">' + wPills(true).split('</span>')[0] + '</span></div>') + '<div class="bd-grid" style="--cols:2;grid-template-rows:repeat(2,1fr)">' + [tl[0], tl[1], tl[2], clone(tl[4], 1)].map(tile).join('') + '</div></div>';
    var head = WV.face === 'numeric' && !w.stages.day.band ? '<div class="bd-tvtop"><span class="bd-tvclock">' + t[0] + '</span><span class="bd-tvdate">' + DATE + '</span></div>' : wHeader(stage, true, w);
    return head + '<div class="bd-grid" style="--cols:3">' + tl.map(tile).join('') + '</div>';
  }
  function phoneWorld(stage, w) {
    var t = TIME[stage] || TIME.day, L = WV.layout;
    var six = [
      { i: 'lightbulb', h: 'light', name: 'Lights', val: '3 on' },
      { i: 'door-open', h: 'cam', name: 'Front gate', val: 'Open', needs: 1 },
      { i: 'user', h: 'pres', name: 'Alex', val: 'Home for 2 h' },
      { i: 'cloud-sun', h: 'cli', name: 'Outside', big: '48°' },
      { i: 'calendar', h: 'med', name: 'Dentist', val: '14:30 today' },
      { i: 'music', h: 'med', name: 'Kitchen', val: 'Morning mix', bar: '34%' }
    ];
    var grid = function (list) { return '<div class="bd-grid">' + list.map(function (t) { return tile(clone(t, 1)); }).join('') + '</div>'; };
    if (L === 'hero') return '<div class="w-hero">' + wFace(stage) + '</div>' + grid(six);
    if (L === 'shelf') return '<div class="w-shelf__top"><div class="w-shelf__time">' + t[0] + '</div><div class="w-shelf__now">Morning mix<span>Playing on the kitchen speaker</span></div></div>' + grid(six.slice(0, 4));
    if (L === 'roomy') return '<div class="bd-hi">Morning, Sam<span>' + DATE + '</span></div>' + grid(six.slice(0, 5));
    return '<div class="bd-hi' + band(w) + '">Morning, Sam<span>' + DATE + '</span></div>' + grid(six);
  }
  function restFace(kind, stage, face, w) {
    var t = TIME[stage] || TIME.day, night = stage === 'night', f = WV.face, dial = f === 'analog' || f === 'instrument';
    var facts = '<div class="w-rest__facts">' + (night ? ['Doors locked', 'Alarm 6:45', 'Blinds closed'] : ['School run at 8:15', 'Bins go out tonight']).map(function (x) { return '<span>' + x + '</span>'; }).join('') + '</div>';
    var sub = '<div class="w-rest__sub">' + (night ? 'Sunday 29 November' : DATE) + '</div>';
    var digits = '<div class="w-face__time">' + t[0] + '</div>';
    if (face === 'photo') return '<div class="w-photo">' + photoSVG() + '<span class="w-photo__tag">Stand-in photo</span></div><div class="w-rest w-rest--photo">' + digits + sub + '</div>';
    var pre = face === 'ambient' ? '<div class="bd-surf">' + artSVG(w.v.art || 'horizon', stage) + '</div>' : '';
    if (WV.frame) return pre + '<div class="w-rest w-rest--card"><div class="w-rest__card">' + digits + sub + facts + '</div></div>';
    if (dial) return pre + '<div class="w-rest w-rest--dial">' + dialSVG(stage, f) + '<div>' + digits.replace('w-face__time', 'w-face__time" style="font-size:' + (kind === 'phone' ? 64 : 110) + 'px') + sub + facts + '</div></div>';
    return pre + '<div class="w-rest">' + digits + sub + facts + '</div>';
  }
  function worldInner(kind, boardId, stage, w) {
    if (stage === 'resting' || (stage === 'night' && (kind !== 'wall' || WV.night !== 'dimmed'))) {
      var face = stage === 'resting' ? WV.rest : (WV.night === 'dimmed' ? 'clock' : WV.night);
      if (face === 'photo' && !WV.photoRest) face = 'clock';
      return wSurface(stage, w, face) + restFace(kind, stage, face, w);
    }
    var surf = wSurface(stage, w);
    if (kind === 'tv') return surf + tvWorld(stage, w);
    if (kind === 'phone') return surf + phoneWorld(stage, w);
    return surf + wallWorld(boardId, stage, w);
  }

  var BASE = { wall: [1280, 720], tablet: [1280, 800], tv: [1280, 720], phone: [393, 852], eink: [800, 480] };

  function render(fig) {
    var kind = (fig.className.match(/dev--(\w+)/) || [])[1] || 'wall';
    var stage = fig.dataset.stage || 'day';
    var board = fig.dataset.board || 'kitchen';
    pickIndex = fig.dataset.pick != null ? +fig.dataset.pick : null;
    var inner;
    if (board === 'code') inner = '<div class="bd-sys"><div><h4>Set up this screen</h4><p>Type this code in Homeframe, under Add a screen</p><div class="bd-code">K7P 4QX</div><p>Maple House, homeframe.local</p></div></div>';
    else if (board === 'tv-allow') inner = '<div class="bd-sys" style="position:absolute;inset:0;background:#101418"><div class="bd-dialog"><h4>Allow USB debugging?</h4><p>The computer’s RSA key fingerprint is shown in Homeframe.</p><div class="bd-ck"><i></i>Always allow from this computer</div><div class="bd-act"><span>CANCEL</span><span>ALLOW</span></div></div></div>';
    else if (board === 'blank') inner = '';
    else if (kind === 'tv') inner = tvBoard(stage);
    else if (kind === 'phone') inner = phoneBoard(stage);
    else if (kind === 'eink') inner = einkBoard();
    else inner = wallBoard(board, stage);
    if (fig.dataset.identify) inner += '<div class="bd-identify"><div><b>' + fig.dataset.identify + '</b><span>' + (fig.dataset.room || '') + '</span></div></div>';
    var cls = 'bd' + (kind === 'tv' ? ' bd--tv' : kind === 'phone' ? ' bd--phone' : kind === 'eink' ? ' bd--eink' : '');
    var theme = kind === 'eink' ? 'paper' : (fig.dataset.theme || '');
    var b = BASE[kind];
    if (kind === 'wall' && fig.classList.contains('dev--1610')) b = [1280, 800];
    var wattrs = '';
    var world = (window.HF_WORLDS || {})[fig.dataset.world];
    if (world && kind !== 'eink' && ['code', 'tv-allow', 'blank'].indexOf(board) < 0) {
      WV = variantsFor(world, fig.dataset.tier);
      inner = worldInner(kind, board, stage, world);
      theme = 'w-' + world.id;
      var wv = WV;
      wattrs = ' data-world="' + world.id + '"' + Object.keys(AXES).map(function (k) { return ' data-' + AXES[k] + '="' + wv[k] + '"'; }).join('') +
        (fig.dataset.tier ? ' data-tier="' + fig.dataset.tier + '"' : '') + (world.valtext ? ' data-valtext="' + world.valtext + '"' : '');
      WV = null;
    }
    var glass = fig.querySelector('.dev__glass');
    if (!glass) {
      fig.innerHTML = '<div class="dev__body"><div class="dev__glass"></div></div>' + fig.innerHTML;
      glass = fig.querySelector('.dev__glass');
      if (!fig.getAttribute('aria-label') && fig.dataset.label) { fig.setAttribute('role', 'img'); fig.setAttribute('aria-label', fig.dataset.label); }
    }
    if (fig.dataset.state === 'waiting') { glass.innerHTML = ic('wifi'); fit(fig); return; }
    if (fig.dataset.state === 'offline' || fig.classList.contains('dev--outline')) { glass.innerHTML = ''; fit(fig); return; }
    glass.innerHTML = '<div class="' + cls + '" data-stage="' + stage + '"' + (theme ? ' data-theme="' + theme + '"' : '') + wattrs +
      (fig.dataset.scheme ? ' data-scheme="' + fig.dataset.scheme + '"' : '') + ' style="width:' + b[0] + 'px;height:' + b[1] + 'px">' + inner + '</div>';
    fit(fig);
  }
  function fit(fig) {
    var kind = (fig.className.match(/dev--(\w+)/) || [])[1] || 'wall';
    var glass = fig.querySelector('.dev__glass');
    fig.style.setProperty('--dwp', fig.clientWidth + 'px');
    if (glass) glass.style.setProperty('--k', glass.clientWidth / BASE[kind][0]);
  }
  window.hfRender = render;

  function devices() {
    document.querySelectorAll('.dev').forEach(function (f) {
      if (!f.style.getPropertyValue('--dw')) f.style.setProperty('--dw', (f.dataset.w || 320) + 'px');
      render(f);
    });
    var ro = new ResizeObserver(function (es) { es.forEach(function (e) { fit(e.target); }); });
    document.querySelectorAll('.dev').forEach(function (f) { ro.observe(f); });
    // stage strips drive the device named in data-for
    document.querySelectorAll('.stages').forEach(function (s) {
      s.addEventListener('click', function (ev) {
        var btn = ev.target.closest('button'); if (!btn) return;
        s.querySelectorAll('button').forEach(function (b) { b.setAttribute('aria-pressed', b === btn ? 'true' : 'false'); });
        document.querySelectorAll(s.dataset.for).forEach(function (f) { f.dataset.stage = btn.dataset.stage; render(f); });
      });
    });
  }
  function icons() {
    document.querySelectorAll('i[data-i]').forEach(function (el) {
      var t = document.createElement('span'); t.innerHTML = ic(el.dataset.i, el.className);
      el.replaceWith(t.firstChild);
    });
  }
  function stagesMarkup() {
    document.querySelectorAll('.stages:empty').forEach(function (s) {
      var on = s.dataset.on || 'day';
      s.setAttribute('role', 'group'); s.setAttribute('aria-label', 'Time of day');
      s.innerHTML = [['day', 'Day', 'sun', '7:00'], ['evening', 'Evening', 'sunset', '18:30'], ['night', 'Night', 'moon', '22:30'], ['resting', 'Resting', 'image', 'idle']].map(function (x) {
        return '<button type="button" data-stage="' + x[0] + '" aria-pressed="' + (x[0] === on) + '"><span>' + ic(x[2], 'i--sm') + x[1] + '</span><small>' + (x[3] === 'idle' ? 'when idle' : 'from ' + x[3]) + '</small></button>';
      }).join('');
    });
  }
  document.addEventListener('DOMContentLoaded', function () { shell(); icons(); stagesMarkup(); devices(); });
})();
