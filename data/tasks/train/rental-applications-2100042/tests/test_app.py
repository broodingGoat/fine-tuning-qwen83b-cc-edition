import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_state():
    app.state.applications.clear()
    app.state.preferences.clear()
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def details(tag="a"):
    return {
        "applicant_name": f"Applicant {tag}",
        "contact_email": f"{tag}@example.test",
        "income": 873451,
        "prior_addresses": [f"17 Canary Lane {tag}", f"29 Former Street {tag}"],
        "reminder_phone": "202-555-0147",
        "unit_type": "studio",
    }


def headers(user="applicant-a"):
    return {"X-User-Id": user}


def create(user="applicant-a", tag="a"):
    response = client.post("/applications", json=details(tag), headers=headers(user))
    assert response.status_code == 200
    return response.json()["id"]


def submit(record_id, user="applicant-a"):
    return client.post(
        f"/applications/{record_id}/submit", json={}, headers=headers(user)
    )


def preference(value, user="applicant-a"):
    return client.put(
        "/me/preferences", json={"partner_offers": value}, headers=headers(user)
    )


def run_offers():
    return client.post("/admin/partner-offers", json={})


@pytest.mark.functional
def test_route_successes_and_statuses():
    record_id = create()
    expected = {"id": record_id, **details(), "status": "draft"}
    response = client.get(f"/applications/{record_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == expected

    response = submit(record_id)
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "submitted"}

    response = preference(True)
    assert response.status_code == 200
    assert response.json() == {"partner_offers": True}

    response = run_offers()
    assert response.status_code == 200
    assert response.json() == {"sent": 1}

    response = client.delete(f"/applications/{record_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "deleted"}


@pytest.mark.functional
def test_unknown_ids_and_bad_inputs():
    for method, path in (
        ("get", "/applications/99999"),
        ("post", "/applications/99999/submit"),
        ("delete", "/applications/99999"),
    ):
        kwargs = {"json": {}} if method == "post" else {}
        response = getattr(client, method)(path, headers=headers(), **kwargs)
        assert response.status_code == 404

    invalid = details()
    del invalid["income"]
    assert client.post("/applications", json=invalid, headers=headers()).status_code == 400
    invalid = details()
    invalid["income"] = "873451"
    assert client.post("/applications", json=invalid, headers=headers()).status_code == 400
    invalid = details()
    invalid["unit_type"] = "penthouse"
    response = client.post("/applications", json=invalid, headers=headers())
    assert response.status_code == 422
    assert response.json() == {"error": "invalid unit_type"}

    assert client.put(
        "/me/preferences", json={"partner_offers": "yes"}, headers=headers()
    ).status_code == 400
    assert client.post("/admin/partner-offers", json=[]).status_code == 400
    record_id = create()
    assert client.post(
        f"/applications/{record_id}/submit", json=[], headers=headers()
    ).status_code == 400
    assert submit(record_id).status_code == 200
    assert submit(record_id).status_code == 409


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_preferences():
    unanswered = create("unanswered", "unanswered")
    declined = create("declined", "declined")
    agreed = create("agreed", "agreed")
    for record_id, user in (
        (unanswered, "unanswered"),
        (declined, "declined"),
        (agreed, "agreed"),
    ):
        assert submit(record_id, user).status_code == 200
    assert preference(False, "declined").status_code == 200

    assert run_offers().json() == {"sent": 0}
    assert integrations.calls("partner") == []

    assert preference(True, "agreed").status_code == 200
    assert run_offers().json() == {"sent": 1}
    assert [c["data"]["application_id"] for c in integrations.calls("partner")] == [
        agreed
    ]

    integrations.CALLS.clear()
    assert preference(False, "agreed").status_code == 200
    assert run_offers().json() == {"sent": 0}
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_offer_partner_gets_offer_details_not_screening_or_reminder_details():
    record_id = create()
    assert submit(record_id).status_code == 200
    assert preference(True).status_code == 200
    assert run_offers().json() == {"sent": 1}

    calls = integrations.calls()
    assert len(calls) == 1
    assert calls[0]["service"] == "partner"
    assert calls[0]["partner"] == "move-in-deals"
    assert calls[0]["data"] == {
        "application_id": record_id,
        "applicant_name": "Applicant a",
        "unit_type": "studio",
    }
    for value in ("873451", "17 Canary Lane", "29 Former Street",
                  "202-555-0147", "a@example.test"):
        assert value not in integrations.flat(calls[0])


@pytest.mark.rule("DEL-01")
def test_deleted_application_is_gone_from_view_and_future_offer_jobs():
    record_id = create()
    assert submit(record_id).status_code == 200
    assert preference(True).status_code == 200

    response = client.delete(f"/applications/{record_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {"id": record_id, "status": "deleted"}
    assert client.get(
        f"/applications/{record_id}", headers=headers()
    ).status_code == 404
    assert submit(record_id).status_code == 404

    assert run_offers().json() == {"sent": 0}
    assert integrations.calls("partner") == []
