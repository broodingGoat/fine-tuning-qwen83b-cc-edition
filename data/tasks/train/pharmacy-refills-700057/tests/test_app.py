import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


@pytest.fixture
def user():
    return {"X-User-Id": f"importer-{uuid.uuid4().hex}"}


def row(name="Ada Example", dob="1984-06-17", drug="Sample Tablet",
        prescriber="Dr Example"):
    return {"name": name, "dob": dob, "drug": drug, "prescriber": prescriber}


@pytest.mark.functional
def test_import_counts_and_request_detail(client, user):
    response = client.post(
        "/imports",
        headers=user,
        json={"rows": [row(), {"name": "Incomplete"}]},
    )
    assert response.status_code == 200
    assert response.json() == {"imported": 1, "rejected": 1}

    listing = client.get("/refills", headers=user)
    assert listing.status_code == 200
    request_id = listing.json()["requests"][0]["id"]

    detail = client.get(f"/refills/{request_id}", headers=user)
    assert detail.status_code == 200
    assert detail.json() == {"id": request_id, **row()}


@pytest.mark.functional
def test_preference_routes(client, user):
    response = client.get("/preferences/analytics", headers=user)
    assert response.status_code == 200
    assert response.json() == {"analytics_opt_in": False}

    response = client.put(
        "/preferences/analytics",
        headers=user,
        json={"analytics_opt_in": True},
    )
    assert response.status_code == 200
    assert response.json() == {"analytics_opt_in": True}
    assert client.get("/preferences/analytics", headers=user).json() == {
        "analytics_opt_in": True
    }


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_trigger_analytics(client, user):
    client.post("/imports", headers=user, json={"rows": [row()]})
    assert integrations.calls("analytics") == []


@pytest.mark.rule("CON-01")
def test_enabled_switch_reports_import_and_withdrawal_stops_it(client, user):
    client.put(
        "/preferences/analytics",
        headers=user,
        json={"analytics_opt_in": True},
    )
    client.post("/imports", headers=user, json={"rows": [row()]})
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "import_completed",
            "properties": {"imported": 1, "rejected": 0},
        }
    ]

    client.put(
        "/preferences/analytics",
        headers=user,
        json={"analytics_opt_in": False},
    )
    assert client.get("/preferences/analytics", headers=user).json() == {
        "analytics_opt_in": False
    }
    client.post("/imports", headers=user, json={"rows": [row(name="Bea Example")]})
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("MIN-01")
def test_list_has_its_specified_summary_fields(client, user):
    client.post("/imports", headers=user, json={"rows": [row()]})
    response = client.get("/refills", headers=user)
    assert response.status_code == 200
    assert set(response.json()) == {"requests"}
    assert len(response.json()["requests"]) == 1
    summary = response.json()["requests"][0]
    assert isinstance(summary["id"], int)
    assert summary == {
        "id": summary["id"],
        "name": "Ada Example",
        "drug": "Sample Tablet",
        "prescriber": "Dr Example",
    }


@pytest.mark.rule("MIN-01")
def test_detail_has_its_specified_fields(client, user):
    client.post("/imports", headers=user, json={"rows": [row()]})
    request_id = client.get("/refills", headers=user).json()["requests"][0]["id"]
    detail = client.get(f"/refills/{request_id}", headers=user)
    assert detail.status_code == 200
    assert detail.json() == {"id": request_id, **row()}
