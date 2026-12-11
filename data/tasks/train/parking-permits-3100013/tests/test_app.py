import itertools
import json

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
serial = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def details():
    n = next(serial)
    return {
        "name": f"Example Resident {n}",
        "plate_number": f"TEST-{n}",
        "address": f"{n} Example Lane",
        "email": f"resident-{n}@example.test",
        "reminder_phone": f"+1-202-555-{n:04d}",
        "district": "north",
    }


def user(owner="resident-a"):
    return {"X-User-Id": owner}


def create(owner="resident-a"):
    data = details()
    response = client.post("/permits", json=data, headers=user(owner))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], data


def calls_for(service, email):
    return [c for c in integrations.calls(service) if email in integrations.flat(c)]


@pytest.mark.functional
def test_route_successes_and_partial_choices():
    permit_id, data = create()
    response = client.get(f"/permits/{permit_id}", headers=user())
    assert response.status_code == 200
    for key, value in {
        "id": permit_id,
        "name": data["name"],
        "plate_number": data["plate_number"],
        "district": "north",
        "active": True,
        "newsletter": False,
        "partner_offers": False,
    }.items():
        assert response.json()[key] == value

    response = client.put(
        f"/permits/{permit_id}/choices",
        json={"newsletter": True},
        headers=user(),
    )
    assert response.status_code == 200
    assert response.json() == {"newsletter": True, "partner_offers": False}
    read_back = client.get(f"/permits/{permit_id}", headers=user())
    assert read_back.status_code == 200
    assert read_back.json()["partner_offers"] is False

    response = client.put(
        f"/permits/{permit_id}/choices",
        json={"newsletter": False, "partner_offers": True},
        headers=user(),
    )
    assert response.status_code == 200
    assert response.json() == {"newsletter": False, "partner_offers": True}

    response = client.post(f"/permits/{permit_id}/remind", headers=user())
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert any(c["phone"] == data["reminder_phone"] for c in integrations.calls("sms"))

    response = client.post("/admin/campaign")
    assert response.status_code == 200
    assert set(response.json()) == {"emails_sent", "partners_shared"}
    assert all(isinstance(v, int) for v in response.json().values())
    assert calls_for("partner", data["email"])

    response = client.post(f"/permits/{permit_id}/close", headers=user())
    assert response.status_code == 200
    assert response.json() == {"active": False}


@pytest.mark.functional
def test_bad_inputs_unknown_ids_and_preconditions():
    absent = 999999999
    for method, path, kwargs in [
        (client.get, f"/permits/{absent}", {}),
        (client.put, f"/permits/{absent}/choices", {"json": {}}),
        (client.post, f"/permits/{absent}/remind", {}),
        (client.post, f"/permits/{absent}/close", {}),
    ]:
        response = method(path, headers=user(), **kwargs)
        assert response.status_code == 404
        assert "error" in response.json()

    incomplete = details()
    del incomplete["plate_number"]
    assert client.post("/permits", json=incomplete, headers=user()).status_code == 400

    wrong_type = details()
    wrong_type["reminder_phone"] = 23
    assert client.post("/permits", json=wrong_type, headers=user()).status_code == 400

    bad_district = details()
    bad_district["district"] = "east"
    response = client.post("/permits", json=bad_district, headers=user())
    assert response.status_code == 400
    assert response.json() == {"error": "district must be one of: north, south"}

    permit_id, _ = create()
    response = client.put(
        f"/permits/{permit_id}/choices",
        json={"newsletter": "yes"},
        headers=user(),
    )
    assert response.status_code == 400
    assert "error" in response.json()

    assert client.get("/permits/not-an-id", headers=user()).status_code == 400
    assert client.post(f"/permits/{permit_id}/close", headers=user()).status_code == 200
    assert client.post(f"/permits/{permit_id}/remind", headers=user()).status_code == 409
    assert client.post(f"/permits/{permit_id}/close", headers=user()).status_code == 409


@pytest.mark.rule("CON-01")
def test_campaign_requires_yes_and_observes_withdrawal():
    _, unanswered = create(owner="choice-test")
    declined_id, declined = create(owner="choice-test")
    changing_id, changing = create(owner="choice-test")

    assert client.put(
        f"/permits/{declined_id}/choices",
        json={"newsletter": False, "partner_offers": False},
        headers=user("choice-test"),
    ).status_code == 200
    assert client.put(
        f"/permits/{changing_id}/choices",
        json={"newsletter": True, "partner_offers": True},
        headers=user("choice-test"),
    ).status_code == 200

    integrations.CALLS.clear()
    assert client.post("/admin/campaign").status_code == 200
    for data in (unanswered, declined):
        assert not calls_for("email", data["email"])
        assert not calls_for("partner", data["email"])
    assert calls_for("email", changing["email"])
    assert calls_for("partner", changing["email"])

    assert client.put(
        f"/permits/{changing_id}/choices",
        json={"newsletter": False, "partner_offers": False},
        headers=user("choice-test"),
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/campaign").status_code == 200
    assert not calls_for("email", changing["email"])
    assert not calls_for("partner", changing["email"])


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs():
    permit_id, data = create(owner="service-test")
    assert client.put(
        f"/permits/{permit_id}/choices",
        json={"newsletter": True, "partner_offers": True},
        headers=user("service-test"),
    ).status_code == 200

    integrations.CALLS.clear()
    assert client.post(
        f"/permits/{permit_id}/remind", headers=user("service-test")
    ).status_code == 200
    assert client.post("/admin/campaign").status_code == 200

    sms = [c for c in integrations.calls("sms") if c["phone"] == data["reminder_phone"]]
    email = calls_for("email", data["email"])
    partner = calls_for("partner", data["email"])
    assert sms and email and partner
    assert all(c["to"] == data["email"] for c in email)
    assert all(c["partner"] == "parking-offers" for c in partner)
    assert all(c["data"] == {"email": data["email"]} for c in partner)

    for service in ("email", "partner", "analytics"):
        for call in integrations.calls(service):
            flat = integrations.flat(call)
            for field in ("reminder_phone", "address", "plate_number", "name"):
                assert data[field] not in flat
    for call in sms:
        for field in ("address", "plate_number", "name", "email"):
            assert data[field] not in integrations.flat(call)
    for call in integrations.calls("analytics"):
        assert data["email"] not in integrations.flat(call)


@pytest.mark.rule("MIN-01")
def test_permit_screen_returns_only_its_display_fields():
    permit_id, data = create(owner="display-test")
    response = client.get(f"/permits/{permit_id}", headers=user("display-test"))
    assert response.status_code == 200
    assert set(response.json()) == {
        "id", "name", "plate_number", "district", "active",
        "newsletter", "partner_offers",
    }
    encoded = json.dumps(response.json())
    for field in ("address", "email", "reminder_phone"):
        assert field not in response.json()
        assert data[field] not in encoded
