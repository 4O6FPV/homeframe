"""Frigate's face recognition, as it arrives over MQTT — parsing only.

Two messages say "Frigate thinks this face is that person". Both are read,
because which one a home sees first depends on its Frigate version and config:

1. `<prefix>/tracked_object_update` (Frigate 0.16 and later; checked against
   0.18.2, `frigate/data_processing/real_time/face.py`, which publishes it
   through `requestor.send_data("tracked_object_update", json.dumps({...}))`,
   and docs/docs/integrations/mqtt.md):

       {"type": "face",
        "id": "1607123955.475377-mxklsc",     # the tracked object's event id
        "name": "alex",                        # best match, or null for none
        "score": 0.95,                         # running weighted average
        "camera": "hall_tablet",
        "timestamp": 1607123958.748393}

   Published after *every* recognition attempt, whether or not the score
   reached Frigate's own `recognition_threshold` — so the score is ours to
   judge, and a null (or "unknown") name is not a person. The same topic
   carries other `type`s ("description", "lpr", "classification"); those are
   not faces and are ignored.

2. `<prefix>/events` (every version with face recognition): the tracked
   object's lifecycle, `{"type": "new"|"update"|"end", "before": {...},
   "after": {...}}`. A recognised person is `after.label == "person"` with
   `after.sub_label == ["alex", 0.79]` — name and score — once Frigate's own
   threshold is met (null before). A plain-string sub label (an older Frigate,
   or a classification model's label) carries no score and is not a face
   match, so it is ignored. An `end` is somebody leaving, not arriving.

Nothing here decides anything: `rules/looking.py` maps the camera to screens
and the name to a person.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

# What Frigate says for a face it could not match.
_NO_MATCH = {"", "unknown", "none", "null"}


@dataclass(frozen=True)
class FaceSighting:
    """One face Frigate put a name to: on `camera`, as `name`, with `score`."""

    camera: str
    name: str
    score: float
    event_id: str | None = None
    source: str = "tracked_object_update"


def _decode(payload: str | bytes) -> dict[str, Any] | None:
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _score(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    return score if 0.0 <= score <= 1.0 else None


def _name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip()
    return None if name.casefold() in _NO_MATCH else name


def parse_tracked_object_update(payload: str | bytes) -> FaceSighting | None:
    """A `tracked_object_update` of type "face" with a name and a score."""
    data = _decode(payload)
    if data is None or data.get("type") != "face":
        return None
    name = _name(data.get("name"))
    score = _score(data.get("score"))
    camera = data.get("camera")
    if name is None or score is None or not isinstance(camera, str) or not camera:
        return None
    event_id = data.get("id") if isinstance(data.get("id"), str) else None
    return FaceSighting(camera, name, score, event_id, "tracked_object_update")


def parse_event(payload: str | bytes) -> FaceSighting | None:
    """An `events` message whose person carries a `[name, score]` sub label."""
    data = _decode(payload)
    if data is None or data.get("type") not in ("new", "update"):
        return None
    after = data.get("after")
    if not isinstance(after, dict) or after.get("label") != "person":
        return None
    sub_label = after.get("sub_label")
    if not isinstance(sub_label, (list, tuple)) or len(sub_label) < 2:
        return None
    name = _name(sub_label[0])
    score = _score(sub_label[1])
    camera = after.get("camera")
    if name is None or score is None or not isinstance(camera, str) or not camera:
        return None
    event_id = after.get("id") if isinstance(after.get("id"), str) else None
    return FaceSighting(camera, name, score, event_id, "events")


def parse(topic: str, payload: str | bytes, prefix: str = "frigate") -> FaceSighting | None:
    """Either message, by its topic under Frigate's `prefix`."""
    if topic == f"{prefix}/tracked_object_update":
        return parse_tracked_object_update(payload)
    if topic == f"{prefix}/events":
        return parse_event(payload)
    return None
