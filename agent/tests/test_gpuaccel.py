"""What the kiosk's browser accelerates (gpuaccel.py), parsed from a
`SystemInfo.getInfo` result: the server's top tier is decided from these
facts, so "could not ask" must never read as "no acceleration"."""

from __future__ import annotations

import json

from hadash_agent import gpuaccel

AMD = {
    "gpu": {
        "featureStatus": {
            "gpu_compositing": "enabled",
            "video_decode": "enabled",
            "rasterization": "enabled",
        },
        "videoDecoding": [
            {"profile": "h264 main", "maxResolution": {"width": 4096, "height": 4096}},
            {"profile": "h264 high", "maxResolution": {"width": 4096, "height": 4096}},
            {"profile": "hevc main", "maxResolution": {"width": 8192, "height": 4352}},
            {"profile": "vp9 profile0", "maxResolution": {"width": 8192, "height": 4352}},
            {"profile": "av1 profile main", "maxResolution": {"width": 8192, "height": 4352}},
        ],
    }
}


def test_a_working_decoder_names_its_codecs_once_each() -> None:
    assert gpuaccel.parse(AMD) == {
        "gpu_compositing": "enabled",
        "video_decode": "enabled",
        "video_decode_profiles": ["h264", "hevc", "vp9", "av1"],
    }


def test_software_decoding_is_reported_as_it_is() -> None:
    info = {"gpu": {"featureStatus": {"gpu_compositing": "enabled",
                                      "video_decode": "disabled_software"}}}
    assert gpuaccel.parse(info) == {
        "gpu_compositing": "enabled",
        "video_decode": "disabled_software",
        "video_decode_profiles": [],
    }


def test_garbage_is_nothing_known() -> None:
    assert gpuaccel.parse({"gpu": "no"}) == {
        "gpu_compositing": None,
        "video_decode": None,
        "video_decode_profiles": [],
    }
    assert gpuaccel.parse({"gpu": {"featureStatus": {"video_decode": "a b\nc"}}})[
        "video_decode"
    ] is None


def _opener(url: str, timeout: float) -> bytes:
    assert url == "http://127.0.0.1:9222/json/version"
    return json.dumps(
        {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/abc"}
    ).encode()


def test_the_probe_asks_the_browser_target_with_the_local_origin() -> None:
    seen = {}

    def calls(ws_url, wanted, *, origin, timeout):
        seen.update(url=ws_url, wanted=wanted, origin=origin)
        return [AMD]

    found = gpuaccel.probe(opener=_opener, calls=calls)
    assert found["video_decode_profiles"] == ["h264", "hevc", "vp9", "av1"]
    assert seen == {
        "url": "ws://127.0.0.1:9222/devtools/browser/abc",
        "wanted": [("SystemInfo.getInfo", {})],
        "origin": "http://127.0.0.1:9222",
    }


def test_a_browser_that_is_not_up_is_not_known() -> None:
    def down(url: str, timeout: float) -> bytes:
        raise OSError("refused")

    assert gpuaccel.probe(opener=down, calls=lambda *a, **k: [AMD]) is None
    assert gpuaccel.probe(opener=_opener, calls=lambda *a, **k: None) is None


def test_a_socket_that_is_not_local_is_not_asked() -> None:
    def elsewhere(url: str, timeout: float) -> bytes:
        return json.dumps({"webSocketDebuggerUrl": "ws://example.test/devtools"}).encode()

    assert gpuaccel.probe(opener=elsewhere, calls=lambda *a, **k: [AMD]) is None


def test_the_report_carries_cores_always_and_the_browser_facts_once_known() -> None:
    answers = [None, gpuaccel.parse(AMD)]
    now = [0.0]
    accel = gpuaccel.Accel(clock=lambda: now[0], probe_fn=lambda **_: answers.pop(0))

    first = accel.fields()
    assert first["cpu_cores"] >= 1
    assert "video_decode" not in first  # not known yet: absent, never "off"

    second = accel.fields()  # asked again at once while nothing is known
    assert second["video_decode"] == "enabled"
    assert second["video_decode_profiles"] == ["h264", "hevc", "vp9", "av1"]

    now[0] = 60.0
    assert accel.fields()["video_decode"] == "enabled"  # cached: no third ask
    assert answers == []


def test_a_decoder_that_offered_nothing_says_so() -> None:
    facts = {"gpu_compositing": "enabled", "video_decode": "enabled",
             "video_decode_profiles": []}
    accel = gpuaccel.Accel(clock=lambda: 0.0, probe_fn=lambda **_: facts)
    assert accel.fields()["video_decode_profiles"] == []


def test_a_failed_ask_later_keeps_the_last_answer() -> None:
    answers = [gpuaccel.parse(AMD), None]
    now = [0.0]
    accel = gpuaccel.Accel(clock=lambda: now[0], probe_fn=lambda **_: answers.pop(0))
    accel.fields()
    now[0] = 601.0
    assert accel.fields()["video_decode"] == "enabled"


EMPTY_LIST = {"gpu": {"featureStatus": {"gpu_compositing": "enabled", "video_decode": "enabled"},
                      "videoDecoding": []}}


def _both(url: str, timeout: float) -> bytes:
    if url.endswith("/json"):
        return json.dumps([
            {"type": "service_worker", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/x"},
            {"type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/p1"},
        ]).encode()
    return _opener(url, timeout)


def test_an_empty_list_from_a_browser_whose_decoder_works_is_asked_of_the_page() -> None:
    """Seen on the first real mini PC: the status said enabled, the list was
    empty, and the page said the GPU decodes H.264, HEVC and VP9."""
    asked = []

    def calls(ws_url, wanted, *, origin, timeout):
        asked.append((ws_url, wanted[0][0]))
        if wanted[0][0] == "SystemInfo.getInfo":
            return [EMPTY_LIST]
        assert wanted[0][1]["awaitPromise"] is True and "mediaCapabilities" in wanted[0][1]["expression"]
        return [{"result": {"type": "string", "value": '["vp9", "h264", "hevc", "made-up"]'}}]

    found = gpuaccel.probe(opener=_both, calls=calls)
    assert found["video_decode_profiles"] == ["h264", "hevc", "vp9"]
    assert asked == [("ws://127.0.0.1:9222/devtools/browser/abc", "SystemInfo.getInfo"),
                     ("ws://127.0.0.1:9222/devtools/page/p1", "Runtime.evaluate")]


def test_a_page_that_says_nothing_is_power_efficient_leaves_the_list_empty() -> None:
    def calls(ws_url, wanted, *, origin, timeout):
        if wanted[0][0] == "SystemInfo.getInfo":
            return [EMPTY_LIST]
        return [{"result": {"type": "string", "value": "[]"}}]

    assert gpuaccel.probe(opener=_both, calls=calls)["video_decode_profiles"] == []
    # No page to ask, a page that fails, garbage: the list stays as the browser gave it.
    def no_pages(url: str, timeout: float) -> bytes:
        if url.endswith("/json"):
            raise OSError("refused")
        return _opener(url, timeout)

    assert gpuaccel.probe(opener=no_pages, calls=lambda url, wanted, **k: [EMPTY_LIST]
                          )["video_decode_profiles"] == []
    assert gpuaccel.probe(opener=_both, calls=lambda url, wanted, **k: [EMPTY_LIST]
                          if wanted[0][0] == "SystemInfo.getInfo" else None
                          )["video_decode_profiles"] == []
    assert gpuaccel.page_profiles({"result": {"value": "not json"}}) == []
    assert gpuaccel.page_profiles(None) == []


def test_software_decoding_never_asks_the_page() -> None:
    asked = []

    def calls(ws_url, wanted, *, origin, timeout):
        asked.append(wanted[0][0])
        return [{"gpu": {"featureStatus": {"video_decode": "disabled_software"}}}]

    assert gpuaccel.probe(opener=_both, calls=calls)["video_decode_profiles"] == []
    assert asked == ["SystemInfo.getInfo"]
