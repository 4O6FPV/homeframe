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

// The house's own sign-in provider (OpenID Connect), when it has set one up.
// The link carries the same checked `next`; the server checks it again.
var SSO_ERRORS = {
  state: 'That sign-in took too long or did not start here. Try again.',
  provider: 'Could not reach your sign-in provider. Use your Homeframe password, or try again.',
  token: 'Your sign-in provider\u2019s answer could not be verified. Tell the person who runs this house.',
  not_allowed: 'Your sign-in worked, but that account may not use Homeframe. Ask the person who runs this house.',
  use_password: 'Sign in to this account with its Homeframe password.',
  denied: 'The sign-in was canceled at your provider.',
  linked_elsewhere: 'That provider account is already linked to another Homeframe account.',
  slow_down: 'Too many attempts. Try again shortly.',
  busy: 'Somebody else was signing in at the same moment. Try again.',
  off: 'Single sign-on is turned off. Use your Homeframe password.'
};
(function () {
  var code = new URLSearchParams(location.search).get('sso_error');
  if (code) {
    err.textContent = SSO_ERRORS[code] || 'That sign-in did not work. Try again.';
    err.hidden = false;
  }
  fetch('/api/auth/oidc/status', { credentials: 'same-origin' }).then(function (response) {
    return response.ok ? response.json() : null;
  }).then(function (body) {
    if (!body || !body.enabled) return;
    var link = document.getElementById('sso-link');
    if (body.label) link.textContent = 'Sign in with ' + body.label;
    if (next) link.href = '/api/auth/oidc/login?next=' + encodeURIComponent(next);
    document.getElementById('sso').hidden = false;
  }).catch(function () { /* the password form is still here */ });
})();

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
