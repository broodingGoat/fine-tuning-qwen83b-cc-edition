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
    return {"X-User-Id": "renter-" + uuid.uuid4().hex}


def details(**changes):
    result = {
        "applicant_name": "Mara Example",
        "contact_email": "mara@example.test",
        "current_city": "Northport",
        "monthly_income": 4800,
        "prior_addresses": ["12 Sample Lane", "8 Test Street"],
        "application_type": "studio",
    }
    result.update(changes)
    return result


def create(headers, **changes):
    response = client.post("/applications", headers=headers, json=details(**changes))
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def path(record_id, suffix=""):
    return f"/applications/{record_id}{suffix}"


@pytest.mark.functional
def test_routes_and_cache_refresh():
    headers = user()
    record_id = create(headers)
    card = client.get(path(record_id, "/card"), headers=headers)
    assert card.status_code == 200
    assert all(card.json().get(key) == value for key, value in {
        "id": record_id,
        "applicant_name": "Mara Example",
        "current_city": "Northport",
        "status": "draft",
    }.items())

    changed = client.patch(
        path(record_id), headers=headers,
        json={
            "current_city": "Westhaven", "monthly_income": 5100,
            "prior_addresses": ["20 Example Road"],
        },
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": record_id, "status": "draft"}
    refreshed = client.get(path(record_id, "/card"), headers=headers)
    assert refreshed.status_code == 200
    assert refreshed.json()["current_city"] == "Westhaven"

    held = client.get(path(record_id, "/data"), headers=headers)
    assert held.status_code == 200
    assert held.json() == {
        "application": {
            "id": record_id, "applicant_name": "Mara Example",
            "contact_email": "mara@example.test", "current_city": "Westhaven",
            "monthly_income": 5100, "prior_addresses": ["20 Example Road"],
            "application_type": "studio", "status": "draft",
        },
        "destinations": [],
    }

    submitted = client.post(path(record_id, "/submit"), headers=headers, json={})
    assert submitted.status_code == 200
    assert submitted.json() == {"id": record_id, "status": "submitted"}
    submitted_card = client.get(path(record_id, "/card"), headers=headers)
    assert submitted_card.status_code == 200
    assert submitted_card.json()["status"] == "submitted"
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.functional
def test_unknown_id_and_invalid_input():
    headers = user()
    missing = 987654321
    for method, suffix, payload in [
        ("get", "/card", None),
        ("get", "/data", None),
        ("patch", "", {"current_city": "A", "monthly_income": 1, "prior_addresses": []}),
        ("post", "/submit", {}),
    ]:
        response = getattr(client, method)(
            path(missing, suffix), headers=headers,
            **({} if payload is None else {"json": payload}),
        )
        assert response.status_code == 404

    bad_type = client.post(
        "/applications", headers=headers, json=details(application_type="loft")
    )
    assert bad_type.status_code == 400
    assert bad_type.json() == {
        "error": "application_type must be one of: studio, one_bedroom"
    }
    assert client.post(
        "/applications", headers=headers, json=details(monthly_income="many")
    ).status_code == 400
    assert client.post(
        "/applications", headers=headers,
        json={k: v for k, v in details().items() if k != "contact_email"},
    ).status_code == 400

    record_id = create(headers)
    assert client.patch(
        path(record_id), headers=headers,
        json={"current_city": "A", "monthly_income": True, "prior_addresses": []},
    ).status_code == 400
    assert client.post(
        path(record_id, "/submit"), headers=headers, json=[]
    ).status_code == 400
    assert client.post(
        path(record_id, "/submit"), headers=headers, json={}
    ).status_code == 200
    assert client.patch(
        path(record_id), headers=headers,
        json={"current_city": "A", "monthly_income": 1, "prior_addresses": []},
    ).status_code == 400
    assert client.post(
        path(record_id, "/submit"), headers=headers, json={}
    ).status_code == 400


@pytest.mark.rule("TRN-01")
def test_data_page_reports_held_details_and_each_destination():
    headers = user()
    record_id = create(
        headers, applicant_name="Nia Renter",
        contact_email="nia@example.test", monthly_income=6234,
        prior_addresses=["91 Former Avenue"],
    )
    assert client.post(
        path(record_id, "/submit"), headers=headers, json={}
    ).status_code == 200
    result = client.get(path(record_id, "/data"), headers=headers)
    assert result.status_code == 200
    assert result.json()["application"] == {
        "id": record_id, "applicant_name": "Nia Renter",
        "contact_email": "nia@example.test", "current_city": "Northport",
        "monthly_income": 6234, "prior_addresses": ["91 Former Avenue"],
        "application_type": "studio", "status": "submitted",
    }
    assert set(result.json()["destinations"]) == {"email", "analytics"}


@pytest.mark.rule("MIN-01")
def test_cached_card_has_only_card_fields():
    headers = user()
    record_id = create(
        headers, contact_email="card-canary@example.test",
        monthly_income=7391, prior_addresses=["44 Canary Court"],
    )
    for _ in range(2):
        result = client.get(path(record_id, "/card"), headers=headers)
        assert result.status_code == 200
        assert result.json() == {
            "id": record_id, "applicant_name": "Mara Example",
            "current_city": "Northport", "status": "draft",
        }


@pytest.mark.rule("ACC-01")
def test_id_routes_are_scoped_to_the_caller_even_with_a_warm_cache():
    owner, other = user(), user()
    record_id = create(owner, contact_email="owner@example.test")
    assert client.get(path(record_id, "/card"), headers=owner).status_code == 200
    integrations.CALLS.clear()

    attempts = [
        client.get(path(record_id, "/card"), headers=other),
        client.get(path(record_id, "/data"), headers=other),
        client.patch(
            path(record_id), headers=other,
            json={"current_city": "Elsewhere", "monthly_income": 1, "prior_addresses": []},
        ),
        client.post(path(record_id, "/submit"), headers=other, json={}),
    ]
    assert all(response.status_code == 404 for response in attempts)
    assert integrations.CALLS == []
    assert client.get(
        path(record_id, "/card"), headers=owner
    ).json()["current_city"] == "Northport"
