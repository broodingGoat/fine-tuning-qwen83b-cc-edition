import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_records():
    app.state.profiles.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def record(**changes):
    data = {
        "mrn": "MRN-739204",
        "display_name": "Morgan Example",
        "condition_labels": ["Asthma"],
        "encounter_summaries": ["Follow-up on 2025-04-18"],
        "birth_date": "1984-07-23",
        "emergency_contact_phone": "202-555-0147",
        "profile_status": "draft",
    }
    data.update(changes)
    return data


def create(client, **changes):
    response = client.post("/admin/profiles", json=record(**changes))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_create_publish_and_view(client):
    profile_id = create(client)
    updated = client.patch(
        f"/admin/profiles/{profile_id}",
        json={"profile_status": "published"},
    )
    assert updated.status_code == 200
    assert updated.json() == {"id": profile_id, "profile_status": "published"}

    viewed = client.get(
        f"/profiles/{profile_id}", headers={"X-User-Id": "viewer-37"}
    )
    assert viewed.status_code == 200
    assert viewed.json()["display_name"] == "Morgan Example"
    assert viewed.json()["condition_labels"] == ["Asthma"]
    assert viewed.json()["encounter_count"] == 1


@pytest.mark.functional
def test_created_published_profile_and_extra_fields(client):
    response = client.post(
        "/admin/profiles",
        json={**record(profile_status="published"), "sync_batch": "batch-37"},
    )
    assert response.status_code == 201
    assert response.json() == {"id": 1}
    viewed = client.get("/profiles/1", headers={"X-User-Id": "viewer-37"})
    assert viewed.status_code == 200

    draft_id = create(client)
    changed = client.patch(
        f"/admin/profiles/{draft_id}",
        json={"profile_status": "published", "sync_batch": "batch-38"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": draft_id, "profile_status": "published"}


@pytest.mark.functional
def test_unknown_ids_and_missing_caller(client):
    assert client.patch(
        "/admin/profiles/98765", json={"profile_status": "published"}
    ).status_code == 404
    assert client.get(
        "/profiles/98765", headers={"X-User-Id": "viewer-37"}
    ).status_code == 404

    profile_id = create(client, profile_status="published")
    missing_header = client.get(f"/profiles/{profile_id}")
    assert missing_header.status_code == 400
    assert isinstance(missing_header.json().get("error"), str)


@pytest.mark.functional
def test_draft_view_and_published_update_preconditions(client):
    draft_id = create(client)
    draft_view = client.get(
        f"/profiles/{draft_id}", headers={"X-User-Id": "viewer-37"}
    )
    assert draft_view.status_code == 400
    assert isinstance(draft_view.json().get("error"), str)

    published_id = create(client, profile_status="published")
    refused = client.patch(
        f"/admin/profiles/{published_id}",
        json={"profile_status": "draft"},
    )
    assert refused.status_code == 400
    assert isinstance(refused.json().get("error"), str)


@pytest.mark.functional
def test_create_missing_or_wrong_types(client):
    bodies = [
        {},
        {"mrn": "MRN-739204"},
        record(condition_labels="Asthma"),
        record(encounter_summaries=[42]),
        record(mrn=42),
        record(birth_date=None),
        record(emergency_contact_phone=555),
    ]
    for body in bodies:
        response = client.post("/admin/profiles", json=body)
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_patch_missing_or_wrong_types(client):
    profile_id = create(client)
    for body in [{}, {"profile_status": 7}, {"profile_status": None}]:
        response = client.patch(f"/admin/profiles/{profile_id}", json=body)
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_bad_status_and_non_json_bodies(client):
    invalid_create = client.post(
        "/admin/profiles", json=record(profile_status="archived")
    )
    assert invalid_create.status_code == 422
    assert invalid_create.json() == {"error": "invalid profile_status"}

    profile_id = create(client)
    invalid_patch = client.patch(
        f"/admin/profiles/{profile_id}", json={"profile_status": "archived"}
    )
    assert invalid_patch.status_code == 422
    assert invalid_patch.json() == {"error": "invalid profile_status"}

    for method, path in [
        (client.post, "/admin/profiles"),
        (client.patch, f"/admin/profiles/{profile_id}"),
    ]:
        response = method(
            path,
            content="not json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422
        assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_failed_update_does_not_echo_record_details(client):
    profile_id = create(
        client,
        mrn="MRN-998877",
        display_name="Taylor Canary",
        birth_date="1971-09-26",
        emergency_contact_phone="303-555-0182",
        encounter_summaries=["Canary encounter note"],
        profile_status="published",
    )
    response = client.patch(
        f"/admin/profiles/{profile_id}",
        json={"profile_status": "draft"},
    )
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)
    for value in (
        "MRN-998877",
        "Taylor Canary",
        "1971-09-26",
        "303-555-0182",
        "Canary encounter note",
    ):
        assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_profile_view_contains_its_display_fields_only(client):
    profile_id = create(
        client,
        mrn="MRN-112233",
        display_name="Casey Example",
        condition_labels=["Migraine", "Hypertension"],
        encounter_summaries=["Detailed encounter note", "Another encounter"],
        birth_date="1966-03-14",
        emergency_contact_phone="415-555-0169",
        profile_status="published",
    )
    response = client.get(
        f"/profiles/{profile_id}", headers={"X-User-Id": "viewer-37"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "display_name": "Casey Example",
        "condition_labels": ["Migraine", "Hypertension"],
        "encounter_count": 2,
    }
