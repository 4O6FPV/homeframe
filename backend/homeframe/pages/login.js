var form = document.getElementById('f');
var err = document.getElementById('err');
var go = document.getElementById('go');
// Same-origin paths only. `next` is attacker-supplied and a bare assign()
// would turn this page into an open redirect — sign in here, land there.
// Checking its first characters was not enough: a browser reads `/\host`
// and `/<tab>/host` as `//host`. So it is resolved the way the browser will
// resolve it, kept only if that lands on this origin, and reduced to its path.
function samePath(raw) {
  if (!raw || raw.charAt(0) !== '/') return '';
  try {
    var url = new URL(raw, location.origin);
    return url.origin === location.origin ? url.pathname + url.search + url.hash : '';
  } catch (e) {
    return '';
  }
}
var next = samePath(new URLSearchParams(location.search).get('next'));

// Where an explicit `next` did not say, the entry board decides, then the
// role. The default used to be /admin unconditionally (a viewer landed on
// a raw 403), then role-based — and the role rule dropped the owner's own
// enrolled phone onto the desktop admin, cooked, on a 390px screen.
// Anyone WITH a board belongs on it; the desk is reached by asking for
// /admin, which arrives here carrying next=/admin.
function landing(user) {
  if (next) return next;
  if (user && user.dashboard_id) return '/panel';
  return (user && user.role === 'admin') ? '/admin' : '/panel';
}

function fail(message) {
  err.textContent = message;
  err.hidden = false;
  go.disabled = false;
  go.textContent = 'Sign in';
}

form.addEventListener('submit', function (event) {
  event.preventDefault();
  err.hidden = true;
  go.disabled = true;
  go.textContent = 'Signing in…';

  fetch('/api/auth/login', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      username: document.getElementById('u').value,
      password: document.getElementById('p').value
    })
  }).then(function (response) {
    if (response.ok) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        // This origin, then a path: never anywhere else, never a script URL.
        location.assign(location.origin + landing(body.user));
      });
    }
    return response.json().catch(function () { return {}; }).then(function (body) {
      // 429 carries a real message about how long to wait; everything else
      // gets one line, because "no such user" and "wrong password" must not
      // be distinguishable from out here.
      fail(response.status === 429
        ? (body.detail || 'Too many attempts. Try again shortly.')
        : 'That username and password did not match.');
    });
  }).catch(function () {
    fail('Could not reach the server.');
  });
});
