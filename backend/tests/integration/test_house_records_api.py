"""Household records over HTTP (api/house_records.py): an adult keeps the
house's appliances, with a manual as a link or an uploaded PDF; a wall and a
kid are refused; the records are in the backup file and their manuals named
in its list of files. A made-up house throughout.
"""

from __future__ import annotations

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session

PDF = b"%PDF-1.4\n% a tiny made-up manual\n%%EOF\n"
CSRF = "test-csrf-value"
DISHWASHER = {"name": "Dishwasher", "brand": "Acme", "model": "DW-100",
              "serial": "SN-0001", "purchased": "2025-01-10", "warranty_ends": "2027-01-10",
              "manual_url": "https://example.com/dw-100.pdf"}


@pytest.fixture
def ctx(admin_client: AdminClient):
    return admin_client.raw.app.state.ctx


def sign_in(raw, ctx, user_id: str, *, person: str | None) -> dict:
    ctx.users.create(user_id, user_id.title(), "a-sufficiently-long-password", "viewer",
                     person_entity_id=person)
    response = raw.post(
        "/api/auth/login", json={"username": user_id, "password": "a-sufficiently-long-password"}
    )
    assert response.status_code == 200, response.text
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


def test_an_adult_keeps_an_appliance_with_its_manual(admin_client: AdminClient) -> None:
    made = admin_client.post("/api/house-records", json=DISHWASHER)
    assert made.status_code == 200, made.text
    record_id = made.json()["id"]
    (item,) = made.json()["appliances"]
    assert (item["serial"], item["remind_days"], item["manual_file"]) == ("SN-0001", 30, None)
    assert isinstance(item["warranty_days_left"], int)

    uploaded = admin_client.post(f"/api/house-records/{record_id}/manual",
                                 files={"file": ("DW 100 manual.pdf", PDF, "application/pdf")})
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["appliances"][0]["manual_file"] == {
        "name": "DW 100 manual.pdf", "size": len(PDF)}
    got = admin_client.get(f"/api/house-records/{record_id}/manual")
    assert (got.status_code, got.content) == (200, PDF)
    assert got.headers["content-type"] == "application/pdf"

    # A change keeps the manual; removing the record removes its file.
    changed = admin_client.put(f"/api/house-records/{record_id}",
                               json={**DISHWASHER, "notes": "Filter every month"}).json()
    assert changed["appliances"][0]["manual_file"]["size"] == len(PDF)
    assert admin_client.delete(f"/api/house-records/{record_id}").json()["appliances"] == []
    assert admin_client.get(f"/api/house-records/{record_id}/manual").status_code == 404


def test_what_is_not_a_record_is_refused(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/house-records", json={"name": ""}).status_code == 422
    assert admin_client.post("/api/house-records", json={
        "name": "Fridge", "manual_url": "javascript:alert(1)"}).status_code == 422
    assert admin_client.post("/api/house-records", json={
        "name": "Fridge", "warranty_ends": "2027-02-30"}).status_code == 422
    record_id = admin_client.post("/api/house-records", json={"name": "Fridge"}).json()["id"]
    not_pdf = admin_client.post(f"/api/house-records/{record_id}/manual",
                                files={"file": ("manual.pdf", b"<html>", "application/pdf")})
    assert not_pdf.status_code == 415
    assert admin_client.put("/api/house-records/nope", json={"name": "X"}).status_code == 404
    assert admin_client.get("/api/house-records/..%2Fetc/manual").status_code == 404


@pytest.mark.adversarial
def test_only_adults_see_the_records(admin_client: AdminClient, ctx) -> None:
    admin_client.post("/api/house-records", json=DISHWASHER)
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    token = admin_client.post("/api/panels/kitchen/token").json()["token"]
    admin_client.patch("/api/people/person_sam", json={"entity_id": "person.sam", "kid": True})
    with without_session(admin_client) as raw:
        assert raw.get("/api/house-records").status_code == 401
        raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
        wall = {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}
        assert raw.get("/api/house-records", headers=wall).status_code == 401
        sign_in(raw, ctx, "sam", person="person.sam")
        assert raw.get("/api/house-records").status_code == 403
    with without_session(admin_client) as raw:
        headers = sign_in(raw, ctx, "alex", person="person.alex")
        assert raw.get("/api/house-records").json()["appliances"][0]["name"] == "Dishwasher"
        assert raw.post("/api/house-records", json={"name": "Dryer"},
                        headers=headers).status_code == 200


def test_the_backup_carries_the_records_and_names_the_manuals(admin_client: AdminClient) -> None:
    record_id = admin_client.post("/api/house-records", json=DISHWASHER).json()["id"]
    admin_client.post(f"/api/house-records/{record_id}/manual",
                      files={"file": ("manual.pdf", PDF, "application/pdf")})
    export = admin_client.get("/api/backup").json()
    (saved,) = export["collections"]["house_records"]
    assert (saved["name"], saved["serial"]) == ("Dishwasher", "SN-0001")
    assert export["media"]["manuals"] == [{"file": f"{record_id}.pdf", "size_bytes": len(PDF)}]

    admin_client.delete(f"/api/house-records/{record_id}")
    restored = admin_client.post("/api/backup/restore", json={**export, "replace": True})
    assert restored.status_code == 200, restored.text
    assert f"manuals/{record_id}.pdf" in restored.json()["media_missing"]
    assert admin_client.get("/api/house-records").json()["appliances"][0]["name"] == "Dishwasher"
