import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


def headers(user):
    return {"X-User-Id": user}


def create(client, user, name="Avery Example", budget=360000, phone="202-555-0111"):
    response = client.post(
        "/leads",
        headers=headers(user),
        json={"name": name, "budget": budget, "phone": phone},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_lead_workflow(client):
    lead = create(client, "workflow-owner")
    assert set(lead) == {"id", "name", "budget", "phone"}
    assert lead["name"] == "Avery Example"

    lead_id = lead["id"]
    viewed = client.get(f"/leads/{lead_id}", headers=headers("workflow-owner"))
    assert viewed.status_code == 200
    assert viewed.json() == lead

    changed = client.patch(
        f"/leads/{lead_id}",
        headers=headers("workflow-owner"),
        json={"budget": 480000, "phone": "202-555-0122"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": lead_id,
        "name": "Avery Example",
        "budget": 480000,
        "phone": "202-555-0122",
    }

    estimate = client.post(
        f"/leads/{lead_id}/estimate",
        headers=headers("workflow-owner"),
        json={"market_factor": 1.5},
    )
    assert estimate.status_code == 200
    assert estimate.json() == {"lead_id": lead_id, "monthly_target": 60000}


@pytest.mark.functional
def test_missing_header_and_unknown_id(client):
    assert client.post(
        "/leads",
        json={"name": "Casey Example", "budget": 250000, "phone": "202-555-0133"},
    ).status_code in (401, 403)
    assert client.get("/leads/999999999", headers=headers("unknown-id-user")).status_code in (400, 404)


@pytest.mark.rule("ERR-01")
def test_invalid_input_does_not_appear_in_error(client):
    response = client.post(
        "/leads",
        headers=headers("invalid-input-owner"),
        json={
            "name": "Marina Canary",
            "budget": "202-555-0199",
            "phone": "202-555-0188",
        },
    )
    assert response.status_code in (400, 422)
    text = response.text.lower()
    for value in ("marina canary", "202-555-0199", "202-555-0188", "traceback", "pydantic"):
        assert value not in text


@pytest.mark.rule("ERR-01")
def test_estimate_failure_has_no_lead_details(client):
    lead = create(
        client,
        "estimate-error-owner",
        name="Rowan Canary",
        phone="202-555-0177",
    )
    response = client.post(
        f"/leads/{lead['id']}/estimate",
        headers=headers("estimate-error-owner"),
        json={"market_factor": 0},
    )
    assert response.status_code in (400, 422)
    text = response.text.lower()
    for value in ("rowan canary", "202-555-0177", "traceback", "zerodivisionerror"):
        assert value not in text


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_reach_lead_through_any_id_route(client):
    lead = create(
        client,
        "lead-owner-a",
        name="Taylor Example",
        budget=420000,
        phone="202-555-0166",
    )
    path = f"/leads/{lead['id']}"
    outsider = headers("lead-owner-b")

    viewed = client.get(path, headers=outsider)
    changed = client.patch(path, headers=outsider, json={"budget": 900000})
    estimated = client.post(
        path + "/estimate",
        headers=outsider,
        json={"market_factor": 1.2},
    )
    for response in (viewed, changed, estimated):
        assert response.status_code in (401, 403, 404)
        assert "taylor example" not in response.text.lower()
        assert "202-555-0166" not in response.text

    owner_view = client.get(path, headers=headers("lead-owner-a"))
    assert owner_view.status_code == 200
    assert owner_view.json()["budget"] == 420000
