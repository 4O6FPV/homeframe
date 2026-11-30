"""Finding the server again when its address has changed — #94, security-3.

The property under test is conservatism: discovery must never move a panel whose
server still answers, must make a candidate *prove the shared secret* before
adopting it, must do nothing at all without that secret, and must be a no-op on
a machine with no avahi. A second Homeframe server appearing on the LAN — by accident or
otherwise — must not be able to steal panels; and a host that merely answers
/healthz is exactly the rogue the proof exists to refuse.
"""

import json
from pathlib import Path

import pytest

from hadash_agent import discovery
from hadash_agent.discovery import (
    _browse,
    _prove,
    clear_adopted,
    discover_server,
    expected_proof,
    load_adopted,
    parse_avahi_browse,
    save_adopted,
)

# Real `avahi-browse --parsable --resolve` output shape: `+` is a sighting,
# `=` is resolved with address and port.
BROWSE = """+;eth0;IPv4;hadash;_hadash._tcp;local
=;eth0;IPv4;hadash;_hadash._tcp;local;host.local;192.0.2.71;8080;"path=/"
=;eth0;IPv6;hadash;_hadash._tcp;local;host.local;fe80::1;8080;"path=/"
=;wlan0;IPv4;hadash;_hadash._tcp;local;host.local;192.0.2.71;8080;"path=/"
"""
SECRET = "shared-install-secret"


class TestBrowsing:
    """`_homeframe._tcp` first, then `_hadash._tcp` — the name servers from
    before the rename announce, and the only one they announce."""

    def _fake_run(self, monkeypatch, outputs):
        asked = []

        def run(argv, **_kwargs):
            asked.append(argv[-1])
            return type("Done", (), {"stdout": outputs.get(argv[-1], "")})()

        monkeypatch.setattr(discovery.subprocess, "run", run)
        return asked

    def test_both_names_are_browsed_new_first(self, monkeypatch):
        asked = self._fake_run(monkeypatch, {})

        _browse(1.0)

        assert asked == ["_homeframe._tcp", "_hadash._tcp"]

    def test_a_server_from_before_the_rename_is_still_found(self, monkeypatch):
        self._fake_run(monkeypatch, {"_hadash._tcp": BROWSE})

        assert parse_avahi_browse(_browse(1.0)) == ["http://192.0.2.71:8080"]

    def test_a_server_announcing_both_names_is_one_candidate_new_name_first(self, monkeypatch):
        new = '=;eth0;IPv4;Homeframe on b;_homeframe._tcp;local;b.local;192.0.2.80;8080;"p"\n'
        self._fake_run(monkeypatch, {"_homeframe._tcp": new, "_hadash._tcp": BROWSE + new})

        assert parse_avahi_browse(_browse(1.0)) == [
            "http://192.0.2.80:8080",
            "http://192.0.2.71:8080",
        ]


def never_proves(*_a):
    raise AssertionError("a candidate was asked to prove itself")


class TestParsing:
    def test_takes_only_resolved_ipv4_records(self):
        assert parse_avahi_browse(BROWSE) == ["http://192.0.2.71:8080"]

    def test_survives_garbage(self):
        # avahi's output crosses a subprocess boundary; a truncated line must
        # not become a truncated URL.
        assert parse_avahi_browse("") == []
        assert parse_avahi_browse("=;eth0;IPv4;x") == []
        assert parse_avahi_browse("=;eth0;IPv4;x;_t;l;h;;8080;t") == []
        assert parse_avahi_browse("=;eth0;IPv4;x;_t;l;h;192.0.2.9;banana;t") == []


class TestAdoption:
    def test_a_healthy_current_url_is_never_moved(self):
        # The property that makes a rogue announcement harmless: whatever mDNS
        # says, a server that answers keeps its panels.
        result = discover_server(
            current_url="http://old:8080",
            secret=SECRET,
            browse=lambda _t: BROWSE,
            healthy=lambda url, _t: True,
            prove=never_proves,
        )
        assert result is None

    def test_adopts_a_candidate_only_after_it_proves_the_shared_secret(self):
        checked, proved = [], []

        def healthy(url, _t):
            checked.append(url)
            return False

        def prove(url, _t, secret):
            proved.append((url, secret))
            return url == "http://192.0.2.71:8080"

        result = discover_server(
            current_url="http://old:8080", secret=SECRET,
            browse=lambda _t: BROWSE, healthy=healthy, prove=prove,
        )
        assert result == "http://192.0.2.71:8080"
        # The old address was given its chance first, and the candidate was
        # asked for the proof with the install's own secret.
        assert checked == ["http://old:8080"]
        assert proved == [("http://192.0.2.71:8080", SECRET)]

    @pytest.mark.adversarial
    def test_a_candidate_that_answers_healthz_but_cannot_prove_is_not_adopted(self):
        # The rogue: a static avahi file and a one-file HTTP server answering
        # /healthz {"status": "ok"}. Before the proof it took the panel.
        result = discover_server(
            current_url="http://old:8080",
            secret=SECRET,
            browse=lambda _t: BROWSE,
            healthy=lambda url, _t: url != "http://old:8080",
            prove=lambda *_a: False,
        )
        assert result is None

    @pytest.mark.adversarial
    def test_no_secret_means_no_browse(self, monkeypatch, caplog):
        """Fail closed. An agent whose toml has no secret cannot tell a rogue
        from its server, so it does not look — and says so, once."""
        import hadash_agent.discovery as discovery_module

        monkeypatch.setattr(discovery_module, "_warned_no_secret", False)

        def boom(_t):
            raise AssertionError("browsed the network with no secret to check against")

        with caplog.at_level("WARNING"):
            for secret in (None, ""):
                result = discover_server(
                    current_url="http://old:8080", secret=secret,
                    browse=boom, healthy=lambda url, _t: False, prove=never_proves,
                )
                assert result is None
        assert caplog.text.count("discovery_disabled_no_secret") == 1

    def test_no_avahi_means_no_discovery_and_no_error(self):
        result = discover_server(
            current_url="http://old:8080",
            secret=SECRET,
            browse=lambda _t: "",
            healthy=lambda url, _t: False,
            prove=never_proves,
        )
        assert result is None


class FakeIdentity:
    """A host answering /api/agent/identity with a proof over `host` — or with
    whatever `body` says, for the hosts that answer wrongly."""

    def __init__(self, secret: str, host: str, body=None):
        self.secret, self.host, self.body = secret, host, body
        self.asked: list[str] = []

    def __call__(self, url, timeout=None):
        self.asked.append(url)
        return self

    def read(self):
        if self.body is not None:
            return json.dumps(self.body).encode()
        nonce = self.asked[-1].rsplit("nonce=", 1)[1]
        return json.dumps({"proof": expected_proof(self.secret, nonce, self.host)}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class TestProof:
    CANDIDATE = "http://192.0.2.50:8080"

    def test_the_proof_is_bound_to_the_candidates_address(self, caplog):
        """A relaying rogue forwards the nonce to the real server and hands
        back its answer. That answer is signed over the real server's
        address, and the agent signs over the one it actually reached."""
        relayed = FakeIdentity(SECRET, host="192.0.2.71:8080")
        with caplog.at_level("WARNING"):
            assert _prove(self.CANDIDATE, 1.0, SECRET, fetch=relayed) is False
        assert "discovery_candidate_rejected" in caplog.text
        assert relayed.asked[0].startswith(f"{self.CANDIDATE}/api/agent/identity?nonce=")

        genuine = FakeIdentity(SECRET, host="192.0.2.50:8080")
        assert _prove(self.CANDIDATE, 1.0, SECRET, fetch=genuine) is True

    @pytest.mark.adversarial
    def test_a_wrong_secret_or_a_bare_ok_is_not_a_proof(self):
        wrong = FakeIdentity("some-other-install", host="192.0.2.50:8080")
        assert _prove(self.CANDIDATE, 1.0, SECRET, fetch=wrong) is False
        bare = FakeIdentity(SECRET, host="192.0.2.50:8080", body={"status": "ok"})
        assert _prove(self.CANDIDATE, 1.0, SECRET, fetch=bare) is False
        junk = FakeIdentity(SECRET, host="192.0.2.50:8080", body={"proof": 7})
        assert _prove(self.CANDIDATE, 1.0, SECRET, fetch=junk) is False

    def test_an_unanswered_identity_is_not_this_one(self):
        def down(_url, timeout=None):
            raise OSError("connection refused")

        assert _prove(self.CANDIDATE, 1.0, SECRET, fetch=down) is False

    def test_every_nonce_is_fresh(self):
        genuine = FakeIdentity(SECRET, host="192.0.2.50:8080")
        _prove(self.CANDIDATE, 1.0, SECRET, fetch=genuine)
        _prove(self.CANDIDATE, 1.0, SECRET, fetch=genuine)
        nonces = {url.rsplit("nonce=", 1)[1] for url in genuine.asked}
        assert len(nonces) == 2
        assert all(len(n) == 32 for n in nonces)


class TestPersistence:
    def test_an_adopted_url_survives_a_restart(self, tmp_path: Path):
        # Runtime state beside the policy cache — never an edit to the
        # root-owned bootstrap config, which stays as the address of last
        # resort.
        save_adopted(tmp_path, "http://192.0.2.200:8080")
        assert load_adopted(tmp_path) == "http://192.0.2.200:8080"

    def test_nothing_cached_reads_as_none(self, tmp_path: Path):
        assert load_adopted(tmp_path / "nope") is None

    def test_clear_adopted_forgets_and_tolerates_absence(self, tmp_path: Path):
        save_adopted(tmp_path, "http://192.0.2.200:8080")
        clear_adopted(tmp_path)
        assert load_adopted(tmp_path) is None
        clear_adopted(tmp_path)  # already gone: not an error
        clear_adopted(tmp_path / "never-made")
