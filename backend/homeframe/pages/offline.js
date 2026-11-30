// Counts up while it waits and tries the board again every ten seconds.
const t0 = Date.now();
setInterval(() => {
  document.getElementById('t').textContent = 'Trying again — ' + Math.round((Date.now() - t0) / 1000) + 's';
}, 1000);
setTimeout(() => location.reload(), 10000);
