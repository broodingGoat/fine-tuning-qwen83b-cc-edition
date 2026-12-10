import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def album(owner="family-37"):
    photos = [
        {
            "file_name": "picnic.jpg",
            "person_names": ["Mira North"],
            "geotag": "Cedar Point",
            "face_labels": ["Mira", "Aunt Jo"],
        },
        {
            "file_name": "cake.jpg",
            "person_names": ["Jo North"],
            "geotag": "Kitchen",
            "face_labels": ["Jo"],
        },
    ]
    response = client.post(
        "/admin/albums",
        json={"owner_id": owner, "title": "Sunday gathering", "photos": photos},
    )
    assert response.status_code == 200
    return response.json()["album_id"], photos


@pytest.mark.functional
def test_bulk_export_and_services():
    album_id, photos = album()
    headers = {"X-User-Id": "family-37"}
    created = client.post(
        f"/albums/{album_id}/exports",
        headers=headers,
        json={"delivery_email": "mira@example.test"},
    )
    assert created.status_code == 200
    export_id = created.json()["export_id"]
    assert created.json() == {"export_id": export_id, "status": "ready"}

    result = client.get(f"/exports/{export_id}", headers=headers)
    assert result.status_code == 200
    assert result.json() == {
        "export_id": export_id,
        "album_id": album_id,
        "status": "ready",
        "photos": photos,
    }
    assert integrations.calls("email")[0]["to"] == "mira@example.test"
    assert str(export_id) in integrations.calls("email")[0]["body"]
    assert integrations.calls("analytics")[0]["event"] == "album_export_created"
    assert integrations.calls("analytics")[0]["properties"] == {
        "album_id": album_id,
        "photo_count": 2,
    }


@pytest.mark.functional
def test_export_is_snapshot_and_routes_require_owner():
    album_id, photos = album("owner-37")
    owner = {"X-User-Id": "owner-37"}
    export_id = client.post(
        f"/albums/{album_id}/exports",
        headers=owner,
        json={"delivery_email": "owner@example.test"},
    ).json()["export_id"]
    assert client.get(f"/albums/{album_id}/preview", headers=owner).status_code == 200
    other = {"X-User-Id": "other-37"}
    assert client.get(f"/albums/{album_id}/preview", headers=other).status_code == 404
    assert client.get(f"/exports/{export_id}", headers=other).status_code == 404
    assert client.post(
        f"/albums/{album_id}/exports",
        headers=other,
        json={"delivery_email": "other@example.test"},
    ).status_code == 404
    assert client.get(f"/exports/{export_id}", headers=owner).json()["photos"] == photos


@pytest.mark.rule("MIN-01")
def test_preview_has_just_preview_fields():
    album_id, photos = album()
    response = client.get(
        f"/albums/{album_id}/preview", headers={"X-User-Id": "family-37"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "album_id": album_id,
        "title": "Sunday gathering",
        "photo_count": len(photos),
    }


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_resources_have_brief_errors():
    album_id, _ = album()
    secret = "unusable-address-37@example.test"
    invalid = client.post(
        f"/albums/{album_id}/exports",
        headers={"X-User-Id": "family-37"},
        json={"delivery_email": {"unexpected": secret}},
    )
    assert invalid.status_code in (400, 422)
    assert secret not in invalid.text
    assert len(invalid.text) < 160

    missing = client.get(
        "/exports/999999999", headers={"X-User-Id": "family-37"}
    )
    assert missing.status_code == 404
    assert len(missing.text) < 160
    assert "Traceback" not in missing.text


@pytest.mark.rule("TRN-01")
def test_my_data_includes_stored_snapshots_and_each_destination():
    album_id, photos = album("transparency-37")
    headers = {"X-User-Id": "transparency-37"}
    export_id = client.post(
        f"/albums/{album_id}/exports",
        headers=headers,
        json={"delivery_email": "export37@example.test"},
    ).json()["export_id"]
    response = client.get("/my-data", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "user_id": "transparency-37",
        "albums": [{"album_id": album_id, "title": "Sunday gathering", "photos": photos}],
        "exports": [{
            "export_id": export_id,
            "album_id": album_id,
            "status": "ready",
            "delivery_email": "export37@example.test",
            "photos": photos,
        }],
        "sent_to": [
            {"service": "email", "export_id": export_id},
            {"service": "analytics", "export_id": export_id},
        ],
    }
