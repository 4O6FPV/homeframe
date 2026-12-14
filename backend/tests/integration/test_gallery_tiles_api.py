"""Custom tiles from the community gallery (docs/CUSTOM-TILES.md, "Sharing a
tile"; api/gallery.py): listed only with the maintainers' signature, the file
held to what was signed before anyone sees it, installed only as the
fingerprint the admin reviewed, and a withdrawn tile never served again.

The gallery is a stand-in served by httpx's MockTransport, and the project's
key is a test key put in place of the shipped one.
"""

from __future__ import annotations

import base64
import hashlib
import io
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

from homeframe.tiles import package, signing
from tests.conftest import AdminClient

BASE = "https://gallery.example.test/homeframe/gallery/"

MANIFEST: dict[str, Any] = {
    "schema": "homeframe-tile/v1",
    "id": "porch-glow",
    "name": "Porch glow",
    "version": "1.2.0",
    "api": 2,
    "author": "a-neighbor",
    "license": "MIT",
    "entities": [
        {"slot": "lamp", "label": "A lamp", "domains": ["light"], "actions": ["light.toggle"]},
    ],
}


def tile(**changes: Any) -> package.TilePackage:
    return package.build(
        package.canonical_manifest({**MANIFEST, **changes}),
        b"homeframe.render({ type: 'text', text: 'glow' });",
    )


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1200, 750), (30, 30, 40)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def signer(monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    trusted = {signing.key_id(private.public_key()): base64.b64encode(raw).decode()}
    monkeypatch.setattr(signing, "TRUSTED_KEYS", trusted)
    return private


def entry(built: package.TilePackage, record: dict[str, str], **over: Any) -> dict[str, Any]:
    blob = built.to_zip()
    out = {
        "id": built.manifest.id,
        "kind": "tile",
        "title": built.manifest.name,
        "author": "a-neighbor",
        "description": "A lamp's state, large.",
        "devices": ["wall", "tablet"],
        "requires": ["home_assistant"],
        "license": "MIT",
        "package": {
            "path": f"{built.manifest.id}/{built.manifest.id}.hftile",
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size": len(blob),
        },
        "preview": {"path": f"{built.manifest.id}/preview.png", "width": 1200, "height": 750,
                    "alt": "A tile."},
        "demo": None,
        "based_on": None,
        "tile": {
            "version": built.manifest.version,
            "fingerprint": built.hash,
            "key": record["key"],
            "signature": record["signature"],
        },
    }
    out.update(over)
    return out


class Stand:
    def __init__(self, built: package.TilePackage, private: Ed25519PrivateKey) -> None:
        self.built = built
        self.record = signing.sign(private, built.manifest.id, built.manifest.version, built.hash)
        self.files: dict[str, bytes] = {
            "porch-glow/porch-glow.hftile": built.to_zip(),
            "porch-glow/preview.png": _png(),
        }
        self.index: dict[str, Any] = {
            "format": "homeframe-gallery-index/v1",
            "entries": [entry(built, self.record)],
        }
        self.seen: list[str] = []

    def serve(self, built: package.TilePackage) -> None:
        """Serve another file under the same name, the list's checksum updated
        to match (what someone who took over the site could do)."""
        blob = built.to_zip()
        self.files["porch-glow/porch-glow.hftile"] = blob
        self.index["entries"][0]["package"].update(
            sha256=hashlib.sha256(blob).hexdigest(), size=len(blob)
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/homeframe/gallery/")
        self.seen.append(path)
        if path == "index.json":
            return httpx.Response(200, json=self.index)
        if path in self.files:
            return httpx.Response(200, content=self.files[path])
        return httpx.Response(404)


@pytest.fixture
def stand(admin_client: AdminClient, monkeypatch: pytest.MonkeyPatch, signer) -> Stand:
    monkeypatch.setenv("HOMEFRAME_GALLERY_URL", BASE)
    served = Stand(tile(), signer)
    admin_client.raw.app.state.gallery_transport = httpx.MockTransport(served)
    for feature in ("community_gallery", "custom_tiles"):
        on = admin_client.put(f"/api/features/{feature}", json={"enabled": True})
        assert on.status_code == 200, on.text
    return served


def listing(client: AdminClient) -> dict[str, Any]:
    out = client.get("/api/gallery", params={"fresh": "true"})
    assert out.status_code == 200, out.text
    return out.json()


def review(client: AdminClient):
    return client.post("/api/gallery/porch-glow/tile", json={})


def install(client: AdminClient, fingerprint: str):
    return client.post("/api/gallery/porch-glow/tile/install", json={"fingerprint": fingerprint})


# --- listing ---------------------------------------------------------------------------


def test_a_signed_tile_is_listed_with_its_version_and_fingerprint(
    admin_client: AdminClient, stand: Stand
) -> None:
    body = listing(admin_client)
    (one,) = body["entries"]
    assert one["kind"] == "tile" and one["installed"] is False
    assert one["tile"] == {
        "version": "1.2.0", "fingerprint": stand.built.hash, "installed_version": None,
        "update": False,
    }
    assert body["unsigned"] == 0 and body["tiles_on"] is True
    # Listing downloads no tile.
    assert stand.seen == ["index.json"]


@pytest.mark.parametrize(
    "spoil",
    [
        lambda t: t.update(signature=base64.b64encode(b"\0" * 64).decode()),
        lambda t: t.update(key="0" * 16),
        lambda t: t.update(version="1.2.1"),
        lambda t: t.update(fingerprint="ab" * 32),
        lambda t: t.pop("signature"),
    ],
    ids=["forged", "unknown-key", "other-version", "other-fingerprint", "no-signature"],
)
def test_a_tile_without_a_good_signature_is_never_shown(
    admin_client: AdminClient, stand: Stand, spoil
) -> None:
    spoil(stand.index["entries"][0]["tile"])
    body = listing(admin_client)
    assert body["entries"] == []
    assert body["unsigned"] + body["skipped"] == 1
    # Nor can it be opened by its id.
    assert review(admin_client).status_code in (404, 422)
    assert "porch-glow/porch-glow.hftile" not in stand.seen


def test_a_signature_from_a_key_this_release_does_not_trust_is_refused(
    admin_client: AdminClient, stand: Stand
) -> None:
    stranger = Ed25519PrivateKey.generate()
    record = signing.sign(stranger, "porch-glow", "1.2.0", stand.built.hash)
    stand.index["entries"][0]["tile"].update(record)
    assert listing(admin_client)["entries"] == []


# --- reviewing and installing ------------------------------------------------------------


def test_review_shows_what_it_asks_for_and_installs_nothing(
    admin_client: AdminClient, stand: Stand
) -> None:
    out = review(admin_client)
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["tile"]["hash"] == stand.built.hash
    assert body["tile"]["entities"][0]["actions"] == ["light.toggle"]
    assert body["gallery"]["reviewed"] is True
    assert body["installed"] is False
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []


def test_installing_keeps_the_signature_and_marks_it_reviewed(
    admin_client: AdminClient, stand: Stand
) -> None:
    done = install(admin_client, stand.built.hash)
    assert done.status_code == 201, done.text
    (version,) = admin_client.get("/api/custom-tiles").json()["tiles"][0]["versions"]
    assert version["reviewed"] is True and version["revoked"] is None
    assert listing(admin_client)["entries"][0]["installed"] is True


def test_the_same_tile_from_a_file_is_not_reviewed(admin_client: AdminClient, stand: Stand) -> None:
    done = admin_client.post("/api/custom-tiles", content=stand.built.to_zip())
    assert done.status_code == 201, done.text
    (version,) = admin_client.get("/api/custom-tiles").json()["tiles"][0]["versions"]
    assert version["reviewed"] is False


def test_install_needs_the_fingerprint_the_admin_reviewed(
    admin_client: AdminClient, stand: Stand
) -> None:
    assert install(admin_client, "ab" * 32).status_code == 409
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []


def test_a_swapped_file_is_refused_even_with_a_matching_checksum(
    admin_client: AdminClient, stand: Stand
) -> None:
    # Someone serves other code under the signed name, and fixes the list's checksum.
    stand.serve(tile(entities=[{"slot": "lamp", "label": "A lamp", "domains": ["light"],
                                "actions": ["light.toggle", "light.turn_on"]}]))
    out = review(admin_client)
    assert out.status_code == 422
    assert "signed" in out.json()["detail"]
    assert install(admin_client, stand.built.hash).status_code == 422
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []


def test_a_file_that_does_not_match_the_list_is_refused(
    admin_client: AdminClient, stand: Stand
) -> None:
    stand.files["porch-glow/porch-glow.hftile"] = tile(version="1.2.1").to_zip()
    assert review(admin_client).status_code == 409
    assert install(admin_client, stand.built.hash).status_code == 409


def test_tiles_switched_off_nothing_is_downloaded(admin_client: AdminClient, stand: Stand) -> None:
    admin_client.put("/api/features/custom_tiles", json={"enabled": False})
    assert listing(admin_client)["tiles_on"] is False
    assert review(admin_client).status_code == 409
    assert "porch-glow/porch-glow.hftile" not in stand.seen


def test_a_tile_entry_is_not_staged_as_a_board(admin_client: AdminClient, stand: Stand) -> None:
    assert admin_client.post("/api/gallery/porch-glow/stage", json={}).status_code == 422


def test_a_newer_reviewed_version_is_pointed_out(
    admin_client: AdminClient, stand: Stand, signer: Ed25519PrivateKey
) -> None:
    assert install(admin_client, stand.built.hash).status_code == 201
    newer = tile(version="1.3.0")
    record = signing.sign(signer, "porch-glow", "1.3.0", newer.hash)
    stand.index["entries"] = [entry(newer, record)]
    stand.files["porch-glow/porch-glow.hftile"] = newer.to_zip()
    facts = listing(admin_client)["entries"][0]["tile"]
    assert facts["installed_version"] == "1.2.0" and facts["update"] is True


# --- withdrawn ----------------------------------------------------------------------------


def test_a_withdrawn_tile_stops_being_served_for_good(
    admin_client: AdminClient, stand: Stand, signer: Ed25519PrivateKey
) -> None:
    assert install(admin_client, stand.built.hash).status_code == 201
    frame = f"/api/custom-tiles/frame/porch-glow/{stand.built.hash}"
    assert admin_client.get(frame).status_code == 200
    stand.index["revoked_tiles"] = [
        signing.sign_revocation(signer, stand.built.hash, "security")
    ]
    body = listing(admin_client)
    assert body["withdrawn"] == 1
    # Not offered any more, and not served.
    assert body["entries"] == []
    assert admin_client.get(frame).status_code == 404
    (version,) = admin_client.get("/api/custom-tiles").json()["tiles"][0]["versions"]
    assert version["revoked"] == "security"
    # Nor exported, nor added again from a file.
    export = f"/api/custom-tiles/export/porch-glow/{stand.built.hash}"
    assert admin_client.get(export).status_code == 404
    again = admin_client.post("/api/custom-tiles/inspect", content=stand.built.to_zip())
    assert again.json()["revoked"] == "security"
    # The gallery dropping it from its list does not bring it back.
    stand.index.pop("revoked_tiles")
    assert listing(admin_client)["withdrawn"] == 0
    assert admin_client.get(frame).status_code == 404
    # The admin can still remove it.
    assert admin_client.delete("/api/custom-tiles/porch-glow").status_code == 200


@pytest.mark.parametrize("stranger", [False, True], ids=["unsigned", "someone-elses-key"])
def test_a_withdrawal_without_the_projects_signature_is_ignored(
    admin_client: AdminClient, stand: Stand, stranger: bool
) -> None:
    """A list changed on its way to the house can't switch its tiles off."""
    assert install(admin_client, stand.built.hash).status_code == 201
    item: dict[str, str] = {"fingerprint": stand.built.hash, "reason": "security"}
    if stranger:
        item = signing.sign_revocation(Ed25519PrivateKey.generate(), stand.built.hash, "security")
    stand.index["revoked_tiles"] = [item]
    body = listing(admin_client)
    assert body["withdrawn"] == 0 and len(body["entries"]) == 1
    frame = f"/api/custom-tiles/frame/porch-glow/{stand.built.hash}"
    assert admin_client.get(frame).status_code == 200
