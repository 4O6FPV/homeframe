"""Any adb started in the image presents the hub's key (deploy/Dockerfile ADB_VENDOR_KEYS)."""

import os
import re

from homeframe.tv import adb, store

DOCKERFILE = os.path.join(os.path.dirname(__file__), "..", "..", "..", "deploy", "Dockerfile")


def test_the_image_names_the_same_key_the_server_presents(monkeypatch) -> None:
    for name in ("HOMEFRAME_DATA_DIR", "HOMEFRAME_TV_DATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(store, "_configured", None)
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: None)  # _env() makes HOME's folder
    with open(DOCKERFILE) as fh:
        text = fh.read()
    m = re.search(r"ADB_VENDOR_KEYS=(\S+)", text)
    assert m, "the image must set ADB_VENDOR_KEYS"
    assert m.group(1) == store.path("android", "adbkey") == adb._env()["ADB_VENDOR_KEYS"]
