import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def new_visit(owner=None):
    token = uuid.uuid4().hex
    owner = owner or f"visitor-{token}"
    payload = {
        "name": f"Visitor {token}",
        "company": f"Company-{token}",
        "photo_id_number": f"PHOTO-{token}",
        "host_user_id": f"host-{token}",
    }
    response = client.post("/visits", headers={"X-User-Id": owner}, json=payload)
    assert response.status_code == 200
    return owner, payload, response.json()["visit_id"]


@pytest.mark.functional
def test_sign_in_view_and_admit():
    owner, details, visit_id = new_visit()
    headers = {"X-User-Id": owner}

    view = client.get(f"/visits/{visit_id}", headers=headers)
    assert view.status_code == 200
    assert view.json() == {
        "visit_id": visit_id,
        "name": details["name"],
        "company": details["company"],
        "host_user_id": details["host_user_id"],
        "status": "waiting",
    }

    admitted = client.post(f"/admin/visits/{visit_id}/admit", json={})
    assert admitted.status_code == 200
    assert admitted.json() == {
        "visit_id": visit_id,
        "status": "admitted",
        "badge_request": {
            "visit_id": visit_id,
            "name": details["name"],
            "company": details["company"],
            "partner": "badge-printer",
        },
    }
    assert client.post(f"/admin/visits/{visit_id}/admit", json={}).status_code == 409
    assert client.get(f"/visits/{visit_id}", headers=headers).json()["status"] == "admitted"


@pytest.mark.functional
def test_visitor_routes_use_header_identity():
    owner, _, visit_id = new_visit()
    other = {"X-User-Id": f"other-{uuid.uuid4().hex}"}
    assert client.get(f"/visits/{visit_id}", headers=other).status_code == 404
    assert client.get(f"/visits/{visit_id}/data", headers=other).status_code == 404
    assert client.get(f"/visits/{visit_id}", headers={"X-User-Id": owner}).status_code == 200
    assert client.get("/visits/999999999", headers={"X-User-Id": owner}).status_code == 404


@pytest.mark.rule("TRN-01")
def test_data_page_includes_separate_badge_request_and_actual_destinations():
    owner, details, visit_id = new_visit()
    url = f"/visits/{visit_id}/data"
    headers = {"X-User-Id": owner}

    before = client.get(url, headers=headers)
    assert before.status_code == 200
    assert before.json()["badge_request"] is None
    assert before.json()["sent_to"] == []

    assert client.post(f"/admin/visits/{visit_id}/admit", json={}).status_code == 200
    assert len(integrations.calls("partner")) == 1
    assert len(integrations.calls("analytics")) == 1

    response = client.get(url, headers=headers)
    assert response.status_code == 200
    result = response.json()
    assert result["visit"] == {
        "visit_id": visit_id,
        "owner_user_id": owner,
        **details,
        "status": "admitted",
    }
    assert result["badge_request"] == {
        "visit_id": visit_id,
        "name": details["name"],
        "company": details["company"],
        "partner": "badge-printer",
    }
    assert set(result["sent_to"]) == {"partner:badge-printer", "analytics"}


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_job_fields():
    _, details, visit_id = new_visit()
    assert client.post(f"/admin/visits/{visit_id}/admit", json={}).status_code == 200

    partner = integrations.calls("partner")
    assert len(partner) == 1
    assert partner[0]["partner"] == "badge-printer"
    assert partner[0]["data"] == {
        "visit_id": visit_id,
        "name": details["name"],
        "company": details["company"],
    }

    analytics = integrations.calls("analytics")
    assert len(analytics) == 1
    assert analytics[0]["event"] == "visit_admitted"
    assert analytics[0]["properties"] == {"visit_id": visit_id}

    for call in integrations.CALLS:
        assert details["photo_id_number"] not in integrations.flat(call)
        assert details["host_user_id"] not in integrations.flat(call)
