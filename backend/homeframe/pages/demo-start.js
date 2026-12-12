// The demo's Start here page (demo-start.html): each button signs in with one
// of the demo's public accounts (demo/seed.py) and opens what it names.
var PASSWORD = 'homeframe-demo';
var err = document.getElementById('err');

function fail(message) {
  err.textContent = message;
  err.hidden = false;
}

function start(button) {
  var label = button.textContent;
  // A phone-sized window, opened on the press itself (a browser blocks one opened later).
  var phone = button.hasAttribute('data-phone')
    ? window.open('about:blank', 'homeframe-demo-phone', 'popup,width=393,height=852')
    : null;
  err.hidden = true;
  button.disabled = true;
  button.textContent = 'Opening…';
  fetch('/api/auth/login', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: button.getAttribute('data-user'), password: PASSWORD })
  }).then(function (response) {
    button.disabled = false;
    button.textContent = label;
    if (!response.ok) {
      if (phone) phone.close();
      // The house is set up in the first half minute; before that nobody can sign in.
      fail(response.status === 429
        ? 'Too many tries. Wait a moment, then press again.'
        : 'The demo house is still being set up. Wait a few seconds, then press again.');
      return;
    }
    var next = location.origin + button.getAttribute('data-next');
    if (phone) phone.location.replace(next);
    else location.assign(next);
  }).catch(function () {
    button.disabled = false;
    button.textContent = label;
    if (phone) phone.close();
    fail('Could not reach the demo. Is it still running?');
  });
}

Array.prototype.forEach.call(document.querySelectorAll('button[data-user]'), function (button) {
  button.addEventListener('click', function () { start(button); });
});
