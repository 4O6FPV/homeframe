"""Chrome trace events -> screenshots, input times and long tasks.

The trace must have been recorded with the `disabled-by-default-devtools.screenshot`
category (one JPEG per compositor frame, on the device's own clock) and
`devtools.timeline` (input dispatch, console.timeStamp markers, tasks)."""
import base64

CATEGORIES = [
    "disabled-by-default-devtools.screenshot",
    "devtools.timeline",
    "toplevel",
    "latencyInfo",
]
INPUT_TYPES = {"touchstart", "pointerdown", "mousedown", "keydown", "keypress", "textInput", "beforeinput", "input"}
TASK_NAMES = {"ThreadControllerImpl::RunTask", "RunTask"}
LONG_TASK_US = 50_000


def parse(events):
    if isinstance(events, dict):
        events = events.get("traceEvents", [])
    shots, markers, dispatch, latency, tasks = [], {}, [], [], []
    main = set()
    for e in events:
        if e.get("ph") == "M" and e.get("name") == "thread_name" and e.get("args", {}).get("name") == "CrRendererMain":
            main.add((e.get("pid"), e.get("tid")))
    for e in events:
        n = e.get("name", "")
        a = e.get("args") or {}
        if n == "Screenshot" and "snapshot" in a:
            shots.append((e["ts"], base64.b64decode(a["snapshot"])))
        elif n == "TimeStamp":
            msg = (a.get("data") or {}).get("message", "")
            if msg.startswith("uiqa:"):
                markers[msg[5:]] = e["ts"]
        elif n == "EventDispatch" and (a.get("data") or {}).get("type") in INPUT_TYPES:
            dispatch.append((e["ts"], a["data"]["type"]))
        elif n.startswith("LatencyInfo.Flow") or n.startswith("InputLatency::"):
            latency.append(e["ts"])
        elif n in TASK_NAMES and e.get("ph") == "X" and e.get("dur", 0) >= LONG_TASK_US \
                and (not main or (e.get("pid"), e.get("tid")) in main):
            tasks.append((e["ts"], e["dur"]))
    shots.sort(key=lambda s: s[0])
    dispatch.sort()
    latency.sort()
    tasks.sort()
    top = []
    for ts, dur in tasks:            # outermost only: RunTask nests inside RunTask
        if top and ts < top[-1][0] + top[-1][1]:
            continue
        top.append((ts, dur))
    return {"shots": shots, "markers": markers, "dispatch": dispatch, "latency": latency, "long_tasks": top}


def input_time(p, after_us):
    """Best device-clock time (us) of the input sent right after a marker at after_us:
    the browser's first input-latency event, else the renderer's dispatch, else the
    marker itself. Returns (ts, source)."""
    for ts in p["latency"]:
        if ts >= after_us:
            if ts - after_us < 2_000_000:
                return ts, "latency_info"
            break
    for ts, typ in p["dispatch"]:
        if ts >= after_us:
            if ts - after_us < 2_000_000:
                return ts, "dispatch:" + typ
            break
    return after_us, "marker"
