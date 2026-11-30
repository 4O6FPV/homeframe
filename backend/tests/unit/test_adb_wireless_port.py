"""adb.find_wireless_port: the open port that connects as a device wins."""

import asyncio

from homeframe.tv import adb


def test_finds_the_port_that_connects(monkeypatch) -> None:
    async def opened(ip, port, gate):
        return port if port in (35207, 41077) else None

    async def connect(ip, port=5555):
        if port != 41077:
            raise adb.AdbError("not a device")
        return f"{ip}:{port}"

    async def run(*args, timeout=30):
        return ""

    monkeypatch.setattr(adb, "_open", opened)
    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb, "_run", run)
    assert asyncio.run(adb.find_wireless_port("10.0.0.7", range(35000, 42000))) == "10.0.0.7:41077"


def test_none_when_nothing_connects(monkeypatch) -> None:
    async def opened(ip, port, gate):
        return None

    monkeypatch.setattr(adb, "_open", opened)
    assert asyncio.run(adb.find_wireless_port("10.0.0.7", range(35000, 35010))) is None


def test_tcpip_switches_and_connects_on_5555(monkeypatch) -> None:
    calls: list[str] = []

    async def run(*args, timeout=30):
        calls.append(" ".join(args))
        return "restarting in TCP mode port: 5555" if "tcpip" in args else ""

    tries = {"n": 0}

    async def connect(ip, port=5555):
        tries["n"] += 1
        if tries["n"] < 2:
            raise adb.AdbError("not yet")
        return f"{ip}:{port}"

    async def nap(_s):
        return None

    monkeypatch.setattr(adb, "_run", run)
    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb.asyncio, "sleep", nap)
    assert asyncio.run(adb.tcpip("10.0.0.7:41077", "10.0.0.7")) == "10.0.0.7:5555"
    assert calls[0] == "-s 10.0.0.7:41077 tcpip 5555"
    assert "disconnect 10.0.0.7:41077" in calls


def test_tcpip_refused_is_an_error(monkeypatch) -> None:
    async def run(*args, timeout=30):
        return "error: device offline"

    monkeypatch.setattr(adb, "_run", run)
    import pytest
    with pytest.raises(adb.AdbError):
        asyncio.run(adb.tcpip("10.0.0.7:41077", "10.0.0.7"))


def test_the_scan_covers_the_kernel_s_whole_ephemeral_range() -> None:
    # adbd's wireless-debugging port is the kernel's pick from 32768-60999.
    assert adb.WIRELESS_PORTS.start <= 32768 and adb.WIRELESS_PORTS.stop >= 61000
