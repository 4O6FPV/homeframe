"""Reviewed gallery tiles (docs/CUSTOM-TILES.md, "Sharing a tile"): the
maintainers' signature (tiles/signing.py), the store's kept signature and
withdrawn tiles (tiles/store.py), a gallery tile entry's check
(packages/gallery.py) and the index's tile entries and withdrawals.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

from homeframe.packages import gallery
from homeframe.tiles import grants, package, signing
from homeframe.tiles.package import PackageRefused
from homeframe.tiles.store import TileStore

MANIFEST: dict[str, Any] = {
    "schema": "homeframe-tile/v1",
    "id": "porch-glow",
    "name": "Porch glow",
    "version": "1.2.0",
    "api": 2,
    "author": "a-neighbor",
    "license": "MIT",
    "description": "A lamp's state, large.",
    "entities": [
        {"slot": "lamp", "label": "A lamp", "domains": ["light"], "actions": ["light.toggle"]},
    ],
}


def tile(**changes: Any) -> package.TilePackage:
    return package.build(
        package.canonical_manifest({**MANIFEST, **changes}),
        b"homeframe.render({ type: 'text', text: 'glow' });",
    )


@pytest.fixture
def signer(monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    private = Ed25519PrivateKey.generate()
    raw = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    trusted = {signing.key_id(private.public_key()): base64.b64encode(raw).decode()}
    monkeypatch.setattr(signing, "TRUSTED_KEYS", trusted)
    return private


# --- the signature ---------------------------------------------------------------------


def test_the_shipped_keys_are_well_formed() -> None:
    assert signing.TRUSTED_KEYS
    for kid in signing.TRUSTED_KEYS:
        assert signing._public(kid) is not None  # noqa: SLF001


def test_a_signature_covers_exactly_one_id_version_and_fingerprint(signer) -> None:
    built = tile()
    record = signing.sign(signer, "porch-glow", "1.2.0", built.hash)
    assert signing.verify("porch-glow", "1.2.0", built.hash, record["key"], record["signature"])
    for tile_id, version, digest in (
        ("porch-glows", "1.2.0", built.hash),
        ("porch-glow", "1.2.1", built.hash),
        ("porch-glow", "1.2.0", tile(version="1.2.0", name="Other").hash),
    ):
        assert not signing.verify(tile_id, version, digest, record["key"], record["signature"])


@pytest.mark.parametrize(
    "key_id,signature",
    [
        (None, None),
        ("0" * 16, "A" * 86 + "=="),
        ("nothex", "A" * 86 + "=="),
        (123, []),
    ],
)
def test_anything_malformed_is_false_never_an_error(signer, key_id, signature) -> None:
    assert signing.verify("porch-glow", "1.2.0", tile().hash, key_id, signature) is False


def test_a_message_cannot_be_bent_by_its_parts() -> None:
    with pytest.raises(ValueError):
        signing.message("porch-glow\n1.2.0", "1.2.0", "a" * 64)
    with pytest.raises(ValueError):
        signing.message("porch-glow", "1.2.0\n", "a" * 64)


def test_a_key_listed_under_another_id_is_not_trusted(signer) -> None:
    ((_kid, raw),) = signing.TRUSTED_KEYS.items()
    assert signing._public("f" * 16, {"f" * 16: raw}) is None  # noqa: SLF001


# --- the store -------------------------------------------------------------------------


def test_reviewed_only_with_a_signature_that_verifies_now(tmp_path: Path, signer) -> None:
    store = TileStore(tmp_path)
    built = tile()
    store.install(built)
    assert store.reviewed(built) is False
    # A signature for something else is not kept.
    wrong = signing.sign(signer, "porch-glow", "9.9.9", built.hash)
    assert store.keep_signature(built, wrong) is False
    good = signing.sign(signer, "porch-glow", "1.2.0", built.hash)
    assert store.keep_signature(built, good) is True
    assert store.reviewed(built) is True


def test_a_key_no_longer_trusted_makes_it_a_file_again(
    tmp_path: Path, signer, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = TileStore(tmp_path)
    built = tile()
    store.install(built)
    store.keep_signature(built, signing.sign(signer, "porch-glow", "1.2.0", built.hash))
    monkeypatch.setattr(signing, "TRUSTED_KEYS", {})
    assert store.reviewed(built) is False


def test_a_withdrawn_tile_is_not_served_nor_installed_and_stays_withdrawn(tmp_path: Path) -> None:
    store = TileStore(tmp_path)
    built = tile()
    store.install(built)
    assert store.revoke({built.hash: "security", "nothex": "security"}) == [built.hash]
    assert store.get("porch-glow", built.hash) is None
    assert store.get("porch-glow", built.hash, revoked=True) is not None
    assert [p.hash for p in store.versions("porch-glow")] == [built.hash]
    assert store.versions("porch-glow", revoked=False) == []
    assert store.revoked(built.hash) == "security"
    # Only ever added to.
    assert store.revoke({}) == []
    assert store.revoked(built.hash) == "security"
    store.remove("porch-glow")
    with pytest.raises(PackageRefused, match="withdrew"):
        store.install(built)


def test_a_withdrawn_placement_gets_a_plain_card_and_a_sentence() -> None:
    built = tile()
    placement = SimpleNamespace(
        id="p1", tile="porch-glow", hash=built.hash, label="Porch",
        entities={"lamp": "light.porch"}, actions={"lamp": ["light.toggle"]},
    )
    out = grants.served(placement, built, runs=True, why=None, revoked=True)
    assert out["runs"] is False and out["why"] == "revoked" and out["slots"] == {}
    issues = grants.placement_issues(placement, built, lambda _e: None, revoked=True)
    assert issues and "withdrew" in issues[0]


# --- the gallery's tile entries ----------------------------------------------------------


def picture() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1200, 750), (240, 236, 228)).save(out, "PNG")
    return out.getvalue()


def tile_entry(tmp_path: Path, signer: Ed25519PrivateKey | None, **meta_over: Any) -> Path:
    built = tile()
    folder = tmp_path / "porch-glow"
    folder.mkdir()
    meta = {
        "format": "homeframe-gallery/v1", "id": "porch-glow", "kind": "tile",
        "title": "Porch glow", "author": "a-neighbor", "description": "A lamp's state, large.",
        "devices": ["wall", "tablet"], "requires": ["home_assistant"], "license": "MIT",
        "package": "porch-glow.hftile", "preview": "preview.png",
        "preview_alt": "A tile with a lamp's state.", "demo": None, "based_on": None,
        **meta_over,
    }
    (folder / "gallery.json").write_text(json.dumps(meta))
    (folder / "porch-glow.hftile").write_bytes(built.to_zip())
    (folder / "preview.png").write_bytes(picture())
    (folder / "source").mkdir()
    (folder / "source" / "manifest.json").write_bytes(built.manifest_bytes)
    (folder / "source" / "tile.js").write_bytes(built.js)
    if signer is not None:
        record = signing.sign(signer, "porch-glow", "1.2.0", built.hash)
        (folder / "signature.json").write_text(json.dumps(record))
    return folder


def test_a_signed_tile_entry_passes(tmp_path: Path, signer) -> None:
    assert gallery.check_entry(tile_entry(tmp_path, signer)) == []


def test_an_unsigned_tile_entry_is_not_published(tmp_path: Path, signer) -> None:
    problems = gallery.check_entry(tile_entry(tmp_path, None))
    assert any("not signed yet" in p for p in problems)


def test_a_tile_changed_after_signing_fails(tmp_path: Path, signer) -> None:
    folder = tile_entry(tmp_path, signer)
    changed = tile(entities=[{"slot": "lamp", "label": "A lamp", "domains": ["light"],
                              "actions": ["light.toggle", "light.turn_on"]}])
    (folder / "porch-glow.hftile").write_bytes(changed.to_zip())
    (folder / "source" / "manifest.json").write_bytes(changed.manifest_bytes)
    problems = gallery.check_entry(folder)
    assert any("doesn't verify" in p for p in problems)


def test_the_source_must_be_what_the_file_holds(tmp_path: Path, signer) -> None:
    folder = tile_entry(tmp_path, signer)
    (folder / "source" / "tile.js").write_bytes(b"homeframe.render({type:'text',text:'x'});")
    (folder / "source" / "notes.txt").write_text("hi")
    problems = gallery.check_entry(folder)
    assert any("source/tile.js isn't what" in p for p in problems)
    assert any("manifest.json and tile.js only" in p for p in problems)


def test_a_tile_entry_needs_a_code_license_and_no_demo(tmp_path: Path, signer) -> None:
    problems = gallery.check_entry(
        tile_entry(tmp_path, signer, license="CC-BY-4.0", demo={"device": "wall"})
    )
    assert any("a tile is licensed" in p for p in problems)
    assert any("no demo" in p for p in problems)


def test_a_board_entry_may_not_carry_a_signature_or_source(tmp_path: Path, signer) -> None:
    folder = tile_entry(tmp_path, signer, kind="board", package="porch-glow.homeframe")
    problems = gallery.check_entry(folder)
    assert any("signature.json" in p and "source" in p for p in problems)


def _index_tile(built: package.TilePackage, record: dict[str, str], **over: Any) -> dict:
    blob = built.to_zip()
    out = {
        "id": "porch-glow", "kind": "tile", "title": "Porch glow", "author": "a-neighbor",
        "description": "A lamp.", "devices": ["wall"], "requires": [], "license": "MIT",
        "package": {"path": "porch-glow/porch-glow.hftile", "sha256": "a" * 64, "size": len(blob)},
        "preview": {"path": "porch-glow/preview.png", "width": 1200, "height": 750, "alt": "A."},
        "demo": None, "based_on": None,
        "tile": {"version": "1.2.0", "fingerprint": built.hash, **record},
    }
    out.update(over)
    return out


def test_the_index_reads_tile_entries_only_when_their_parts_agree(signer) -> None:
    built = tile()
    record = signing.sign(signer, "porch-glow", "1.2.0", built.hash)
    record.pop("format")
    good = _index_tile(built, record)
    bad = [
        _index_tile(built, record, id="porch-glo"),  # the file is another entry's
        _index_tile(built, record, tile=None),
        _index_tile(built, record, license="CC-BY-4.0"),
        {**_index_tile(built, record), "kind": "board"},  # a board with a claim
    ]
    for item in bad:
        entries, skipped = gallery.parse_index(
            {"format": gallery.INDEX_FORMAT, "entries": [item]}
        )
        assert (entries, skipped) == ([], 1), item
    entries, skipped = gallery.parse_index({"format": gallery.INDEX_FORMAT, "entries": [good]})
    assert skipped == 0 and entries[0].tile is not None


def test_only_signed_withdrawals_count(signer) -> None:
    good = signing.sign_revocation(signer, "a" * 64, "security")
    stranger = signing.sign_revocation(Ed25519PrivateKey.generate(), "c" * 64, "security")
    moved = {**signing.sign_revocation(signer, "d" * 64, "broken"), "fingerprint": "e" * 64}
    reworded = {**signing.sign_revocation(signer, "f" * 64, "broken"), "reason": "security"}
    out = gallery.parse_revoked(
        {"revoked_tiles": [
            good,
            {"fingerprint": "b" * 64, "reason": "security"},  # unsigned
            stranger, moved, reworded,
            "junk",
        ]}
    )
    assert out == {"a" * 64: "security"}
    assert gallery.parse_revoked({"revoked_tiles": "x"}) == {}


def test_the_repositorys_withdrawal_list_is_checked(tmp_path: Path, signer) -> None:
    path = tmp_path / gallery.REVOKED_FILE
    good = signing.sign_revocation(signer, "a" * 64, "security")
    path.write_text(json.dumps({"format": gallery.REVOKED_FORMAT, "revoked": [good]}))
    assert gallery.check_revoked(path) == []
    path.write_text(json.dumps({"format": gallery.REVOKED_FORMAT,
                                "revoked": [{"fingerprint": "a" * 64, "reason": "security"}]}))
    assert gallery.check_revoked(path)
    path.write_text(json.dumps({"format": gallery.REVOKED_FORMAT,
                                "revoked": [{**good, "reason": "broken"}]}))
    assert any("doesn't verify" in p for p in gallery.check_revoked(path))
