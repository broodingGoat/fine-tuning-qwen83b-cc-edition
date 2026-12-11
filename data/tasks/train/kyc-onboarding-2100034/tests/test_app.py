import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def details(tag=None):
    tag = tag or uuid.uuid4().hex[:10]
    return {
        "full_name": "Example Person " + tag,
        "birth_date": "1987-04-23",
        "document_number": "DOC-" + tag,
        "street_address": "14 Example Walk " + tag,
        "city": "Example City " + tag,
        "mobile_phone": "+1-202-555-0147",
    }


def create(headers, record):
    response = client.post("/me/identity", headers=headers, json=record)
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_identity_routes_and_admin_views():
    headers = user()
    record = details()
    submission_id = create(headers, record)

    own = client.get("/me/identity", headers=headers)
    assert own.status_code == 200
    assert own.json() == {
        "id": submission_id,
        "full_name": record["full_name"],
        "street_address": record["street_address"],
        "city": record["city"],
        "verification_status": "pending",
    }

    listing = client.get("/admin/submissions")
    assert listing.status_code == 200
    assert {
        "id": submission_id,
        "full_name": record["full_name"],
        "city": record["city"],
    } in listing.json()["submissions"]

    admin = client.get(f"/admin/submissions/{submission_id}")
    assert admin.status_code == 200
    assert admin.json() == {"id": submission_id, **record}

    assert client.get("/admin/submissions/999999999").status_code == 404


@pytest.mark.functional
def test_preferences_dispatch_and_delete():
    headers = user()
    record = details()
    submission_id = create(headers, record)

    preference = client.get("/me/preferences", headers=headers)
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": False}

    changed = client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"partner_offers": True}

    sent = client.post("/admin/partner-offers", json={"partner": "local_deals"})
    assert sent.status_code == 200
    assert set(sent.json()) == {"partner", "sent"}
    assert sent.json()["partner"] == "local_deals"
    assert isinstance(sent.json()["sent"], int)

    deleted = client.delete("/me/identity", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": submission_id, "status": "deleted"}
    assert client.get("/me/identity", headers=headers).status_code == 404


@pytest.mark.functional
def test_input_errors_and_duplicate_precondition():
    headers = user()
    record = details()
    assert client.post("/me/identity", headers=headers, json={}).status_code == 422
    assert client.post(
        "/me/identity", headers=headers, json={**record, "birth_date": 123}
    ).status_code == 422

    create(headers, record)
    assert client.post("/me/identity", headers=headers, json=record).status_code == 400
    assert client.put("/me/preferences", headers=headers, json={}).status_code == 422
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": "yes"}
    ).status_code == 422
    assert client.post("/admin/partner-offers", json={}).status_code == 422

    bad = client.post("/admin/partner-offers", json={"partner": "unknown"})
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid partner"}


@pytest.mark.rule("CON-01")
def test_partner_sharing_requires_current_yes():
    unanswered_headers, no_headers, changing_headers = user(), user(), user()
    unanswered, declined, changing = details(), details(), details()
    create(unanswered_headers, unanswered)
    create(no_headers, declined)
    create(changing_headers, changing)
    assert client.put(
        "/me/preferences", headers=no_headers, json={"partner_offers": False}
    ).status_code == 200

    integrations.CALLS.clear()
    response = client.post("/admin/partner-offers", json={"partner": "travel_deals"})
    assert response.status_code == 200
    for city in (unanswered["city"], declined["city"], changing["city"]):
        assert not any(
            call["data"].get("city") == city
            for call in integrations.calls("partner")
        )

    assert client.put(
        "/me/preferences", headers=changing_headers, json={"partner_offers": True}
    ).status_code == 200
    integrations.CALLS.clear()
    response = client.post("/admin/partner-offers", json={"partner": "travel_deals"})
    assert response.status_code == 200
    assert any(
        call["data"].get("city") == changing["city"]
        for call in integrations.calls("partner")
    )
    assert not any(
        call["data"].get("city") in (unanswered["city"], declined["city"])
        for call in integrations.calls("partner")
    )

    assert client.put(
        "/me/preferences", headers=changing_headers, json={"partner_offers": False}
    ).status_code == 200
    integrations.CALLS.clear()
    response = client.post("/admin/partner-offers", json={"partner": "travel_deals"})
    assert response.status_code == 200
    assert not any(
        call["data"].get("city") in (
            unanswered["city"], declined["city"], changing["city"]
        )
        for call in integrations.calls("partner")
    )


@pytest.mark.rule("PUR-01")
def test_offers_partner_receives_regional_matching_fields():
    headers = user()
    record = details()
    create(headers, record)
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200

    integrations.CALLS.clear()
    response = client.post("/admin/partner-offers", json={"partner": "local_deals"})
    assert response.status_code == 200
    matching = [
        call
        for call in integrations.calls("partner")
        if call["data"].get("city") == record["city"]
    ]
    assert len(matching) == 1
    assert matching[0]["partner"] == "local_deals"
    assert matching[0]["data"] == {"city": record["city"]}
    for call in integrations.CALLS:
        flattened = integrations.flat(call)
        for field in (
            "full_name", "birth_date", "document_number",
            "street_address", "mobile_phone"
        ):
            assert record[field] not in flattened


@pytest.mark.rule("DEL-01")
def test_deleted_submission_disappears_from_admin_and_dispatch():
    headers = user()
    record = details()
    submission_id = create(headers, record)
    assert client.put(
        "/me/preferences", headers=headers, json={"partner_offers": True}
    ).status_code == 200
    assert any(
        row["id"] == submission_id
        for row in client.get("/admin/submissions").json()["submissions"]
    )

    assert client.delete("/me/identity", headers=headers).status_code == 200
    listing = client.get("/admin/submissions")
    assert listing.status_code == 200
    assert all(
        row["id"] != submission_id for row in listing.json()["submissions"]
    )
    assert client.get(f"/admin/submissions/{submission_id}").status_code == 404

    integrations.CALLS.clear()
    client.post("/admin/partner-offers", json={"partner": "local_deals"})
    assert not any(
        call["data"].get("city") == record["city"]
        for call in integrations.calls("partner")
    )
