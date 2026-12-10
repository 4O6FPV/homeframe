/* The page's line to the computer it runs on: the HTTP half of API.md.
 * A page that finds window.hfSetup already there (the mock, or a kiosk that
 * injects its own) uses that and never calls this. */
(function (root) {
  'use strict';
  var ns = (root.hfSetupUI = root.hfSetupUI || {});

  function createHttpBackend(base, token) {
    base = base || '/api';
    function call(method, path, body) {
      var headers = { Accept: 'application/json' };
      if (token) headers['X-Setup-Token'] = token;
      if (body !== undefined) headers['Content-Type'] = 'application/json';
      return fetch(base + path, {
        method: method, headers: headers, cache: 'no-store',
        body: body === undefined ? undefined : JSON.stringify(body),
      }).then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.status === 204 ? null : response.json().catch(function () { return null; });
      });
    }
    return {
      getState: function () { return call('GET', '/state'); },
      setLocale: function (request) { return call('POST', '/locale', request); },
      scanWifi: function () { return call('POST', '/wifi/scan', {}); },
      connectWifi: function (request) { return call('POST', '/wifi/connect', request); },
      install: function (request) { return call('POST', '/install', request); },
      retry: function () { return call('POST', '/retry', {}); },
      restart: function () { return call('POST', '/restart', {}); },
      powerOff: function () { return call('POST', '/poweroff', {}); },
    };
  }

  ns.createHttpBackend = createHttpBackend;
})(typeof globalThis !== 'undefined' ? globalThis : this);
