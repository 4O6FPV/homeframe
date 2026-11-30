var form = document.getElementById('f');
var err = document.getElementById('err');
var go = document.getElementById('go');
// Read back out of the URL rather than templated into the markup: the code
// never needs to appear in the document at all.
var code = new URLSearchParams(location.search).get('code') || '';

function fail(message) {
  err.textContent = message;
  err.hidden = false;
  go.disabled = false;
  go.textContent = 'Set password & sign in';
}

form.addEventListener('submit', function (event) {
  event.preventDefault();
  var p1 = document.getElementById('p1').value;
  var p2 = document.getElementById('p2').value;
  if (p1.length < 12) { fail('Use at least 12 characters.'); return; }
  if (p1 !== p2) { fail('Those passwords do not match.'); return; }
  err.hidden = true;
  go.disabled = true;
  go.textContent = 'Enrolling…';

  fetch('/api/auth/enroll', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code: code, password: p1 })
  }).then(function (response) {
    if (response.ok) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        // Server-decided landing: /panel for a viewer, /admin for the owner.
        location.assign(body.landing || '/panel');
      });
    }
    return response.json().catch(function () { return {}; }).then(function (body) {
      if (response.status === 429) {
        fail(body.detail || 'Too many attempts. Try again shortly.');
      } else if (response.status === 400) {
        // The invite died between page load and submit (used, expired, or
        // replaced by a fresh mint). Same words as the dead page.
        fail('This invite has expired or was already used. ' +
             'Ask for a fresh one from the admin.');
      } else {
        fail(typeof body.detail === 'string'
          ? body.detail : 'That password was not accepted.');
      }
    });
  }).catch(function () {
    fail('Could not reach the server.');
  });
});
