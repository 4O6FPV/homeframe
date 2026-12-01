"""The WebKit phone checks' own parts (no browser): the sign-in proxy stand-in
(crawl/authgate.py), the safe-area rewrite and the meta viewport judge."""
from __future__ import annotations

import http.client
import http.server
import socket
import threading
import time
import unittest
from urllib.parse import quote

from tools.uiqa.crawl import authgate
from tools.uiqa.crawl import webkit_phone as W


class _Upstream(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b"x" * 20000 if self.path == "/big" else b"board"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _get(url_host, port, path, cookie=None):
    c = http.client.HTTPConnection(url_host, port, timeout=5)
    c.request("GET", path, headers={"Cookie": cookie} if cookie else {})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r, body


class AuthGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        threading.Thread(target=cls.up.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.up.shutdown()

    def setUp(self):
        self.gate = authgate.AuthGate(("127.0.0.1", self.up.server_address[1])).start()

    def test_without_a_session_every_request_goes_to_sign_in_and_back(self):
        r, _ = _get("127.0.0.1", self.gate.port, "/dashboards/x?page=home")
        self.assertEqual(r.status, 302)
        rd = quote(f"{self.gate.url}/dashboards/x?page=home", safe="")
        self.assertEqual(r.getheader("Location"), f"{self.gate.auth_url}/?rd={rd}")
        # The sign-in page's button sets the cookie and sends the browser back.
        c = http.client.HTTPConnection("127.0.0.1", self.gate.auth_port, timeout=5)
        c.request("POST", "/", body=f"rd={rd}", headers={"Content-Type": "application/x-www-form-urlencoded"})
        signed = c.getresponse()
        signed.read()
        self.assertEqual(signed.status, 302)
        self.assertEqual(signed.getheader("Location"), f"{self.gate.url}/dashboards/x?page=home")
        cookie = signed.getheader("Set-Cookie").split(";")[0]
        r, body = _get("127.0.0.1", self.gate.port, "/dashboards/x", cookie)
        self.assertEqual((r.status, body), (200, b"board"))
        # Lapsed: back to the sign-in.
        self.gate.lapse()
        r, _ = _get("127.0.0.1", self.gate.port, "/dashboards/x", cookie)
        self.assertEqual(r.status, 302)

    def test_a_redirect_back_never_leaves_the_app(self):
        c = http.client.HTTPConnection("127.0.0.1", self.gate.auth_port, timeout=5)
        c.request("POST", "/", body="rd=https%3A%2F%2Felsewhere.example%2F",
                  headers={"Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.getheader("Location"), self.gate.url + "/")

    def test_down_refuses_and_up_lets_through(self):
        self.gate.require_auth = False
        self.gate.down()
        with self.assertRaises((ConnectionError, http.client.HTTPException, socket.timeout, OSError)):
            _get("127.0.0.1", self.gate.port, "/")
        self.gate.up()
        r, body = _get("127.0.0.1", self.gate.port, "/")
        self.assertEqual((r.status, body), (200, b"board"))

    def test_throttle_and_the_log(self):
        self.gate.require_auth = False
        self.gate.throttle(rtt_ms=100, kbps=400)
        t0 = time.time()
        r, body = _get("127.0.0.1", self.gate.port, "/big")
        took = time.time() - t0
        self.assertEqual(len(body), 20000)
        # 20 kB at 400 kbit/s is 0.4 s, plus the 0.1 s of latency.
        self.assertGreater(took, 0.45)
        entry = self.gate.log[-1]
        self.assertEqual((entry["path"], entry["status"]), ("/big", 200))
        self.assertGreater(entry["bytes"], 20000)


class PartsTest(unittest.TestCase):
    def test_safe_area_insets_are_written_in(self):
        css = ("a{padding-left:env(safe-area-inset-left, 0px)}"
               "b{bottom:calc(8px + env(safe-area-inset-bottom))}"
               "c{top:max(1px, env( safe-area-inset-top , calc(2px + 1px)))}")
        out = W.SAFE_RE.sub(lambda m: {"left": "59px", "bottom": "21px", "top": "0px"}[m.group(1)], css)
        self.assertNotIn("env(", out)
        self.assertIn("padding-left:59px", out)
        self.assertIn("calc(8px + 21px)", out)
        self.assertIn("max(1px, 0px)", out)

    def test_meta_viewport(self):
        self.assertIsNone(W._meta_ok("width=device-width, initial-scale=1, viewport-fit=cover"))
        self.assertIn("pinch turned off", W._meta_ok("width=device-width, initial-scale=1, user-scalable=no"))
        self.assertIn("maximum-scale", W._meta_ok("width=device-width, initial-scale=1, maximum-scale=1"))
        self.assertIsNone(W._meta_ok("width=device-width, initial-scale=1, maximum-scale=5"))
        self.assertEqual(W._meta_ok(None), "no meta viewport")

    def test_every_check_has_a_device_at_an_iphone_glass(self):
        for d in W.DEVICES.values():
            self.assertGreaterEqual(d["dpr"], 2)
        self.assertGreater(W.DEVICES["iphone15-landscape"]["w"], W.DEVICES["iphone15-landscape"]["h"])
        self.assertIn("iPhone", W.IOS_UA)


if __name__ == "__main__":
    unittest.main()
