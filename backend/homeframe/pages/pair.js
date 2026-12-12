// The pairing page (api/pairing.py): ask for a code, show it, and wait on the
// server until the admin types it. The key arrives as the panel cookie on the
// answer that says "paired" — this script never sees it — and the page then
// goes to /panel like any wall. A code that runs out is replaced by itself.
var codeEl = document.getElementById('code');
var stateEl = document.getElementById('state');
var errEl = document.getElementById('err');
var current = null;
var expiresAt = 0;
var ticking = null;

// The page's words in the house's language, when it is not English: the
// server puts them in `data-words` (api/pages.py `said`). The English is here,
// character for character as eink/words.py has it.
var words = {};
try { words = JSON.parse(document.documentElement.getAttribute('data-words') || '{}') || {}; } catch (e) { words = {}; }
function t(key, english) { return typeof words[key] === 'string' ? words[key] : english; }

function say(text) { stateEl.textContent = text; }
function fail(text) { errEl.textContent = text; errEl.hidden = !text; }

// What this device is, in the admin's words for it: never anything personal.
function label() {
  var ua = navigator.userAgent || '';
  var os = /Android/.test(ua) ? 'Android' : /iPad|iPhone/.test(ua) ? 'iOS'
    : /CrOS/.test(ua) ? 'ChromeOS' : /Windows/.test(ua) ? 'Windows'
    : /Mac OS X/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : 'a computer';
  var browser = /Fully/.test(ua) ? 'Fully Kiosk' : /Firefox\//.test(ua) ? 'Firefox'
    : /Edg\//.test(ua) ? 'Edge' : /Chrom(e|ium)\//.test(ua) ? 'Chromium'
    : /Safari\//.test(ua) ? 'Safari' : 'A browser';
  return browser + ' on ' + os;
}

function post(path, body) {
  return fetch(path, {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }).then(function (response) {
    return response.json().catch(function () { return {}; }).then(function (data) {
      if (!response.ok) {
        var error = new Error(typeof data.detail === 'string' ? data.detail : t('pair_refused', 'The server said no.'));
        error.retry = Number(response.headers.get('Retry-After')) || 0;
        throw error;
      }
      return data;
    });
  });
}

function tick() {
  var left = Math.max(0, Math.round((expiresAt - Date.now()) / 1000));
  var minutes = Math.floor(left / 60);
  var seconds = String(left % 60).padStart(2, '0');
  say(t('pair_waiting', 'Waiting for the admin… This code works for {time} more.').replace('{time}', minutes + ':' + seconds));
}

function start() {
  fail('');
  post('/api/pair/start', { kind: 'browser', label: label() }).then(function (data) {
    current = data;
    expiresAt = Date.now() + data.expires_in * 1000;
    codeEl.textContent = data.code;
    clearInterval(ticking);
    ticking = setInterval(tick, 1000);
    tick();
    wait();
  }).catch(function (error) {
    current = null;
    codeEl.textContent = '······';
    fail(error.message || t('pair_unreachable', 'Could not reach the server.'));
    say(t('pair_retry', 'Trying again shortly…'));
    setTimeout(start, Math.max(error.retry || 0, 10) * 1000);
  });
}

function wait() {
  var mine = current;
  post('/api/pair/wait', { pair_id: mine.pair_id, secret: mine.secret }).then(function (data) {
    if (mine !== current) return;
    if (data.status === 'paired') {
      clearInterval(ticking);
      codeEl.classList.add('done');
      say(t('pair_paired', 'Paired. Opening this screen’s board…'));
      // A browser too old for the boards goes straight to the basic face.
      location.replace(tooOld ? '/basic' : (data.next || '/panel'));
    } else if (data.status === 'expired') {
      start();
    } else {
      wait();
    }
  }).catch(function () {
    if (mine !== current) return;
    // A server restart forgets a waiting code: ask for a new one.
    fail(t('pair_lost', 'Lost the server for a moment.'));
    setTimeout(start, 5000);
  });
}

// A browser too old to run the screens (wall-boot.js checks the same) still
// pairs: it shows the basic face (basic.js, docs/BASIC-FACE.md), and is told so
// under its code. One too old even to ask for a code (before iOS 10.3: this
// page's own fetch) gets no code and is told why, as every old browser was.
var tooOld = typeof [].at !== 'function' || typeof Object.hasOwn !== 'function';
var tooOldToPair = typeof fetch !== 'function' || typeof Promise !== 'function'
  || typeof ''.padStart !== 'function';
if (tooOldToPair) {
  codeEl.textContent = '';
  say('');
  fail(t('pair_too_old', 'This browser is too old for Homeframe. The boards need Safari 15.4 or later (an iPad Air 2, iPad mini 4 or newer can update to iPadOS 15.8 in Settings → General → Software Update) or Chrome 93 or later. The basic view needs iOS 12 or later.'));
  codeEl.hidden = true;
  var sub = document.querySelector('.sub');
  if (sub) sub.hidden = true;
} else {
  if (tooOld) {
    var basic = document.getElementById('basic');
    if (basic) basic.hidden = false;
  }
  start();
}
