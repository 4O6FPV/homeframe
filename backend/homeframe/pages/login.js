var form = document.getElementById('f');
var err = document.getElementById('err');
var go = document.getElementById('go');
var next = new URLSearchParams(location.search).get('next') || '';
// Same-origin paths only. `next` is attacker-supplied and a bare assign()
// would turn this page into an open redirect — sign in here, land there.
if (next && (next.charAt(0) !== '/' || next.charAt(1) === '/')) next = '';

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
        location.assign(landing(body.user));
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
