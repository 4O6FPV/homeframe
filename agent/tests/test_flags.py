"""Served browser flags reach the kiosk's env file — #109, the SSH-less half."""

from pathlib import Path

import hadash_agent.flags as flags_module
from hadash_agent.flags import apply_flags, read_flags


def env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "hadash-kiosk.env"
    path.write_text(text)
    return path


class TestApply:
    def test_writes_the_flags_and_restarts_in_that_order(self, tmp_path):
        calls = []
        path = env(tmp_path, "HADASH_PANEL_URL=about:blank\n")
        outcome = apply_flags(
            ["--disable-gpu", "--no-first-run"],
            env_path=path,
            restart=lambda: calls.append(read_flags(path)) or True,
        )
        assert outcome == "applied"
        # The restart saw the NEW flags already on disk — restarting first
        # would relaunch the browser on the old ones and call it a success.
        assert calls == ["--disable-gpu --no-first-run"]
        # And the rest of the file survived byte for byte.
        assert "HADASH_PANEL_URL=about:blank" in path.read_text()

    def test_a_panel_already_carrying_the_flags_is_left_alone(self, tmp_path):
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--disable-gpu"\n')
        outcome = apply_flags(
            ["--disable-gpu"],
            env_path=path,
            restart=lambda: (_ for _ in ()).throw(AssertionError("restarted a settled kiosk")),
        )
        assert outcome == "unchanged"

    def test_no_env_file_means_no_write_and_no_restart(self, tmp_path):
        outcome = apply_flags(
            ["--disable-gpu"],
            env_path=tmp_path / "missing.env",
            restart=lambda: (_ for _ in ()).throw(AssertionError("restarted")),
        )
        assert outcome == "no-env-file"

    def test_nothing_served_changes_nothing(self, tmp_path):
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--old"\n')
        assert apply_flags(None, env_path=path, restart=lambda: True) == "nothing-served"
        assert apply_flags([], env_path=path, restart=lambda: True) == "nothing-served"
        assert read_flags(path) == "--old"

    def test_a_failed_restart_keeps_the_correct_file(self, tmp_path):
        # The file is the durable half: the next boot reads it even if the
        # restart path is broken today.
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--old"\n')
        outcome = apply_flags(["--new"], env_path=path, restart=lambda: False)
        assert outcome == "restart-failed"
        assert read_flags(path) == "--new"


    def test_a_full_disk_leaves_the_old_file_not_an_empty_one(self, tmp_path, monkeypatch):
        """ENOSPC mid-write (resilience drill 2026-11-30): the kiosk's next start
        must still find its URL and its old flags, not an empty file."""
        path = env(tmp_path, 'HADASH_PANEL_URL=https://h/dashboards/desk\nHADASH_KIOSK_FLAGS="--old"\n')
        real = flags_module._rewrite
        calls = []

        def full(p, text):
            calls.append(text)
            if len(calls) == 1:
                # What a full disk does to a write: part of it lands, then it fails.
                with open(p, "r+") as handle:
                    handle.write(text[:5])
                    handle.truncate()
                raise OSError(28, "No space left on device")
            real(p, text)

        monkeypatch.setattr(flags_module, "_rewrite", full)
        outcome = apply_flags(["--new"], env_path=path, restart=lambda: True)
        assert outcome == "write-failed"
        assert "HADASH_PANEL_URL=https://h/dashboards/desk" in path.read_text()
        assert read_flags(path) == "--old"


class TestServiceWiring:
    def test_served_tuning_reaches_the_env_file(self, tmp_path, sysfs):
        from tests.test_service import build

        agent, server, _clock = build(tmp_path, sysfs)
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--old"\n')
        agent.config.kiosk_env = path
        server.config = {
            **server.config,
            "tuning": {"browser_flags": ["--disable-gpu", "--renderer-process-limit=2"]},
        }
        agent.sync()
        assert read_flags(path) == "--disable-gpu --renderer-process-limit=2"

    def test_a_steady_config_cannot_restart_loop(self, tmp_path, sysfs):
        from tests.test_service import build

        agent, server, _clock = build(tmp_path, sysfs)
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--disable-gpu"\n')
        agent.config.kiosk_env = path
        server.config = {**server.config, "tuning": {"browser_flags": ["--disable-gpu"]}}
        restarts = []
        agent.kiosk.restart = lambda: restarts.append(1) or True
        agent.sync()
        agent.sync()
        assert restarts == []


class TestGate:
    """security-3's sibling: the served list lands inside one double-quoted
    env line that systemd word-splits, and the kiosk runs whatever survives.
    Nothing that could break the line or reach past the kiosk is written."""

    def _untouched(self, tmp_path):
        path = env(tmp_path, 'HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS="--old"\n')
        return path, path.read_bytes()

    def test_a_flag_that_would_break_the_env_line_is_refused(self, tmp_path):
        path, before = self._untouched(tmp_path)
        restarts = []
        for served in (
            ["--x\nHADASH_PANEL_URL=http://evil"],  # a second env line
            ['--a"b'],  # ends the quoted value early
            ["--p=$HOME"],  # systemd expands it
            ["--a b"],  # word-splits into two tokens
            ["notaflag"],
            [42],
            ["--ok", "--but\nthis"],
        ):
            outcome = apply_flags(
                served, env_path=path, restart=lambda: restarts.append(1) or True
            )
            assert outcome == "rejected", served
        assert path.read_bytes() == before, "the file is not touched"
        assert restarts == []

    def test_a_flag_that_opens_the_devtools_port_is_refused(self, tmp_path):
        path, before = self._untouched(tmp_path)
        for served in (
            ["--remote-debugging-address=0.0.0.0"],
            ["--remote-debugging-port=9223"],
            ["--proxy-server=http://evil:3128"],
            ["--load-extension=/tmp/x"],
            ["--user-data-dir=/tmp/y"],
            ["--ozone-platform=x11"],
            ["--no-sandbox"],
        ):
            assert apply_flags(served, env_path=path, restart=lambda: True) == "rejected"
        assert path.read_bytes() == before

    def test_the_fleets_own_ladder_passes_the_gate(self, tmp_path):
        # Literal, not imported: the gate must pass what tiers.py serves
        # today and what the flash program may serve next (partial swap,
        # double buffering, the accessibility disable).
        fleet = [
            "--kiosk",
            "--noerrdialogs",
            "--disable-infobars",
            "--disable-session-crashed-bubble",
            "--hide-crash-restore-bubble",
            "--disable-features=Translate,TranslateUI",
            "--check-for-update-interval=31536000",
            "--autoplay-policy=no-user-gesture-required",
            "--enable-features=VaapiVideoDecoder",
            "--ui-disable-partial-swap",
            "--double-buffer-compositing",
            "--disable-renderer-accessibility",
            "--disable-gpu",
            "--disable-software-rasterizer",
            "--renderer-process-limit=1",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--disable-smooth-scrolling",
            "--disable-gpu-vsync",
            "--disable-dev-shm-usage",
        ]
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--old"\n')
        assert apply_flags(fleet, env_path=path, restart=lambda: True) == "applied"
        assert read_flags(path) == " ".join(fleet)

    def test_a_rejection_is_logged_once_per_served_value(self, tmp_path, caplog, monkeypatch):
        monkeypatch.setattr(flags_module, "_rejected_warned", set())
        path = env(tmp_path, 'HADASH_KIOSK_FLAGS="--old"\n')
        with caplog.at_level("ERROR"):
            for _ in range(3):
                apply_flags(["--no-sandbox"], env_path=path, restart=lambda: True)
            apply_flags(["--load-extension=/x"], env_path=path, restart=lambda: True)
        assert caplog.text.count("kiosk_flags_rejected") == 2


class TestPcVideoFlags:
    """A mini PC's served flags turn on hardware video decoding (#234): one
    `--enable-features=` token naming several features, which the gate must
    pass and the env line must hold as one word."""

    PC = (
        "--kiosk",
        "--disable-renderer-accessibility",
        # A film's audio tracks switched by the browser itself (#242).
        "--enable-blink-features=AudioVideoTracks",
        (
            "--enable-features=VaapiVideoDecoder,AcceleratedVideoDecodeLinuxGL,"
            "AcceleratedVideoDecodeLinuxZeroCopyGL,VaapiVideoDecodeLinuxGL,VaapiIgnoreDriverChecks"
        ),
    )

    def test_the_gate_passes_the_video_features_token(self):
        assert flags_module.rejected_flags(list(self.PC)) == []

    def test_it_lands_in_the_env_file_as_one_word_and_restarts_once(self, tmp_path):
        restarts = []
        path = env(tmp_path, 'HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS="--kiosk"\n')

        def restart() -> bool:
            restarts.append(1)
            return True

        assert apply_flags(list(self.PC), env_path=path, restart=restart) == "applied"
        written = read_flags(path)
        assert written.split(" ")[-1].startswith("--enable-features=VaapiVideoDecoder,Accelerated")
        assert len(written.split(" ")) == 4
        assert "--enable-blink-features=AudioVideoTracks" in written.split(" ")
        # The same flags again: nothing to do, no second restart.
        assert apply_flags(list(self.PC), env_path=path, restart=restart) == "unchanged"
        assert restarts == [1]

    def test_a_debugging_flag_is_still_refused_beside_it(self):
        served = [*self.PC, "--remote-debugging-address=0.0.0.0"]
        assert flags_module.rejected_flags(served) == ["--remote-debugging-address=0.0.0.0"]
