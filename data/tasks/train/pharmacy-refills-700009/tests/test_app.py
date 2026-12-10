import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def create(user, name="Avery Example", drug="Sample Drug"):
    response = client.post(
        "/requests",
        headers=headers(user),
        json={
            "name": name,
            "dob": "1990-04-17",
            "drug": drug,
            "prescriber": "Dr. Sample",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_request_crud_and_admin_listing():
    user = "crud-user"
    item = create(user)
    assert set(item) == {"id", "name", "dob", "drug", "prescriber"}
    request_id = item["id"]

    detail = client.get(f"/requests/{request_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == item

    listing = client.get("/requests", headers=headers(user))
    assert listing.status_code == 200
    assert item in listing.json()["requests"]

    changed = client.patch(
        f"/requests/{request_id}",
        headers=headers(user),
        json={"drug": "Replacement Drug"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**item, "drug": "Replacement Drug"}

    admin = client.get("/admin/requests")
    assert admin.status_code == 200
    assert {**changed.json(), "owner_id": user} in admin.json()["requests"]

    deleted = client.delete(f"/requests/{request_id}", headers=headers(user))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/requests/{request_id}", headers=headers(user)).status_code == 404
    assert request_id not in [
        row["id"] for row in client.get("/requests", headers=headers(user)).json()["requests"]
    ]


@pytest.mark.functional
def test_preferences_and_requested_offer():
    user = "offer-flow-user"
    item = create(user)
    assert client.get("/preferences", headers=headers(user)).json() == {"offers": False}

    enabled = client.put("/preferences", headers=headers(user), json={"offers": True})
    assert enabled.status_code == 200
    assert enabled.json() == {"offers": True}
    assert client.get("/preferences", headers=headers(user)).json() == {"offers": True}

    offered = client.post(f"/requests/{item['id']}/pharmacy-offer", headers=headers(user))
    assert offered.status_code == 200
    assert offered.json() == {"offered": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "refill_savings",
            "data": {
                "name": item["name"],
                "drug": item["drug"],
                "prescriber": item["prescriber"],
            },
        }
    ]


@pytest.mark.rule("CON-01")
def test_offer_requires_current_affirmative_preference():
    user = "choice-user"
    item = create(user, name="Taylor Example")
    url = f"/requests/{item['id']}/pharmacy-offer"

    initial = client.post(url, headers=headers(user))
    assert initial.status_code == 200
    assert initial.json() == {"offered": False}
    assert integrations.calls("partner") == []

    assert client.put("/preferences", headers=headers(user), json={"offers": True}).json() == {
        "offers": True
    }
    assert client.post(url, headers=headers(user)).json() == {"offered": True}
    assert len(integrations.calls("partner")) == 1

    assert client.put("/preferences", headers=headers(user), json={"offers": False}).json() == {
        "offers": False
    }
    assert client.get("/preferences", headers=headers(user)).json() == {"offers": False}
    after_withdrawal = client.post(url, headers=headers(user))
    assert after_withdrawal.status_code == 200
    assert after_withdrawal.json() == {"offered": False}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_access_any_request_id_route():
    owner, stranger = "record-owner", "different-user"
    item = create(owner, name="Morgan Example")
    request_id = item["id"]
    assert item not in client.get("/requests", headers=headers(stranger)).json()["requests"]

    assert client.put("/preferences", headers=headers(stranger), json={"offers": True}).status_code == 200
    attempts = [
        client.get(f"/requests/{request_id}", headers=headers(stranger)),
        client.patch(
            f"/requests/{request_id}",
            headers=headers(stranger),
            json={"drug": "Changed Without Permission"},
        ),
        client.post(f"/requests/{request_id}/pharmacy-offer", headers=headers(stranger)),
        client.delete(f"/requests/{request_id}", headers=headers(stranger)),
    ]
    for response in attempts:
        assert response.status_code in (403, 404)
        assert "Morgan Example" not in response.text
    assert integrations.calls("partner") == []
    still_owned = client.get(f"/requests/{request_id}", headers=headers(owner))
    assert still_owned.status_code == 200
    assert still_owned.json() == item


@pytest.mark.rule("DEL-01")
def test_deleted_request_is_absent_from_admin_and_user_views():
    user = "deletion-user"
    item = create(user, name="Delete This Example", drug="Delete This Drug")
    other = create(user, name="Keep This Example")
    request_id = item["id"]

    response = client.delete(f"/requests/{request_id}", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    user_rows = client.get("/requests", headers=headers(user)).json()["requests"]
    admin_rows = client.get("/admin/requests").json()["requests"]
    assert other in user_rows
    assert request_id not in [row["id"] for row in user_rows]
    assert request_id not in [row["id"] for row in admin_rows]
    assert "Delete This Example" not in str(admin_rows)
    assert "Delete This Drug" not in str(admin_rows)
    assert client.get(f"/requests/{request_id}", headers=headers(user)).status_code == 404
