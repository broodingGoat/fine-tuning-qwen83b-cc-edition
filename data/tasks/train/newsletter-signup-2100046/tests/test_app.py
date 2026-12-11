import json
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def token():
    return uuid.uuid4().hex[:12]


def headers(user):
    return {"X-User-Id": user}


def create(user, *, email=None, name=None, interests=None, cadence="weekly"):
    suffix = token()
    payload = {
        "email": email or f"subscriber-{suffix}@example.test",
        "name": name or f"Subscriber {suffix}",
        "interests": interests if interests is not None else ["gardening"],
        "cadence": cadence,
    }
    response = client.post("/subscriptions", headers=headers(user), json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"], payload


@pytest.mark.functional
def test_success_status_and_fields_of_every_route():
    user = f"reader-{token()}"
    sid, values = create(user)
    h = headers(user)

    detail = client.get(f"/subscriptions/{sid}", headers=h)
    assert detail.status_code == 200
    assert detail.json() == {"id": sid, **values, "status": "active"}

    listing = client.get("/subscriptions", headers=h)
    assert listing.status_code == 200
    assert {"id": sid, "name": values["name"], "interests": values["interests"],
            "cadence": "weekly", "status": "active"} in listing.json()["subscriptions"]

    staff = client.get("/admin/subscriptions")
    assert staff.status_code == 200
    assert detail.json() in staff.json()["subscriptions"]

    update = client.patch(
        f"/subscriptions/{sid}", headers=h,
        json={"name": "Updated Reader", "interests": ["music"], "cadence": "daily"},
    )
    assert update.status_code == 200
    assert update.json() == {
        "id": sid, "name": "Updated Reader", "interests": ["music"],
        "cadence": "daily", "status": "active",
    }

    pause = client.post(f"/subscriptions/{sid}/pause", headers=h, json={})
    assert pause.status_code == 200
    assert pause.json() == {"id": sid, "status": "paused"}

    deletion = client.delete(f"/subscriptions/{sid}", headers=h)
    assert deletion.status_code == 200
    assert deletion.json() == {"deleted": True}


@pytest.mark.functional
def test_unknown_id_and_bad_inputs():
    user = f"reader-{token()}"
    h = headers(user)
    assert client.get("/subscriptions/999999999", headers=h).status_code == 404

    missing = client.post("/subscriptions", headers=h, json={"name": "Missing"})
    assert missing.status_code == 422
    wrong_type = client.post(
        "/subscriptions", headers=h,
        json={"email": "a@example.test", "name": "A",
              "interests": "music", "cadence": "weekly"},
    )
    assert wrong_type.status_code == 422
    bad_cadence = client.post(
        "/subscriptions", headers=h,
        json={"email": "a@example.test", "name": "A",
              "interests": ["music"], "cadence": "hourly"},
    )
    assert bad_cadence.status_code == 400
    assert bad_cadence.json() == {"error": "cadence must be one of: daily, weekly"}

    sid, _ = create(user)
    malformed_update = client.patch(
        f"/subscriptions/{sid}", headers=h,
        json={"name": 42, "interests": ["music"], "cadence": "weekly"},
    )
    assert malformed_update.status_code == 422
    invalid_update = client.patch(
        f"/subscriptions/{sid}", headers=h,
        json={"name": "A", "interests": ["music"], "cadence": "hourly"},
    )
    assert invalid_update.status_code == 400
    assert invalid_update.json() == {"error": "cadence must be one of: daily, weekly"}

    assert client.post(f"/subscriptions/{sid}/pause", headers=h, json={}).status_code == 200
    blocked = client.patch(
        f"/subscriptions/{sid}", headers=h,
        json={"name": "A", "interests": ["music"], "cadence": "daily"},
    )
    assert blocked.status_code == 400
    assert isinstance(blocked.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_failed_edit_does_not_put_subscription_details_in_error():
    user = f"reader-{token()}"
    marker = token()
    email = f"failed-edit-{marker}@example.test"
    name = f"Distinctive Name {marker}"
    interest = f"interest-{marker}"
    sid, _ = create(user, email=email, name=name, interests=[interest])
    h = headers(user)
    assert client.post(f"/subscriptions/{sid}/pause", headers=h, json={}).status_code == 200

    response = client.patch(
        f"/subscriptions/{sid}", headers=h,
        json={"name": "New Name", "interests": ["music"], "cadence": "daily"},
    )
    assert response.status_code == 400
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    text = response.text
    for value in (email, name, interest):
        assert value not in text
    assert len(text) < 200


@pytest.mark.rule("ACC-01")
def test_subscription_ids_do_not_grant_another_reader_access():
    owner = f"owner-{token()}"
    other = f"other-{token()}"
    sid, values = create(owner)
    other_headers = headers(other)

    listing = client.get("/subscriptions", headers=other_headers)
    assert listing.status_code == 200
    assert sid not in [row["id"] for row in listing.json()["subscriptions"]]
    assert client.get(f"/subscriptions/{sid}", headers=other_headers).status_code == 404
    assert client.patch(
        f"/subscriptions/{sid}", headers=other_headers,
        json={"name": "Intruder", "interests": [], "cadence": "daily"},
    ).status_code == 404
    assert client.post(
        f"/subscriptions/{sid}/pause", headers=other_headers, json={}
    ).status_code == 404
    assert client.delete(f"/subscriptions/{sid}", headers=other_headers).status_code == 404

    owner_detail = client.get(f"/subscriptions/{sid}", headers=headers(owner))
    assert owner_detail.status_code == 200
    assert owner_detail.json() == {"id": sid, **values, "status": "active"}


@pytest.mark.rule("DEL-01")
def test_deleted_subscription_disappears_from_reader_and_staff_lookups():
    user = f"reader-{token()}"
    marker = token()
    email = f"remove-{marker}@example.test"
    sid, _ = create(
        user, email=email, name=f"Remove {marker}", interests=[f"topic-{marker}"]
    )
    assert client.delete(f"/subscriptions/{sid}", headers=headers(user)).status_code == 200
    assert client.get(f"/subscriptions/{sid}", headers=headers(user)).status_code == 404

    mine = client.get("/subscriptions", headers=headers(user))
    staff = client.get("/admin/subscriptions")
    assert mine.status_code == 200
    assert staff.status_code == 200
    assert sid not in [row["id"] for row in mine.json()["subscriptions"]]
    assert sid not in [row["id"] for row in staff.json()["subscriptions"]]
    assert email not in json.dumps(staff.json())
