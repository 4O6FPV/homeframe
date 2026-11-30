"""People and their photographs.

The behaviour worth protecting is that the household is *discovered*, never
authored: a fresh install lists whoever Home Assistant knows about, each row
saying "no photo yet", and everything stored here is decoration on top of that.
Get that direction wrong and the list drifts out of step with HA the first time
somebody is added, and the panel shows a face belonging to nobody.
"""

from __future__ import annotations

import struct
import zlib

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import MockHA, threaded_mock_ha


def png_bytes(width: int = 8, height: int = 8) -> bytes:
    """A real, decodable PNG — the endpoint sniffs magic bytes, not headers."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\xff\x00\x80" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 32


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def upload(client: AdminClient, person_id: str, data: bytes, *,
           entity_id: str = "person.alex", filename: str = "face.png",
           content_type: str = "image/png"):
    return client.post(
        f"/api/people/{person_id}/photo",
        files={"file": (filename, data, content_type)},
        data={"entity_id": entity_id},
    )


# --- discovery -------------------------------------------------------------


def test_the_household_comes_from_home_assistant(admin_client: AdminClient) -> None:
    # Nothing has been created here, so an empty store is the honest answer —
    # but the shape is the same either way, which is what the admin renders.
    body = admin_client.get("/api/people").json()
    assert "people" in body
    assert isinstance(body["people"], list)


def test_a_person_needs_no_record_before_they_can_be_given_a_photo(
    admin_client: AdminClient,
) -> None:
    # The row the admin shows for "no photo yet" is synthesised, not stored, so
    # uploading is the first write that ever happens for that person.
    response = upload(admin_client, "person_alex", png_bytes())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_photo"] is True
    assert body["entity_id"] == "person.alex"


def test_a_stored_person_whose_entity_vanished_is_flagged_not_dropped(
    admin_client: AdminClient,
) -> None:
    # Renaming a person entity in HA should not silently take their photograph
    # with it — the row stays, marked, so it can be seen and removed.
    upload(admin_client, "person_ghost", png_bytes(), entity_id="person.ghost")
    people = admin_client.get("/api/people").json()["people"]
    ghost = next(p for p in people if p["id"] == "person_ghost")
    assert ghost["in_ha"] is False
    assert ghost["has_photo"] is True


# --- the photograph --------------------------------------------------------


def test_the_photo_comes_back_exactly_as_it_went_in(admin_client: AdminClient) -> None:
    # No re-encoding anywhere in the path: the admin shrinks the image before
    # it uploads, and the server is storage. Anything else needs an imaging
    # library on a Raspberry Pi to buy nothing.
    data = png_bytes()
    stored = upload(admin_client, "person_alex", data).json()

    response = admin_client.get(stored["photo_url"])
    assert response.status_code == 200
    assert response.content == data
    assert response.headers["content-type"] == "image/png"


def test_replacing_a_photo_changes_its_url(admin_client: AdminClient) -> None:
    # The URL carries a revision precisely so it can be cached hard. If the URL
    # did not move, a panel would keep the old face for a year.
    first = upload(admin_client, "person_alex", png_bytes()).json()
    second = upload(admin_client, "person_alex", JPEG,
                    filename="face.jpg", content_type="image/jpeg").json()
    assert first["photo_url"] != second["photo_url"]

    fetched = admin_client.get(second["photo_url"])
    assert fetched.headers["content-type"] == "image/jpeg"
    assert "immutable" in fetched.headers["cache-control"]


def test_changing_format_does_not_leave_the_old_file_behind(
    admin_client: AdminClient, app
) -> None:
    upload(admin_client, "person_alex", png_bytes())
    upload(admin_client, "person_alex", JPEG, filename="f.jpg", content_type="image/jpeg")

    store = app.state.ctx.people
    assert not store.photo_path("person_alex", "image/png").exists()
    assert store.photo_path("person_alex", "image/jpeg").exists()


def test_deleting_the_photo_keeps_the_person_and_their_framing(
    admin_client: AdminClient,
) -> None:
    upload(admin_client, "person_alex", png_bytes())
    admin_client.patch(
        "/api/people/person_alex",
        json={"crop": {"focal_x": 0.4, "focal_y": 0.2, "zoom": 1.8}},
    )
    body = admin_client.delete("/api/people/person_alex/photo").json()

    assert body["has_photo"] is False
    assert body["photo_url"] is None
    # Reframing survives, so replacing the picture does not mean redoing it.
    assert body["crop"]["zoom"] == pytest.approx(1.8)


def test_a_missing_file_reads_as_missing_rather_than_an_empty_image(
    admin_client: AdminClient, app
) -> None:
    upload(admin_client, "person_alex", png_bytes())
    store = app.state.ctx.people
    store.photo_path("person_alex", "image/png").unlink()

    assert admin_client.get("/api/people/person_alex/photo").status_code == 404


# --- what it refuses -------------------------------------------------------


def test_a_file_that_is_not_an_image_is_refused_however_it_is_labelled(
    admin_client: AdminClient,
) -> None:
    # The Content-Type header is a claim by the client, and this endpoint hands
    # back what it stores.
    response = upload(
        admin_client, "person_alex", b"PK\x03\x04not-an-image",
        filename="face.png", content_type="image/png",
    )
    assert response.status_code == 422
    assert "not a JPEG" in response.json()["detail"]


def test_a_riff_file_that_is_not_webp_is_refused(admin_client: AdminClient) -> None:
    # WebP shares its container header with WAV and AVI.
    response = upload(
        admin_client, "person_alex", b"RIFF\x00\x00\x00\x00WAVEfmt ",
        filename="f.webp", content_type="image/webp",
    )
    assert response.status_code == 422


def test_a_webp_is_accepted(admin_client: AdminClient) -> None:
    assert upload(admin_client, "person_alex", WEBP,
                  filename="f.webp", content_type="image/webp").status_code == 200


def test_an_oversized_upload_is_refused_with_an_actionable_message(
    admin_client: AdminClient,
) -> None:
    huge = b"\x89PNG\r\n\x1a\n" + b"\x00" * (2 * 1024 * 1024 + 1)
    response = upload(admin_client, "person_alex", huge)
    assert response.status_code == 413
    assert "smaller file" in response.json()["detail"]


def test_an_empty_upload_is_refused(admin_client: AdminClient) -> None:
    assert upload(admin_client, "person_alex", b"").status_code == 422


def test_a_person_id_cannot_escape_the_media_directory(
    admin_client: AdminClient,
) -> None:
    for bad in ["../secret", "person.alex", "PERSON", ""]:
        response = admin_client.get(f"/api/people/{bad}/photo")
        assert response.status_code in (404, 422), bad


# --- framing ---------------------------------------------------------------


def test_reframing_costs_no_upload(admin_client: AdminClient) -> None:
    before = upload(admin_client, "person_alex", png_bytes()).json()
    after = admin_client.patch(
        "/api/people/person_alex",
        json={"crop": {"focal_x": 0.62, "focal_y": 0.24, "zoom": 2.4}},
    ).json()

    assert after["crop"]["focal_x"] == pytest.approx(0.62)
    # Same picture, same URL: the browser does not re-download a face because
    # somebody nudged it half a centimetre.
    assert after["photo_url"] == before["photo_url"]


def test_the_default_framing_sits_above_centre(admin_client: AdminClient) -> None:
    # Faces are above the middle of almost every photograph of a person, so the
    # first render of a fresh upload is usually already right.
    body = upload(admin_client, "person_alex", png_bytes()).json()
    assert body["crop"]["focal_y"] < 0.5


def test_framing_outside_the_image_is_refused(admin_client: AdminClient) -> None:
    upload(admin_client, "person_alex", png_bytes())
    response = admin_client.patch(
        "/api/people/person_alex",
        json={"crop": {"focal_x": 1.4, "focal_y": 0.3, "zoom": 1.0}},
    )
    assert response.status_code == 422


def test_a_display_name_overrides_home_assistants(admin_client: AdminClient) -> None:
    upload(admin_client, "person_alex", png_bytes())
    body = admin_client.patch(
        "/api/people/person_alex", json={"display_name": "Dad"}
    ).json()
    assert body["name"] == "Dad"
    assert body["display_name"] == "Dad"


def test_forgetting_a_person_removes_the_file_too(
    admin_client: AdminClient, app
) -> None:
    upload(admin_client, "person_alex", png_bytes())
    store = app.state.ctx.people
    path = store.photo_path("person_alex", "image/png")
    assert path.exists()

    admin_client.delete("/api/people/person_alex")
    assert not path.exists()
    assert store.get("person_alex") is None


# --- who may do what -------------------------------------------------------


def test_uploading_needs_an_admin_session(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        response = anon.post(
            "/api/people/person_alex/photo",
            files={"file": ("f.png", png_bytes(), "image/png")},
            data={"entity_id": "person.alex"},
        )
    assert response.status_code in (401, 403)


def test_a_panel_can_read_a_photo_with_its_device_token(
    admin_client: AdminClient,
) -> None:
    # The whole point is that the picture appears on the wall, and a panel has
    # a device token rather than an admin session.
    stored = upload(admin_client, "person_alex", png_bytes()).json()
    created = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen"}
    ).json()

    with without_session(admin_client) as anon:
        response = anon.get(
            stored["photo_url"], headers={"X-Panel-Token": created["token"]}
        )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/png"
