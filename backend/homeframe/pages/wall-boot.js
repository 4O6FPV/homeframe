// Runs in the wall shell's <head>, before the bundle: paints the board's last
// photo straight away so a reload never flashes black. Only our own wallpaper
// URLs are honoured — the value comes from localStorage.
//
// At night, or resting dark (frontend core/boot-look.js: what the board last
// drew), it paints
// black instead and puts no photo up: the night face has no photo, and a
// reload (every deploy) lit a dark bedroom with the day's picture at full
// strength until the bundle ran. The last palette is stamped too, so a board
// without a photo does not first paint the light theme's pale ground.
(function () {
  var r = document.documentElement;
  var look = null;
  try {
    look = JSON.parse(localStorage.getItem('hd-boot-look:' + location.pathname) || 'null');
  } catch (e) { look = null; }
  if (look && typeof look.theme === 'string' && /^[a-z][a-z-]{0,23}$/.test(look.theme)) {
    r.setAttribute('data-theme', look.theme);
    r.style.colorScheme = look.theme === 'light' ? 'light' : 'dark';
  }
  if (look && (look.night === true || look.rest === 'dark')) {
    // The stylesheet (render-blocking, before any paint) makes it black;
    // the board takes the class off itself when it is not night (window.js).
    r.classList.add('hd-win-night');
    return;
  }
  try {
    var v = JSON.parse(localStorage.getItem('hd-wall-last:' + location.pathname) || 'null');
    if (v && typeof v.url === 'string' && /^\/api\/wallpapers\/img\/[a-z]\/[A-Za-z0-9._-]+\?size=(?:hd|sd)$/.test(v.url)) {
      r.classList.add('hd-wall-boot');
      r.style.background = '#0b0f14 url("' + v.url + '") center/cover no-repeat';
      if (v.shade) r.style.setProperty('--hd-wall-shade', String(v.shade));
    }
  } catch (e) { /* no storage: the bundle paints it a moment later */ }
})();
